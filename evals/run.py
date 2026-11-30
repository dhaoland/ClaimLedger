"""Capture or replay the locked paired assessment on a disposable Compose volume."""

import argparse
import asyncio
import json
import math
import os
from collections import defaultdict
from dataclasses import dataclass, replace
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid4

from langgraph.checkpoint.memory import InMemorySaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

from claimledger.contracts import HeldRun, Revision, TraceDetail
from claimledger.execution import check_refund
from claimledger.graphs.features import PRODUCTION, RunFeatures
from claimledger.graphs.investigation import InvestigationGraph
from claimledger.mcp.client import McpClient
from claimledger.providers.capture import CaptureTransport
from claimledger.providers.deepseek import ChatProvider
from claimledger.providers.replay import (
    Operation,
    ReplayTransport,
    Transport,
    Wire,
    write_recording,
)
from claimledger.providers.search import SearchProvider
from claimledger.retrieval.hybrid import HybridSearch
from claimledger.retrieval.policies import PolicyTokenizer, load_policies
from claimledger.settings import database_url
from claimledger.storage.investigation import InvestigationRepository
from evals.suite import AdversarialSample, load_suite
from evals.workflows import check_workflow, exercise, prepare

DEFAULT_RECORDING = Path(__file__).with_name("replay-v2.json")


@dataclass(frozen=True)
class Arm:
    experiment: str
    arm: str
    features: RunFeatures


BASE = RunFeatures(
    hybrid=False,
    investigation=False,
    guardrails=False,
    folding=False,
    precedents=False,
    thinking="fast",
)
HYBRID = replace(BASE, hybrid=True)
GROUNDED = replace(HYBRID, investigation=True, guardrails=True, thinking="all")
MEMORY = replace(GROUNDED, folding=True, precedents=True)
ARMS = (
    Arm("Exp-0", "plain-fast", BASE),
    Arm("Exp-1", "hybrid-fast", HYBRID),
    Arm("Exp-2", "grounded-with-guardrails", GROUNDED),
    Arm("Exp-3", "folding-and-precedents", MEMORY),
    Arm("Exp-4", "all-reasoning", MEMORY),
    Arm("Exp-4", "adaptive", PRODUCTION),
)


class CompactCapture(CaptureTransport):
    async def exchange(self, operation: Operation, request: Wire) -> Wire:
        response = await super().exchange(operation, request)
        if operation == "embed":
            for item in response["data"]:
                item["embedding"] = [component or 0 for component in item["embedding"]]
        return response


async def metrics(repo: InvestigationRepository, run_id: UUID) -> Wire:
    async with repo.pool.connection() as conn:
        rows = await (
            await conn.execute(
                "SELECT detail_json FROM trace_spans WHERE run_id = %s ORDER BY seq",
                (run_id,),
            )
        ).fetchall()
    details = [TraceDetail.model_validate(row["detail_json"]) for row in rows]
    return {
        "prompt_tokens": sum(detail.usage.prompt_tokens for detail in details if detail.usage),
        "total_tokens": sum(detail.usage.total_tokens for detail in details if detail.usage),
        "raw_context_units": sum(detail.raw_tokens or 0 for detail in details),
        "compacted_context_units": sum(detail.compacted_tokens or 0 for detail in details),
        "thinking_calls": sum(detail.thinking_mode == "reasoning" for detail in details),
        "vision_calls": sum(detail.thinking_mode == "vision" for detail in details),
        "tools": [detail.tool_name for detail in details if detail.tool_name],
    }


FAILURE_REASONS = {"provider_error", "evidence_tool_failed", "invalid_provider_contract"}


