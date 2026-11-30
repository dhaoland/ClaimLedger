"""Regenerate the deterministic responses for the synthetic case inputs."""

from collections.abc import Iterator

from claimledger.contracts import ProposalDraft
from claimledger.graphs.demo import proposal_request
from claimledger.providers.deepseek import MODEL
from claimledger.providers.replay import Operation, Wire, write_recording
from claimledger.settings import FIXTURES
from claimledger.storage.seed import load_seed


def baseline_calls() -> Iterator[tuple[Operation, Wire, Wire]]:
    for case in load_seed().cases:
        run = case.run_input()
        proposal = ProposalDraft(
            refund_cents=min(run.limits.remaining_cents, case.policy_cap_cents),
            clause_id=case.clause_id,
            quote=case.baseline_quote,
            rationale=case.baseline_rationale,
        )
        yield (
            "chat",
            proposal_request(run),
            {
                "id": f"baseline-{case.case_id}",
                "object": "chat.completion",
                "model": MODEL,
                "created": 0,
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": proposal.model_dump_json(exclude={"compensation_cents"}),
                        },
                        "finish_reason": "stop",
                        "logprobs": None,
                    }
                ],
                "usage": {
                    "prompt_tokens": 180,
                    "completion_tokens": 50,
                    "total_tokens": 230,
                    "prompt_cache_hit_tokens": 0,
                    "prompt_cache_miss_tokens": 180,
                },
            },
        )


if __name__ == "__main__":
    write_recording(FIXTURES / "replay" / "m1-v1.json", "synthetic_baseline", baseline_calls())
