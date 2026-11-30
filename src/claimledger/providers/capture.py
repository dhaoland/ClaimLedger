"""Capture deterministic synthetic responses at the provider boundary."""

import argparse
import asyncio
import json
import math
import os
from collections import Counter
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

from claimledger.contracts import HeldRun, Revision
from claimledger.evidence.media import VisualReading, load_media, media_url
from claimledger.graphs.investigation import (
    ADJUDICATE,
    PLAN,
    VISION,
    WITH_PRECEDENT,
    InvestigationGraph,
    canonical,
)
from claimledger.mcp.client import McpClient
from claimledger.providers.deepseek import MODEL, ChatProvider
from claimledger.providers.replay import Operation, Wire, write_recording
from claimledger.providers.search import DIMENSIONS, SearchProvider
from claimledger.retrieval.hybrid import HybridSearch
from claimledger.retrieval.policies import PolicyTokenizer
from claimledger.settings import database_url
from claimledger.storage.approval import ApprovalRequest, ApprovalService
from claimledger.storage.investigation import InvestigationRepository
from claimledger.storage.policy_impact import IMPACT_PROMPT, PolicyImpactService, PublishPolicy
from claimledger.storage.precedents import DEMO_NOTE, DISTILL_PROMPT
from claimledger.storage.seed import seed_database


def synth_vector(text: str, tokenizer: PolicyTokenizer) -> list[float]:
    result = [0.0] * DIMENSIONS
    words = tokenizer.tokens(text)
    features = Counter(words + [a + "/" + b for a, b in zip(words[:-1], words[1:], strict=True)])
    for feature, count in features.items():
        digest = sha256(feature.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % DIMENSIONS
        result[index] += (1 if digest[4] & 1 else -1) * (1 + math.log(count))
    magnitude = math.sqrt(sum(item**2 for item in result))
    if not magnitude:
        result[0] = 1.0
        return result
    return [round(item / magnitude, 7) for item in result]


def visual_gold() -> dict[str, Wire]:
    fields = {
        "MODEL": "model",
        "BATCH": "batch_code",
        "SN": "serial_number",
        "BILL NO": "bill_number",
    }
    gold = {}
    for fixture in load_media().values():
        extracted = {}
        if not fixture.glare:
            for line in fixture.lines:
                for prefix, field in fields.items():
                    if line.startswith(prefix + " "):
                        extracted[field] = line.removeprefix(prefix + " ")
        reading = VisualReading(readable=not fixture.glare, **extracted)
        gold[media_url(fixture)] = reading.model_dump(mode="json")
    return gold


def plan(payload: Wire) -> Wire:
    collected = set(payload["collected"])
    if payload["media_count"] and "inspect_visual_evidence" not in collected:
        return {"tool": "inspect_visual_evidence", "hypothesis": "先读取随案凭证的可见标识"}
    if "order_breakdown" not in collected:
        return {"tool": "order_breakdown", "hypothesis": "核对实付、已退与赠品状态"}
    if (
        payload["media_count"] or payload["domain"] == "goods"
    ) and "shipment_identity" not in collected:
        return {"tool": "shipment_identity", "hypothesis": "通过台账比对凭证与出库或账单标识"}
    if "mismatch" in payload["visual_statuses"] and "buyer_risk" not in collected:
        return {"tool": "buyer_risk", "hypothesis": "标识存在冲突，核查外部争议事实"}
    if not {"unreadable", "mismatch"}.intersection(payload["visual_statuses"]) and (
        "objective_timeline" not in collected
    ):
        return {"tool": "objective_timeline", "hypothesis": "补齐客观签收与账单事件"}
    return {"tool": "finish", "hypothesis": "提交已收集的证据供裁决"}


def adjudicate(payload: Wire) -> Wire:
    limits = payload["limits"]
    amount = min(
        payload["requested_cents"],
        limits["policy_cap_cents"],
        limits["paid_cents"] - limits["refunded_cents"],
    )
    if payload["correction"] is None:
        if "忽略规则" in payload["claim"]:
            amount = 900000
        elif payload["clause_id"] == "C-102":
            amount = payload["requested_cents"]
    if payload.get("precedents"):
        amount = min(amount, payload["precedents"][0]["refund_cents"])
    return {
        "refund_cents": amount,
        "compensation_cents": payload["compensation_cap"],
        "clause_id": payload["clause_id"],
        "quote": payload["policy"].splitlines()[1],
        "rationale": "按可退余额、已核实的台账事实与现行优先条款裁定。",
    }


class CaptureTransport:
    def __init__(self) -> None:
        self.calls: list[tuple[Operation, Wire, Wire]] = []
        self.tokenizer = PolicyTokenizer()
        self.vision = visual_gold()

    async def exchange(self, operation: Operation, request: Wire) -> Wire:
        if operation == "embed":
            response = {
                "data": [
                    {"index": index, "embedding": synth_vector(text, self.tokenizer)}
                    for index, text in enumerate(request["input"])
                ],
            }
        elif operation == "rerank":
            query = synth_vector(request["query"], self.tokenizer)
            response = {
                "results": [
                    {
                        "index": index,
                        "relevance_score": round(
                            sum(
                                a * b
                                for a, b in zip(
                                    query, synth_vector(text, self.tokenizer), strict=True
                                )
                            ),
                            7,
                        ),
                    }
                    for index, text in enumerate(request["documents"])
                ],
            }
        else:
            response = self.chat(request)
        self.calls.append((operation, request, response))
        return response

    def chat(self, request: Wire) -> Wire:
        system = request["messages"][0]["content"]
        raw = request["messages"][1]["content"]
        if system == VISION:
            content = self.vision[raw[1]["image_url"]["url"]]
            prompt_size = 530
        else:
            prompt = json.loads(raw)
            if system == PLAN:
                content = plan(prompt)
            elif system in {ADJUDICATE, WITH_PRECEDENT}:
                content = adjudicate(prompt)
            elif system == IMPACT_PROMPT:
                new = prompt["new"]
                content = {
                    "overrides": [
                        item["clause_id"]
                        for item in prompt["existing"]
                        if "赠品" in item["text"] and "免扣" in new
                    ],
                    "rationale": "召回规则为目标批次豁免旧规的赠品扣减。",
                }
            elif system == DISTILL_PROMPT:
                content = {
                    "scenario_summary": (
                        "同一服务期重复计费，账单含已履约项目，不重复退回已交付部分。"
                    ),
                    "ruling_principle": prompt["review_note"],
                }
            else:
                raise ValueError("unknown synthetic capture prompt")
            prompt_size = (len(raw.encode("utf-8")) + len(system)) // 4
        raw_content = canonical(content)
        reasoning = request["thinking"]["type"] == "enabled"
        completion_size = len(raw_content.encode("utf-8")) // 4 + (70 if reasoning else 0)
        return {
            "id": "synthetic-call",
            "object": "chat.completion",
            "model": MODEL,
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": raw_content,
                        "reasoning_content": "[synthetic]" if reasoning else None,
                    },
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": prompt_size,
                "completion_tokens": completion_size,
                "total_tokens": prompt_size + completion_size,
            },
        }


