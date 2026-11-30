import asyncio
import logging
from uuid import uuid4

from claimledger.contracts import HeldRun, RunRejected
from claimledger.graphs.investigation import InvestigationGraph
from claimledger.storage.policy_impact import PolicyImpactService
from claimledger.storage.repository import CaseMissing

logger = logging.getLogger(__name__)


async def process_work(graph: InvestigationGraph, policies: PolicyImpactService) -> None:
    await policies.recover()
    while True:
        for case_id in await policies.pending():
            run_id = uuid4()
            try:
                inputs = await graph.repo.begin(
                    case_id, run_id, trigger="policy_change", mode=policies.mode
                )
            except (CaseMissing, RunRejected):
                continue
            try:
                await graph.run(inputs, run_id)
            except Exception:
                logger.exception("Policy recomputation failed for %s", case_id)
                await graph.repo.hold(case_id, HeldRun(run_id=run_id, reason="recompute_failed"))
        for revision_id in await graph.precedents.pending():
            try:
                await graph.precedents.distill(revision_id)
            except Exception as error:
                logger.warning(
                    "Precedent %s is pending retry (%s)", revision_id, type(error).__name__
                )
        await asyncio.sleep(1)
