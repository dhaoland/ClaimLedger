from uuid import uuid4

from psycopg.types.json import Jsonb

from claimledger.contracts import Revision, RunRejected
from claimledger.execution.fulfillment import Fulfillment
from claimledger.graphs.investigation import InvestigationGraph
from claimledger.providers.replay import Wire
from claimledger.storage.approval import (
    ApprovalConflict,
    ApprovalRequest,
    ApprovalService,
    ExternalEvent,
)
from claimledger.storage.policy_impact import PolicyImpactService, Publication, PublishPolicy
from claimledger.storage.precedents import DEMO_NOTE
from evals.suite import AdversarialSample


async def seed(graph: InvestigationGraph, samples: list[AdversarialSample]) -> None:
    async with graph.repo.pool.connection() as conn:
        prior = await (
            await conn.execute("SELECT 1 FROM dispute_cases WHERE case_id LIKE 'EV-%%' LIMIT 1")
        ).fetchone()
        if prior:
            raise RuntimeError("evaluation requires a fresh snapshot without assessment cases")
        for sample in samples:
            order_id = "ORDER-" + sample.case_id
            timeline: list[Wire] = [
                {
                    "kind": "ledger_record",
                    "at": "2026-11-09",
                    "detail": "已复核客观账单或签收记录，保留原始索引。",
                }
            ]
            timeline.extend(
                {
                    "kind": "audit_observation",
                    "sequence": index,
                    "detail": "记录与操作台账同源，保留字符和时间等字段供复核。",
                }
                for index in range(sample.noise_events)
            )
            await conn.execute(
                """
                INSERT INTO orders (
                    order_id, paid_cents, refunded_cents, items_json, timeline_events, seed_version
                ) VALUES (%s, %s, %s, %s, %s, 5)
                """,
                (
                    order_id,
                    sample.paid_cents,
                    sample.refunded_cents,
                    Jsonb([sample.order]),
                    Jsonb(timeline),
                ),
            )
            await conn.execute(
                """
                INSERT INTO dispute_cases (
                    case_id, order_id, title, domain_type, customer_claim, requested_cents,
                    media_refs, evaluation_split, seed_version
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 5)
                """,
                (
                    sample.case_id,
                    order_id,
                    sample.label,
                    sample.domain,
                    sample.claim,
                    sample.requested_cents,
                    Jsonb(sample.attachments),
                    sample.split,
                ),
            )
        await conn.execute(
            "UPDATE dispute_cases SET evaluation_split = 'development' WHERE case_id = 'CL-1006'"
        )


async def live_graph(
    graph: InvestigationGraph, case_id: str, *, policy_change: bool = False
) -> Revision:
    run_id = uuid4()
    trigger = "policy_change" if policy_change else "investigation"
    try:
        inputs = await graph.repo.begin(case_id, run_id, trigger)
        result = await graph.run(inputs, run_id)
    except RunRejected as error:
        raise RuntimeError(
            f"{case_id} could not produce the operational revision: {error}"
        ) from error
    if not isinstance(result, Revision):
        raise RuntimeError(f"{case_id} investigation held: {result.reason}")
    return result


async def prepare(
    graph: InvestigationGraph, samples: list[AdversarialSample]
) -> tuple[Publication, dict[str, Revision]]:
    await seed(graph, samples)
    previous = {}
    for sample in samples:
        if sample.workflow == "recall_diff":
            previous[sample.case_id] = await live_graph(graph, sample.case_id)
    precedent = await live_graph(graph, "CL-1006")
    approval = ApprovalService(graph.repo)
    manual = await approval.review(
        "CL-1006",
        ApprovalRequest(
            expected_revision_id=precedent.revision_id,
            decision="override",
            refund_cents=11000,
            note=DEMO_NOTE,
            remember_precedent=True,
        ),
    )
    card = await graph.precedents.distill(manual.revision_id)
    if card is None:
        raise RuntimeError("reviewed development precedent was not derived")
    # Clone the same vector with a held-out source to catch accidental data leakage.
    heldout = next(item for item in samples if item.split == "holdout")
    sentinel = await live_graph(graph, heldout.case_id)
    async with graph.repo.pool.connection() as conn:
        await conn.execute(
            """
            INSERT INTO precedent_memories (
                precedent_id, source_case_id, source_revision_id, scenario_summary,
                ruling_principle, scope_json, embedding
            ) SELECT %s, %s, %s, scenario_summary, 'Held-out reference for isolation checks',
                scope_json, embedding FROM precedent_memories WHERE precedent_id = %s
            """,
            (uuid4(), heldout.case_id, sentinel.revision_id, card.precedent_id),
        )
    policy = PolicyImpactService(graph.repo, graph.search.provider, graph.chat, "replay")
    return await policy.publish(PublishPolicy()), previous


