from uuid import UUID, uuid4

from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from claimledger.contracts import (
    CaseDossier,
    CaseSummary,
    EventName,
    Proposal,
    Revision,
    RunInput,
    RunRejected,
    TraceDetail,
    TraceEvent,
)
from claimledger.evidence import EvidenceItem
from claimledger.execution import RefundLimits

CASE_COLUMNS = (
    "c.case_id, c.order_id, c.domain_type, c.title, c.customer_claim, c.requested_cents, c.status"
)
LIMIT_COLUMNS = "o.paid_cents, o.refunded_cents, p.refund_cap_cents AS policy_cap_cents"
EVIDENCE_COLUMNS = "evidence_id, case_id, source_type, norm_text_utf8_lf, content_hash"
REVISION_COLUMNS = """
    revision_id, case_id, run_id, rev_number, policy_epoch, trigger_type, evidence_ids,
    applied_clauses, proposal_json AS proposal, created_at
"""
TRACE_COLUMNS = "span_id, case_id, run_id, seq, node_name, detail_json AS detail, created_at"


class CaseMissing(LookupError):
    pass


class Repository:
    def __init__(self, pool: AsyncConnectionPool[AsyncConnection[DictRow]]) -> None:
        self.pool = pool

    async def list_cases(self) -> list[CaseSummary]:
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(f"SELECT {CASE_COLUMNS} FROM dispute_cases c ORDER BY c.case_id")
            ).fetchall()
        return [CaseSummary.model_validate(row) for row in rows]

    async def dossier(self, case_id: str) -> CaseDossier:
        async with self.pool.connection() as conn:
            await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            row = await (
                await conn.execute(
                    f"""
                SELECT {CASE_COLUMNS}, {LIMIT_COLUMNS}, latest_revision_id
                FROM dispute_cases c JOIN orders o USING (order_id)
                JOIN policy_clauses p ON p.clause_id = c.demo_clause_id
                WHERE c.case_id = %s
            """,
                    (case_id,),
                )
            ).fetchone()
            if row is None:
                raise CaseMissing(case_id)
            latest = row.pop("latest_revision_id")
            limits = _take_limits(row)
            evidence = await _evidence(conn, case_id)
            revision = None
            if latest is not None:
                revision_row = await (
                    await conn.execute(
                        f"""
                    SELECT {REVISION_COLUMNS} FROM case_revisions WHERE revision_id = %s
                """,
                        (latest,),
                    )
                ).fetchone()
                revision = Revision.model_validate(revision_row)
        return CaseDossier(
            case=CaseSummary.model_validate(row),
            limits=limits,
            evidence=evidence,
            revision=revision,
        )

    async def run_input(self, case_id: str) -> RunInput:
        async with self.pool.connection() as conn:
            return await _run_input(conn, case_id)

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
                    await conn.execute(
                        "SELECT 1 FROM dispute_cases WHERE case_id = %s",
                        (case_id,),
                    )
                ).fetchone()
                is not None
            )

    async def save_revision(self, run: RunInput, run_id: UUID, proposal: Proposal) -> Revision:
        case_id = run.case.case_id
        async with self.pool.connection() as conn:
            await _lock_case(conn, case_id)
            existing = await (
                await conn.execute(
                    f"""
                SELECT {REVISION_COLUMNS} FROM case_revisions WHERE case_id = %s AND run_id = %s
            """,
                    (case_id, run_id),
                )
            ).fetchone()
            if existing is not None:
                return Revision.model_validate(existing)
            current = await _run_input(conn, case_id)
            if (
                current.limits,
                current.clause_id,
                current.policy_epoch,
                current.policy_evidence,
            ) != (
                run.limits,
                run.clause_id,
                run.policy_epoch,
                run.policy_evidence,
            ):
                raise RunRejected("inputs_changed")
            evidence = await _evidence(conn, case_id)
            evidence_ids = [item.evidence_id for item in evidence]
            row = await (
                await conn.execute(
                    f"""
                INSERT INTO case_revisions (
                    revision_id, case_id, run_id, rev_number, policy_epoch, trigger_type,
                    evidence_ids, applied_clauses, proposal_json
                ) VALUES (%s, %s, %s,
                    (SELECT coalesce(max(rev_number), 0) + 1 FROM case_revisions
                     WHERE case_id = %s),
                    %s, 'demo_run', %s, %s, %s)
                RETURNING {REVISION_COLUMNS}
            """,
                    (
                        uuid4(),
                        case_id,
                        run_id,
                        case_id,
                        run.policy_epoch,
                        Jsonb(evidence_ids),
                        Jsonb([proposal.clause_id]),
                        Jsonb(proposal.model_dump(mode="json")),
                    ),
                )
            ).fetchone()
            revision = Revision.model_validate(row)
            await conn.execute(
                """
                UPDATE dispute_cases SET latest_revision_id = %s, status = 'review'
                WHERE case_id = %s
            """,
                (revision.revision_id, case_id),
            )
            await _append(conn, case_id, run_id, "guard.accepted", TraceDetail())
            await _append(
                conn,
                case_id,
                run_id,
                "revision.saved",
                TraceDetail(revision_id=revision.revision_id),
            )
        return revision