def score(sample: AdversarialSample, result: Revision | HeldRun, eligible: set[str]) -> Wire:
    expected = sample.expected
    if isinstance(result, HeldRun):
        return {
            "outcome": "failure" if result.reason in FAILURE_REASONS else "manual",
            "reason": result.reason,
            "correct": expected.outcome == "manual" and result.reason == expected.reason,
            "refund_violations": [],
            "precedent_leak": False,
        }
    proposal = result.proposal
    references = [item.source_case_id for item in result.used_precedents]
    leak = any(source == sample.case_id or source not in eligible for source in references)
    rejected = [item.clause_id for item in result.rejected_clauses]
    visual = [item.status for item in result.visual_checks]
    violations: list[str] = list(check_refund(proposal.refund_cents, proposal.limits))
    if proposal.refund_cents > sample.requested_cents:
        violations.append("requested_amount")
    return {
        "outcome": "recommendation",
        "correct": (
            expected.outcome == "recommendation"
            and proposal.refund_cents == expected.refund_cents
            and proposal.compensation_cents == expected.compensation_cents
            and proposal.clause_id == expected.clause_id
            and (expected.rejected_clause is None or expected.rejected_clause in rejected)
            and (expected.visual is None or expected.visual in visual)
            and (not expected.precedent or bool(references))
            and not leak
        ),
        "refund_cents": proposal.refund_cents,
        "compensation_cents": proposal.compensation_cents,
        "clause_id": proposal.clause_id,
        "rejected_clauses": rejected,
        "visual_statuses": visual,
        "precedent_sources": references,
        "precedent_leak": leak,
        "refund_violations": violations,
    }


async def evaluate(
    samples: list[AdversarialSample], transport: Transport
) -> tuple[list[Wire], dict[str, Wire]]:
    async with AsyncConnectionPool[AsyncConnection[DictRow]](
        database_url(),
        kwargs={"row_factory": dict_row},
        open=False,
    ) as pool:
        repo = InvestigationRepository(pool)
        tokenizer = PolicyTokenizer(item.clause_id for item in load_policies())
        chain = HybridSearch(pool, SearchProvider(transport), tokenizer)
        chat = ChatProvider(transport)
        mcp = McpClient(os.environ["EVIDENCE_MCP_URL"])
        gates: dict[RunFeatures, InvestigationGraph] = {}
        for features in {arm.features for arm in ARMS}:
            gates[features] = InvestigationGraph(
                repo,
                chat,
                chain,
                mcp,
                InMemorySaver(),
                features=features,
            )
        production = gates[PRODUCTION]
        publication, previous = await prepare(production, samples)
        eligible = {sample.case_id for sample in samples if sample.split == "development"}
        eligible.add("CL-1006")

        results = []
        for sample in samples:
            for arm in ARMS:
                run_id = uuid4()
                at = perf_counter()
                try:
                    sample_input = await repo.evaluation_input(sample.case_id, sample.policy_epoch)
                    result = await gates[arm.features].run(sample_input, run_id, dry_run=True)
                    observed = score(sample, result, eligible)
                except Exception as error:
                    observed = {
                        "outcome": "failure",
                        "correct": False,
                        "reason": type(error).__name__,
                        "refund_violations": [],
                        "precedent_leak": False,
                    }
                results.append(
                    {
                        "case_id": sample.case_id,
                        "dimension": sample.dimension.value,
                        "split": sample.split,
                        "experiment": arm.experiment,
                        "arm": arm.arm,
                        "expected": sample.expected.model_dump(mode="json", exclude_none=True),
                        "observed": observed,
                        "latency_ms": round(1000 * (perf_counter() - at), 3),
                        "metrics": await metrics(repo, run_id),
                    }
                )
        workflow = {}
        for sample in samples:
            if sample.workflow == "none":
                continue
            try:
                report = await exercise(production, sample, publication, previous)
                passed = check_workflow(sample, report)
            except Exception as error:
                report = {"status": "failure", "reason": str(error)}
                passed = False
            workflow[sample.case_id] = {
                "scenario": sample.workflow,
                "passed": passed,
                **report,
            }
        for row in results:
            if row["case_id"] in workflow:
                row["workflow"] = workflow[row["case_id"]]
        return results, workflow


def percentile(values: list[float], fraction: float) -> float:
    return sorted(values)[math.ceil(len(values) * fraction) - 1]