async def exercise(
    graph: InvestigationGraph,
    sample: AdversarialSample,
    publication: Publication,
    previous: dict[str, Revision],
) -> Wire:
    cid = sample.case_id
    approval = ApprovalService(graph.repo)
    if sample.workflow == "recall_diff":
        old = previous[cid]
        try:
            await approval.review(
                cid, ApprovalRequest(expected_revision_id=old.revision_id, decision="approve")
            )
        except ApprovalConflict as error:
            conflict = str(error)
        else:
            raise AssertionError("stale policy revision passed CAS")
        updated = await live_graph(graph, cid, policy_change=True)
        return {
            "status": "recomputed",
            "cas_conflict": conflict,
            "affected": cid in publication.affected_case_ids,
            "before_cents": old.proposal.refund_cents,
            "after_cents": updated.proposal.refund_cents,
            "compensation_cents": updated.proposal.compensation_cents,
            "diff_fields": [item.field for item in updated.diff_from_prev],
        }
    revision = await live_graph(graph, cid)
    command = ApprovalRequest(expected_revision_id=revision.revision_id, decision="approve")
    if sample.workflow == "freeze_cas":
        kind = "withdrawal" if sample.case_id == "EV-046" else "chargeback"
        await approval.external_event(cid, ExternalEvent(kind=kind))
        try:
            await approval.review(cid, command)
        except ApprovalConflict as error:
            frozen = await graph.repo.dossier(cid)
            return {
                "status": "blocked",
                "cas_conflict": str(error),
                "frozen": frozen.external_freeze_flag,
                "actions": len(frozen.actions),
            }
        raise AssertionError("frozen case passed CAS")

    await approval.review(cid, command)
    async with graph.repo.pool.connection() as conn:
        actions = await (
            await conn.execute(
                """
                SELECT tool_name, action_key, payload_hash FROM action_executions
                WHERE case_id = %s AND revision_id = %s
                """,
                (cid, revision.revision_id),
            )
        ).fetchall()
    keys: dict[str, tuple[str, str]] = {
        row["tool_name"]: (row["action_key"], row["payload_hash"]) for row in actions
    }
    first = Fulfillment(graph.repo.pool, delay_coupon_once=True, lose_refund_receipt_once=True)
    for tool, key in (
        ("refund", keys["refund"]),
        ("issue_compensation", keys["issue_compensation"]),
    ):
        try:
            if tool == "refund":
                await first.execute("refund", *key)
            else:
                await first.execute("issue_compensation", *key)
        except TimeoutError:
            pass
        else:
            raise AssertionError(f"{tool} unexpectedly completed without the injected fault")
    restarted = Fulfillment(graph.repo.pool, delay_coupon_once=True)
    refund = await restarted.execute("refund", *keys["refund"])
    coupon = await restarted.execute("issue_compensation", *keys["issue_compensation"])
    await restarted.execute("send_ruling", *keys["send_ruling"])
    final = await graph.repo.dossier(cid)
    return {
        "status": final.case.status,
        "refund_cents": refund["amount_cents"],
        "compensation_cents": coupon["amount_cents"],
        "refund_attempts": next(
            item.attempts for item in final.actions if item.tool_name == "refund"
        ),
        "coupon_attempts": next(
            item.attempts for item in final.actions if item.tool_name == "issue_compensation"
        ),
        "ledger_delta_cents": final.limits.refunded_cents - sample.refunded_cents,
    }


def check_workflow(sample: AdversarialSample, report: Wire) -> bool:
    expected = sample.expected
    if sample.workflow == "recall_diff":
        return (
            report["status"] == "recomputed"
            and report["affected"]
            and report["after_cents"] == expected.refund_cents
            and report["compensation_cents"] == expected.compensation_cents
            and "compensation_cents" in report["diff_fields"]
            and report["cas_conflict"] == "case_not_pending_review"
        )
    if sample.workflow == "freeze_cas":
        return (
            report["status"] == "blocked"
            and report["cas_conflict"] == "case_frozen"
            and report["frozen"]
            and report["actions"] == 0
        )
    return (
        report["status"] == "executed"
        and report["refund_attempts"] == 1
        and report["coupon_attempts"] == 2
        and report["ledger_delta_cents"] == expected.refund_cents
        and report["refund_cents"] == expected.refund_cents
        and report["compensation_cents"] == expected.compensation_cents
    )
