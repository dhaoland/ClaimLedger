"""Capture or replay the locked paired assessment on a disposable Compose volume."""

import argparse
import asyncio
import json
import math
import os
from collections import defaultdict
from collections.abc import Callable
from contextvars import ContextVar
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
from claimledger.providers.deepseek import ChatProvider, Usage
from claimledger.providers.recording import LiveRecorder
from claimledger.providers.replay import (
    Operation,
    ReplayTransport,
    Transport,
    Wire,
    recording_scope,
)
from claimledger.providers.runtime import ProviderMode, provider
from claimledger.providers.search import SearchProvider
from claimledger.retrieval.hybrid import HybridSearch
from claimledger.retrieval.policies import PolicyTokenizer, load_policies
from claimledger.settings import database_url
from claimledger.storage.investigation import InvestigationRepository
from claimledger.storage.seed import seed_database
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


run_usage: ContextVar[list[Usage] | None] = ContextVar("run_usage", default=None)


class MeteredTransport:
    def __init__(self, transport: Transport) -> None:
        self.transport = transport

    async def exchange(self, operation: Operation, request: Wire) -> Wire:
        response = await self.transport.exchange(operation, request)
        if operation == "chat" and (usage := run_usage.get()) is not None and response.get("usage"):
            usage.append(Usage.model_validate(response["usage"]))
        return response


async def metrics(repo: InvestigationRepository, run_id: UUID) -> Wire:
    async with repo.pool.connection() as conn:
        rows = await (
            await conn.execute(
                "SELECT node_name, detail_json FROM trace_spans WHERE run_id = %s ORDER BY seq",
                (run_id,),
            )
        ).fetchall()
    details = [TraceDetail.model_validate(row["detail_json"]) for row in rows]
    return {
        "repairs": sum(row["node_name"] == "guard.repair" for row in rows),
        "raw_context_units": sum(
            detail.raw_context_bytes or detail.raw_tokens or 0 for detail in details
        ),
        "compacted_context_units": sum(
            detail.compacted_context_bytes or detail.compacted_tokens or 0 for detail in details
        ),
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
    samples: list[AdversarialSample],
    transport: Transport,
    mode: ProviderMode,
    concurrency: int,
    on_row: Callable[[Wire], None],
) -> tuple[list[Wire], dict[str, Wire]]:
    transport = MeteredTransport(transport)
    search = SearchProvider(transport)
    # Pin the disposable assessment database to the exact policy corpus used at capture.
    async with await AsyncConnection.connect(database_url()) as conn:
        unseen = await (await conn.execute("SELECT 1 FROM case_revisions LIMIT 1")).fetchone()
        if unseen:
            raise RuntimeError("assessment requires an unused disposable database")
        await conn.execute(
            "DELETE FROM policy_clauses WHERE clause_id <> ALL(%s)",
            ([item.clause_id for item in load_policies(Path(__file__).with_name("policies-v2"))],),
        )
    await seed_database(
        search,
        mode,
        refresh_policy_vectors=True,
        historical=True,
        corpus=Path(__file__).with_name("policies-v2"),
    )
    async with AsyncConnectionPool[AsyncConnection[DictRow]](
        database_url(),
        kwargs={"row_factory": dict_row},
        open=False,
    ) as pool:
        repo = InvestigationRepository(pool)
        tokenizer = PolicyTokenizer(
            item.clause_id for item in load_policies(Path(__file__).with_name("policies-v2"))
        )
        chain = HybridSearch(pool, search, tokenizer)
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
        publication, previous, prep_errors = await prepare(production, samples, mode)
        print("Seed, reference precedent, and policy publication complete.", flush=True)
        eligible = {sample.case_id for sample in samples if sample.split == "development"}
        eligible.add("CL-1006")

        slots = asyncio.Semaphore(concurrency)

        async def assess(sample: AdversarialSample) -> list[Wire]:
            results: list[Wire] = []
            for arm in ARMS:
                async with slots:
                    run_id = uuid4()
                    at = perf_counter()
                    scope = recording_scope.set(f"{sample.case_id}/{arm.arm}")
                    usage: list[Usage] = []
                    usage_token = run_usage.set(usage)
                    try:
                        sample_input = await repo.evaluation_input(
                            sample.case_id, sample.policy_epoch
                        )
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
                    finally:
                        run_usage.reset(usage_token)
                        recording_scope.reset(scope)
                    latency = round(1000 * (perf_counter() - at), 3)
                    trace = await metrics(repo, run_id)
                    trace.update(
                        prompt_tokens=sum(item.prompt_tokens for item in usage),
                        completion_tokens=sum(item.completion_tokens for item in usage),
                        total_tokens=sum(item.total_tokens for item in usage),
                    )
                    row = {
                        "case_id": sample.case_id,
                        "dimension": sample.dimension.value,
                        "split": sample.split,
                        "experiment": arm.experiment,
                        "arm": arm.arm,
                        "expected": sample.expected.model_dump(mode="json", exclude_none=True),
                        "observed": observed,
                        "latency_ms": latency,
                        "metrics": trace,
                    }
                    results.append(row)
                    on_row(row)
            return results

        results = [
            row for group in await asyncio.gather(*(assess(s) for s in samples)) for row in group
        ]
        workflow = {}
        for sample in samples:
            if sample.workflow == "none":
                continue
            try:
                if sample.case_id in prep_errors:
                    raise RuntimeError(prep_errors[sample.case_id])
                report = await exercise(production, sample, publication, previous)
                passed = check_workflow(sample, report)
            except Exception as error:
                reason = (
                    str(error)
                    if type(error) in {RuntimeError, AssertionError}
                    else type(error).__name__
                )
                report = {"status": "failure", "reason": reason}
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