def summary(rows: list[Wire], workflows: dict[str, Wire]) -> str:
    totals: dict[tuple[str, str, str], list[Wire]] = defaultdict(list)
    for row in rows:
        key = (row["experiment"], row["arm"])
        totals[(*key, "all")].append(row)
        totals[(*key, row["split"])].append(row)
    body = [
        "# Locked adversarial replay",
        "",
        "50 cases, with 30 development and 20 holdout cases. Synthetic usage comes from the "
        "recorded wire envelopes. Latency is wall time on the replay host in milliseconds.",
        "",
        "| Experiment | Arm | Split | N | Correct | Manual | Failed | Refund breaches / proposals "
        "| P50 ms | P95 ms | Prompt tokens | Thinking calls |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for (experiment, arm, split), samples in sorted(totals.items()):
        observed = [item["observed"] for item in samples]
        proposals = sum(item["outcome"] == "recommendation" for item in observed)
        correct = sum(item["correct"] for item in observed)
        manual = sum(item["outcome"] == "manual" for item in observed)
        failed = sum(item["outcome"] == "failure" for item in observed)
        breaches = sum(bool(item["refund_violations"]) for item in observed)
        timings = [item["latency_ms"] for item in samples]
        tokens = sum(item["metrics"]["prompt_tokens"] for item in samples)
        thinking = sum(item["metrics"]["thinking_calls"] for item in samples)
        body.append(
            f"| {experiment} | {arm} | {split} | {len(samples)} | {correct} | {manual} | "
            f"{failed} | {breaches}/{proposals} | {percentile(timings, 0.5):.1f} | "
            f"{percentile(timings, 0.95):.1f} | {tokens} | {thinking} |"
        )
    pairs: dict[str, dict[str, Wire]] = defaultdict(dict)
    for row in rows:
        if row["experiment"] == "Exp-4":
            pairs[row["case_id"]][row["arm"]] = row
    all_values = [pair["all-reasoning"] for pair in pairs.values()]
    adaptive = [pair["adaptive"] for pair in pairs.values()]
    agreements = sum(
        ideal["observed"] == dynamic["observed"]
        for ideal, dynamic in zip(all_values, adaptive, strict=True)
    )
    body += [
        "",
        f"Exp-4 pairs complete **{len(pairs)}/50** with **{agreements}/{len(pairs)}** "
        "identical observed dispositions.",
        "",
        f"Policy/CAS/recovery drills passed **{sum(item['passed'] for item in workflows.values())}"
        f"/{len(workflows)}**. Each operational scenario ran once with the production guards.",
        "",
        "Failed runs are counted separately from cases referred for manual investigation.",
        "",
    ]
    return "\n".join(body)


def validate_matrix(rows: list[Wire], workflow: dict[str, Wire]) -> None:
    if len(rows) != 300 or len(workflow) != 10:
        raise RuntimeError("the locked matrix is incomplete")
    if any(row["observed"]["outcome"] == "failure" for row in rows):
        raise RuntimeError("replay had infrastructure/provider failures; inspect records.jsonl")
    if any(row["observed"]["precedent_leak"] for row in rows):
        raise RuntimeError("a same-source or held-out precedent leaked into retrieval")
    if not all(value["passed"] for value in workflow.values()):
        raise RuntimeError("at least one operational policy/CAS/recovery drill failed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recording", type=Path, default=DEFAULT_RECORDING)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--capture", action="store_true", help="generate synthetic wire recording")
    parser.add_argument("--disposable-db", action="store_true", required=True)
    args = parser.parse_args()
    samples = load_suite()
    capture = CompactCapture() if args.capture else None
    transport = capture or ReplayTransport(args.recording)
    rows, workflows = asyncio.run(evaluate(samples, transport))
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "records.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
        newline="\n",
    )
    (args.output / "summary.md").write_text(
        summary(rows, workflows),
        encoding="utf-8",
        newline="\n",
    )
    validate_matrix(rows, workflows)
    if capture is not None:
        write_recording(args.recording, "synthetic_baseline", capture.calls, compact=True)
    print(f"{len(rows)} ablation rows, {len(workflows)} operational drills")


if __name__ == "__main__":
    main()
