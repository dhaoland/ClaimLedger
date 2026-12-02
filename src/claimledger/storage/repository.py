from uuid import UUID, uuid4

from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from claimledger.contracts import (
    ActionSummary,
    CaseDossier,
    EventName,
    QueueCase,
    Revision,
    TraceDetail,
    TraceEvent,
)
from claimledger.evidence import EvidenceItem
from claimledger.execution import RefundLimits

CASE_COLUMNS = """
    c.case_id, c.order_id, c.domain_type, c.title, c.customer_claim, c.requested_cents,
    c.status, c.hold_reason
"""
QUEUE_COLUMNS = (
    CASE_COLUMNS
    + """,
    coalesce(o.items_json->0->>'currency','CNY') AS currency,
    coalesce(o.items_json->0->'sources','[]') AS sources,
    CASE WHEN EXISTS (SELECT 1 FROM action_executions a WHERE a.case_id=c.case_id
                 AND a.tool_name IN ('refund','issue_compensation') AND a.status='succeeded')
            THEN 'fulfilled'
         WHEN c.status IN ('approved','executing') OR EXISTS (
             SELECT 1 FROM action_executions a WHERE a.case_id=c.case_id
                 AND a.status IN ('queued','retry')) THEN 'in_progress'
         ELSE 'unexecuted' END AS fulfillment_state,
    CASE WHEN c.external_freeze_flag AND c.hold_reason='chargeback' THEN 'chargeback'
         WHEN c.status IN ('executed','rejected') THEN 'closed'
         WHEN c.status='held' THEN 'needs_evidence'
         WHEN c.status='review' THEN 'review'
         WHEN c.status IN ('approved','executing') THEN 'fulfillment'
         ELSE 'investigation' END AS dispute_state
"""
)
EVIDENCE_COLUMNS = "evidence_id, case_id, source_type, norm_text_utf8_lf, content_hash"
REVISION_COLUMNS = """
    revision_id, case_id, run_id, rev_number, policy_epoch, trigger_type, evidence_ids,
    applied_clauses, rejected_clauses, visual_checks, proposal_json AS proposal, created_at,
    review_note, remember_precedent, diff_from_prev, used_precedents
"""
TRACE_COLUMNS = "span_id, case_id, run_id, seq, node_name, detail_json AS detail, created_at"


class CaseMissing(LookupError):
    pass