def summary(rows: list[Wire], workflows: dict[str, Wire], mode: ProviderMode) -> str:
    totals: dict[tuple[str, str, str], list[Wire]] = defaultdict(list)
    for row in rows:
        key = (row["experiment"], row["arm"])
        totals[(*key, "all")].append(row)
        totals[(*key, row["split"])].append(row)
    body = [
        f"# Locked adversarial assessment ({mode})",
        "",
        "50 cases, with 30 development and 20 holdout cases. Chat token counts come from "
        "the provider envelopes. Latency is per-run wall time in milliseconds.",
        "",
        "| Experiment | Arm | Split | N | Correct | Accuracy | Manual | Failed "
        "| Repaired runs / attempts | Refund breaches / proposals | P50 ms | P95 ms "
        "| Prompt tokens | Completion tokens | Thinking calls |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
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
        completion = sum(item["metrics"]["completion_tokens"] for item in samples)
        thinking = sum(item["metrics"]["thinking_calls"] for item in samples)
        repaired = sum(item["metrics"]["repairs"] > 0 for item in samples)
        repairs = sum(item["metrics"]["repairs"] for item in samples)
        body.append(
            f"| {experiment} | {arm} | {split} | {len(samples)} | {correct} | "
            f"{correct / len(samples):.1%} | {manual} | {failed} | {repaired}/{repairs} | "
            f"{breaches}/{proposals} | {percentile(timings, 0.5):.1f} | "
            f"{percentile(timings, 0.95):.1f} | {tokens} | {completion} | {thinking} |"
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
    all_only = sum(
        a["observed"]["correct"] and not b["observed"]["correct"]
        for a, b in zip(all_values, adaptive, strict=True)
    )
    adaptive_only = sum(
        b["observed"]["correct"] and not a["observed"]["correct"]
        for a, b in zip(all_values, adaptive, strict=True)
    )
    delta = [b["latency_ms"] - a["latency_ms"] for a, b in zip(all_values, adaptive, strict=True)]
    body += [
        "",
        f"Exp-4 pairs complete **{len(pairs)}/50** with **{agreements}/{len(pairs)}** "
        "identical observed dispositions.",
        f"Only all-reasoning correct **{all_only}**. Only adaptive correct **{adaptive_only}**. "
        f"Median paired adaptive-minus-all latency **{percentile(delta, 0.5):.1f} ms**.",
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
    if any(row["observed"]["precedent_leak"] for row in rows):
        raise RuntimeError("a same-source or held-out precedent leaked into retrieval")


async def run(args: argparse.Namespace) -> None:
    samples = load_suite()
    args.output.mkdir(parents=True, exist_ok=True)
    mode: ProviderMode = "live" if args.live else "replay"
    with (args.output / "progress.jsonl").open("w", encoding="utf-8", newline="\n") as log:
        count = 0

        def progress(row: Wire) -> None:
            nonlocal count
            log.write(json.dumps(row, ensure_ascii=False) + "\n")
            log.flush()
            count += 1
            if count % 15 == 0:
                print(f"Completed {count}/300 ablation rows", flush=True)

        if args.live:
            async with provider(setting="live") as (_, live):
                recorder = LiveRecorder(live, concurrency=args.concurrency)
                try:
                    rows, workflows = await evaluate(
                        samples, recorder, mode, args.concurrency, progress
                    )
                except BaseException:
                    if recorder.entries:
                        recorder.save(args.output / "partial-provider.json")
                    raise
                validate_matrix(rows, workflows)
                recorder.save(args.recording)
                (args.output / "provider-calls.json").write_text(
                    json.dumps(recorder.live_calls) + "\n", encoding="utf-8", newline="\n"
                )
        else:
            replay = ReplayTransport(args.recording)
            rows, workflows = await evaluate(samples, replay, mode, args.concurrency, progress)
            if replay.misses:
                raise RuntimeError(f"Replay missed {len(replay.misses)} recorded requests")
    (args.output / "records.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
        newline="\n",
    )
    (args.output / "summary.md").write_text(
        summary(rows, workflows, mode),
        encoding="utf-8",
        newline="\n",
    )
    if args.compare:
        other = [json.loads(line) for line in args.compare.read_text(encoding="utf-8").splitlines()]

        def decisions(values: list[Wire]) -> list[Wire]:
            return [
                {key: value for key, value in row.items() if key != "latency_ms"} for row in values
            ]

        if decisions(other) != decisions(rows):
            raise RuntimeError("Replay decision, workflow, or token metrics differ from Live")
        print("Live decision, workflow and token metrics reproduced for all 300 rows.")
    validate_matrix(rows, workflows)
    print(f"{len(rows)} ablation rows, {len(workflows)} operational drills")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recording", type=Path, default=DEFAULT_RECORDING)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--live", action="store_true", help="run and record the configured live endpoints"
    )
    parser.add_argument("--concurrency", type=int, choices=(1, 2, 3), default=2)
    parser.add_argument(
        "--compare", type=Path, help="compare Replay to the supplied Live records.jsonl"
    )
    parser.add_argument("--disposable-db", action="store_true", required=True)
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
