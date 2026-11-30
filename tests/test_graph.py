from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from claimledger.contracts import Proposal, Revision, RunInput, RunRejected
from claimledger.graphs.demo import DemoGraph
from claimledger.providers.baseline import baseline_calls
from claimledger.providers.deepseek import ChatProvider
from claimledger.providers.replay import ReplayTransport, write_recording
from claimledger.settings import FIXTURES
from claimledger.storage.seed import load_seed

if TYPE_CHECKING:
    from claimledger.storage.repository import Repository

pytestmark = pytest.mark.m1


@pytest.mark.parametrize("blocked", [False, True])
def test_graph_runs_the_same_guard_with_either_replay_outcome(
    tmp_path: Path, blocked: bool
) -> None:
    async def verify() -> None:
        seed = load_seed().cases[0]
        run = seed.run_input()
        run_id = uuid4()
        repository = AsyncMock()
        repository.run_input.return_value = run

        async def save_revision(
            inputs: RunInput, supplied_id: UUID, proposal: Proposal
        ) -> Revision:
            assert inputs == run
            assert supplied_id == run_id
            return Revision(
                case_id=seed.case_id,
                revision_id=uuid4(),
                run_id=run_id,
                rev_number=1,
                policy_epoch=1,
                trigger_type="demo_run",
                evidence_ids=(proposal.citation.evidence_id,),
                applied_clauses=(seed.clause_id,),
                proposal=proposal,
                created_at=datetime(2026, 1, 1, tzinfo=UTC),
            )

        repository.save_revision.side_effect = save_revision
        recording = FIXTURES / "replay" / "m1-v1.json"
        if blocked:
            operation, request, response = next(baseline_calls())
            content = response["choices"][0]["message"]["content"]
            response["choices"][0]["message"]["content"] = content.replace("38500", "50000", 1)
            recording = tmp_path / "over-limit.json"
            write_recording(recording, "synthetic_baseline", [(operation, request, response)])
        graph = DemoGraph(
            cast("Repository", repository),
            ChatProvider(ReplayTransport(recording)),
            InMemorySaver(),
        )
        if blocked:
            with pytest.raises(RunRejected, match="ledger_balance,policy_cap"):
                await graph.run(seed.case_id, run_id)
            repository.save_revision.assert_not_awaited()
        else:
            revision = await graph.run(seed.case_id, run_id)
            assert revision.proposal.refund_cents == 38500
            repository.save_revision.assert_awaited_once()

    asyncio.run(verify())