class Repository:
    def __init__(self, pool: AsyncConnectionPool[AsyncConnection[DictRow]]) -> None:
        self.pool = pool

    async def list_cases(self) -> list[QueueCase]:
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    f"SELECT {QUEUE_COLUMNS} FROM dispute_cases c "
                    "JOIN orders o USING(order_id) ORDER BY c.case_id"
                )
            ).fetchall()
        return [QueueCase.model_validate(row) for row in rows]

    async def dossier(self, case_id: str) -> CaseDossier:
        async with self.pool.connection() as conn:
            await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            row = await (
                await conn.execute(
                    f"""
                    SELECT {QUEUE_COLUMNS}, c.latest_revision_id, c.active_run_id,
                        c.media_refs, c.supplement_id,
                        o.paid_cents, o.refunded_cents, c.external_freeze_flag
                    FROM dispute_cases c JOIN orders o USING (order_id)
                    WHERE c.case_id = %s
                    """,
                    (case_id,),
                )
            ).fetchone()
            if row is None:
                raise CaseMissing(case_id)
            latest = row.pop("latest_revision_id")
            active = row.pop("active_run_id")
            media = row.pop("media_refs")
            supplement = row.pop("supplement_id")
            if (
                supplement
                and supplement not in media
                and await (
                    await conn.execute(
                        "SELECT 1 FROM evidence_items WHERE evidence_id=%s AND "
                        "meta_json->>'origin'='attachment'",
                        (supplement,),
                    )
                ).fetchone()
            ):
                media.append(supplement)
            paid = row.pop("paid_cents")
            refunded = row.pop("refunded_cents")
            frozen = row.pop("external_freeze_flag")
            evidence = await _evidence(conn, case_id)
            revision = None
            if latest is not None:
                snapshot = await (
                    await conn.execute(
                        f"SELECT {REVISION_COLUMNS} FROM case_revisions WHERE revision_id = %s",
                        (latest,),
                    )
                ).fetchone()
                revision = Revision.model_validate(snapshot)
            visuals = revision.visual_checks if revision else ()
            if active is not None and row["status"] == "held":
                held = await (
                    await conn.execute(
                        """
                        SELECT detail_json FROM trace_spans
                        WHERE case_id = %s AND run_id = %s AND node_name = 'run.held'
                        ORDER BY seq DESC LIMIT 1
                        """,
                        (case_id, active),
                    )
                ).fetchone()
                if held is not None:
                    visuals = TraceDetail.model_validate(held["detail_json"]).visual_checks
            actions = await (
                await conn.execute(
                    """
                    SELECT action_key, tool_name, status, attempts, receipt_json
                    FROM action_executions
                    WHERE case_id = %s AND revision_id = %s ORDER BY tool_name
                    """,
                    (case_id, latest),
                )
            ).fetchall()
        return CaseDossier(
            case=QueueCase.model_validate(row),
            limits=RefundLimits(
                paid_cents=paid,
                refunded_cents=refunded,
                policy_cap_cents=revision.proposal.limits.policy_cap_cents if revision else 0,
            ),
            evidence=evidence,
            revision=revision,
            media_ids=media,
            visual_checks=visuals,
            active_run_id=active,
            external_freeze_flag=frozen,
            actions=tuple(ActionSummary.model_validate(item) for item in actions),
        )

    async def append(
        self,
        case_id: str,
        run_id: UUID,
        event: EventName,
        detail: TraceDetail | None = None,
    ) -> None:
        async with self.pool.connection() as conn:
            await _lock_case(conn, case_id)
            await _append(conn, case_id, run_id, event, detail or TraceDetail())

    async def events_after(self, case_id: str, seq: int) -> list[TraceEvent]:
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    f"""
                    SELECT {TRACE_COLUMNS} FROM trace_spans
                    WHERE case_id = %s AND seq > %s ORDER BY seq LIMIT 100
                    """,
                    (case_id, seq),
                )
            ).fetchall()
        return [TraceEvent.model_validate(row) for row in rows]

    async def case_exists(self, case_id: str) -> bool:
        async with self.pool.connection() as conn:
            return (
                await (
                    await conn.execute("SELECT 1 FROM dispute_cases WHERE case_id = %s", (case_id,))
                ).fetchone()
                is not None
            )


async def _evidence(conn: AsyncConnection[DictRow], case_id: str) -> list[EvidenceItem]:
    rows = await (
        await conn.execute(
            f"""
            SELECT {EVIDENCE_COLUMNS}, coalesce(meta_json->>'origin', CASE source_type
                WHEN 'POLICY' THEN 'policy' WHEN 'TOOL' THEN 'erp_ledger'
                ELSE 'vision_extracted' END) AS origin FROM evidence_items WHERE case_id = %s
            ORDER BY source_type, evidence_id
            """,
            (case_id,),
        )
    ).fetchall()
    return [EvidenceItem.model_validate(row) for row in rows]


async def _lock_case(conn: AsyncConnection[DictRow], case_id: str) -> None:
    row = await (
        await conn.execute(
            "SELECT case_id FROM dispute_cases WHERE case_id = %s FOR UPDATE", (case_id,)
        )
    ).fetchone()
    if row is None:
        raise CaseMissing(case_id)


async def lock_order(conn: AsyncConnection[DictRow], order_id: str) -> None:
    await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 430721))", (order_id,))


async def _append(
    conn: AsyncConnection[DictRow],
    case_id: str,
    run_id: UUID,
    event: EventName,
    detail: TraceDetail,
) -> None:
    # The caller holds the case row lock until the event and its effects are committed.
    await conn.execute(
        """
        INSERT INTO trace_spans (span_id, case_id, run_id, seq, node_name, detail_json)
        VALUES (%s, %s, %s,
            (SELECT coalesce(max(seq), 0) + 1 FROM trace_spans WHERE case_id = %s), %s, %s)
        """,
        (
            uuid4(),
            case_id,
            run_id,
            case_id,
            event,
            Jsonb(detail.model_dump(mode="json", exclude_none=True)),
        ),
    )