def _take_limits(row: DictRow) -> RefundLimits:
    return RefundLimits(
        paid_cents=row.pop("paid_cents"),
        refunded_cents=row.pop("refunded_cents"),
        policy_cap_cents=row.pop("policy_cap_cents"),
    )


async def _evidence(conn: AsyncConnection[DictRow], case_id: str) -> list[EvidenceItem]:
    rows = await (
        await conn.execute(
            f"""
        SELECT {EVIDENCE_COLUMNS} FROM evidence_items WHERE case_id = %s ORDER BY source_type
    """,
            (case_id,),
        )
    ).fetchall()
    return [EvidenceItem.model_validate(row) for row in rows]


async def _lock_case(conn: AsyncConnection[DictRow], case_id: str) -> None:
    row = await (
        await conn.execute(
            "SELECT case_id FROM dispute_cases WHERE case_id = %s FOR UPDATE",
            (case_id,),
        )
    ).fetchone()
    if row is None:
        raise CaseMissing(case_id)


async def _run_input(conn: AsyncConnection[DictRow], case_id: str) -> RunInput:
    row = await (
        await conn.execute(
            f"""
        SELECT {CASE_COLUMNS}, {LIMIT_COLUMNS}, p.clause_id, p.policy_epoch, p.norm_content,
            p.status = 'active' AND p.effective_from <= statement_timestamp()
                AND (p.effective_to IS NULL OR p.effective_to > statement_timestamp()) AS is_current
        FROM dispute_cases c JOIN orders o USING (order_id)
        JOIN policy_clauses p ON p.clause_id = c.demo_clause_id WHERE c.case_id = %s
        FOR SHARE OF o, p
    """,
            (case_id,),
        )
    ).fetchone()
    if row is None:
        raise CaseMissing(case_id)
    if not row.pop("is_current"):
        raise RunRejected("policy_inactive")
    limits = _take_limits(row)
    clause = row.pop("clause_id")
    epoch = row.pop("policy_epoch")
    original = row.pop("norm_content")
    rows = await (
        await conn.execute(
            f"""
        SELECT {EVIDENCE_COLUMNS} FROM evidence_items
        WHERE case_id = %s AND source_type = 'POLICY' AND meta_json->>'clause_id' = %s LIMIT 2
    """,
            (case_id, clause),
        )
    ).fetchall()
    if len(rows) != 1 or rows[0]["norm_text_utf8_lf"] != original:
        raise RunRejected("policy_evidence_mismatch")
    return RunInput(
        case=CaseSummary.model_validate(row),
        limits=limits,
        clause_id=clause,
        policy_epoch=epoch,
        policy_evidence=EvidenceItem.model_validate(rows[0]),
    )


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