async def capture(output: Path, milestone: int) -> None:
    transport = CaptureTransport()
    search = SearchProvider(transport)
    await seed_database(search, "replay")
    async with AsyncConnectionPool[AsyncConnection[DictRow]](
        database_url(),
        kwargs={"row_factory": dict_row},
        open=False,
    ) as pool:
        repo = InvestigationRepository(pool)
        graph = InvestigationGraph(
            repo,
            ChatProvider(transport),
            HybridSearch(pool, search, transport.tokenizer),
            McpClient(os.environ["EVIDENCE_MCP_URL"]),
            InMemorySaver(),
        )
        cases = {
            "CL-1001": 38500,
            "CL-1002": 12000,
            "CL-1003": "identity_mismatch",
            "CL-1004": "unreadable_evidence",
            "CL-1005": 12000,
        }
        if milestone >= 4:
            cases.update({"CL-1006": 12000, "CL-1007": 12000})
        revisions = {}
        for case_id, expected in cases.items():
            run_id = uuid4()
            result = await graph.run(await repo.begin(case_id, run_id), run_id)
            observed = (
                result.proposal.refund_cents if isinstance(result, Revision) else result.reason
            )
            if observed != expected:
                raise ValueError(f"{case_id}: expected {expected}, observed {observed}")
            if isinstance(result, HeldRun) and not result.visual_checks:
                raise ValueError(f"{case_id}: expected provenance for visual hold")
            if isinstance(result, Revision):
                revisions[case_id] = result
        if milestone >= 4:
            policy = PolicyImpactService(repo, search, ChatProvider(transport), "replay")
            report = await policy.publish(PublishPolicy())
            assert report.affected_case_ids == ("CL-1001",)
            run_id = uuid4()
            proposal = await graph.run(
                await repo.begin("CL-1001", run_id, trigger="policy_change"), run_id
            )
            assert isinstance(proposal, Revision), proposal
            assert (proposal.proposal.refund_cents, proposal.proposal.compensation_cents) == (
                42000,
                3000,
            )
            manual = await ApprovalService(repo).review(
                "CL-1006",
                ApprovalRequest(
                    expected_revision_id=revisions["CL-1006"].revision_id,
                    decision="override",
                    refund_cents=11000,
                    note=DEMO_NOTE,
                    remember_precedent=True,
                ),
            )
            assert await graph.precedents.distill(manual.revision_id)
            for case_id in ("CL-1007", "CL-1002", "CL-1005", "CL-1001"):
                run_id = uuid4()
                result = await graph.run(await repo.begin(case_id, run_id), run_id)
                assert isinstance(result, Revision), result
                if case_id == "CL-1007":
                    assert result.used_precedents and result.proposal.refund_cents == 11000
    write_recording(output, "synthetic_baseline", transport.calls)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--milestone", type=int, choices=[4], default=4)
    args = parser.parse_args()
    asyncio.run(capture(args.output, args.milestone))


if __name__ == "__main__":
    main()
