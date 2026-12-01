from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from claimledger.contracts import (
    CaseSummary,
    Contract,
    FieldChange,
    HeldRun,
    PrecedentRef,
    Proposal,
    RejectedClause,
    Revision,
    RunRejected,
    TraceDetail,
    VisualCheck,
)
from claimledger.evidence import EvidenceItem, content_hash, normalize_text
from claimledger.execution import Cents, RefundLimits, check_refund
from claimledger.retrieval.hybrid import ACTIVE, COLUMNS, Candidate
from claimledger.retrieval.policies import policy_limit
from claimledger.storage.diff import proposal_diff
from claimledger.storage.repository import (
    CASE_COLUMNS,
    EVIDENCE_COLUMNS,
    REVISION_COLUMNS,
    CaseMissing,
    Repository,
    _append,
    _lock_case,
    lock_order,
)

POLICY_LOCK = 43121001


class InvestigationInput(Contract):
    case: CaseSummary
    supplement_id: str | None = None
    media_ids: list[str]
    policy_epoch: int
    as_of: datetime
    trigger: Literal["investigation", "policy_change"]
    evaluation_split: Literal["development", "holdout"] | None = None


async def epoch(conn: AsyncConnection[DictRow]) -> int:
    row = await (
        await conn.execute("SELECT coalesce(max(policy_epoch), 1) AS epoch FROM policy_clauses")
    ).fetchone()
    assert row is not None
    return row["epoch"]


class InvestigationRepository(Repository):
    async def attachment(self, case_id: str, media_id: str) -> DictRow | None:
        async with self.pool.connection() as conn:
            return await (
                await conn.execute(
                    """SELECT meta_json->>'mime' AS mime,
                meta_json->>'image_base64' AS image_base64 FROM evidence_items
                WHERE case_id=%s AND evidence_id=%s AND meta_json->>'origin'='attachment'""",
                    (case_id, media_id),
                )
            ).fetchone()

    async def evaluation_input(self, case_id: str, policy_epoch: int) -> InvestigationInput:
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    f"""
                    SELECT {CASE_COLUMNS}, c.media_refs, c.evaluation_split,
                        statement_timestamp() AS as_of
                    FROM dispute_cases c
                    WHERE c.case_id = %s AND c.evaluation_split IN ('development', 'holdout')
                    """,
                    (case_id,),
                )
            ).fetchone()
        if row is None:
            raise CaseMissing(case_id)
        return InvestigationInput(
            media_ids=row.pop("media_refs"),
            as_of=row.pop("as_of"),
            evaluation_split=row.pop("evaluation_split"),
            case=CaseSummary.model_validate(row),
            policy_epoch=policy_epoch,
            trigger="investigation",
        )

    async def begin(
        self,
        case_id: str,
        run_id: UUID,
        trigger: Literal["investigation", "policy_change"] = "investigation",
        mode: Literal["live", "replay"] = "replay",
        resume: UUID | None = None,
    ) -> InvestigationInput:
        async with self.pool.connection() as conn:
            await conn.execute("SELECT pg_advisory_xact_lock_shared(%s)", (POLICY_LOCK,))
            await _lock_case(conn, case_id)
            row = await (
                await conn.execute(
                    f"""
                    SELECT {CASE_COLUMNS}, c.media_refs, c.supplement_id,
                        c.external_freeze_flag, c.active_run_id,
                        least(statement_timestamp(),
                            (o.items_json->0->>'policy_event_at')::timestamptz) AS as_of
                    FROM dispute_cases c JOIN orders o USING(order_id) WHERE c.case_id = %s
                    """,
                    (case_id,),
                )
            ).fetchone()
            assert row is not None
            status = row["status"]
            frozen = row.pop("external_freeze_flag")
            active_id = row.pop("active_run_id")
            permitted = {"open", "review", "stale"} if resume is None else {"held"}
            if trigger == "policy_change":
                permitted = {"stale"}
            if frozen or status not in permitted or (resume is not None and active_id != resume):
                raise RunRejected("case_not_available")
            media = row.pop("media_refs")
            supplement = row.pop("supplement_id")
            if supplement:
                media = (
                    [supplement]
                    if await (
                        await conn.execute(
                            "SELECT 1 FROM evidence_items WHERE evidence_id=%s AND "
                            "meta_json->>'origin'='attachment'",
                            (supplement,),
                        )
                    ).fetchone()
                    else []
                )
            as_of = row.pop("as_of")
            await conn.execute(
                """
                UPDATE dispute_cases
                SET status = 'investigating', active_run_id = %s, hold_reason = %s
                WHERE case_id = %s
                """,
                (run_id, "policy_change" if trigger == "policy_change" else None, case_id),
            )
            await _append(conn, case_id, run_id, "run.started", TraceDetail(mode=mode))
            return InvestigationInput(
                case=CaseSummary.model_validate(row),
                media_ids=media,
                supplement_id=supplement,
                policy_epoch=await epoch(conn),
                as_of=as_of,
                trigger=trigger,
            )

    async def store_evidence(
        self,
        case_id: str,
        source: Literal["POLICY", "TOOL", "MEDIA"],
        document: str,
        text: str,
    ) -> EvidenceItem:
        original = normalize_text(text)
        digest = content_hash(original)
        item = EvidenceItem(
            evidence_id=f"{case_id}-{source.lower()}-{document}-{digest[:20]}",
            case_id=case_id,
            source_type=source,
            norm_text_utf8_lf=original,
            content_hash=digest,
        )
        async with self.pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO evidence_items
                    (evidence_id, case_id, source_type, norm_text_utf8_lf, content_hash, meta_json,
                     seed_version)
                VALUES (%s, %s, %s, %s, %s, %s, 1) ON CONFLICT (evidence_id) DO NOTHING
                """,
                (
                    item.evidence_id,
                    case_id,
                    source,
                    original,
                    digest,
                    Jsonb({"document": document}),
                ),
            )
        return item

    async def original(self, case_id: str, evidence_id: str) -> EvidenceItem:
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    f"""
                    SELECT {EVIDENCE_COLUMNS} FROM evidence_items
                    WHERE case_id = %s AND evidence_id = %s
                    """,
                    (case_id, evidence_id),
                )
            ).fetchone()
        if row is None:
            raise CaseMissing(evidence_id)
        return EvidenceItem.model_validate(row)

    async def hold(self, case_id: str, result: HeldRun) -> None:
        async with self.pool.connection() as conn:
            await _lock_case(conn, case_id)
            cursor = await conn.execute(
                """
                UPDATE dispute_cases SET status = 'held', hold_reason = %s
                WHERE case_id = %s AND active_run_id = %s AND status = 'investigating'
                """,
                (result.reason, case_id, result.run_id),
            )
            if cursor.rowcount:
                await _append(
                    conn,
                    case_id,
                    result.run_id,
                    "run.held",
                    TraceDetail(code=result.reason, visual_checks=result.visual_checks),
                )

    async def save_investigation(
        self,
        inputs: InvestigationInput,
        run_id: UUID,
        proposal: Proposal,
        chosen: Candidate,
        evidence: list[str],
        rejected: list[RejectedClause],
        visuals: list[VisualCheck],
        precedents: list[PrecedentRef],
    ) -> Revision:
        case_id = inputs.case.case_id
        async with self.pool.connection() as conn:
            await conn.execute("SELECT pg_advisory_xact_lock_shared(%s)", (POLICY_LOCK,))
            await _lock_case(conn, case_id)
            old = await (
                await conn.execute(
                    f"SELECT {REVISION_COLUMNS} FROM case_revisions WHERE run_id = %s",
                    (run_id,),
                )
            ).fetchone()
            if old is not None:
                return Revision.model_validate(old)
            await lock_order(conn, inputs.case.order_id)
            row = await (
                await conn.execute(
                    """
                    SELECT o.paid_cents, o.refunded_cents, o.items_json, c.external_freeze_flag,
                        c.active_run_id, c.status, c.latest_revision_id, c.review_epoch,
                        least(statement_timestamp(),
                            (o.items_json->0->>'policy_event_at')::timestamptz) AS at,
                        c.requested_cents
                    FROM dispute_cases c JOIN orders o USING (order_id)
                    WHERE c.case_id = %s
                    """,
                    (case_id,),
                )
            ).fetchone()
            assert row is not None
            latest_epoch = await epoch(conn)
            if (
                row["active_run_id"] != run_id
                or row["status"] != "investigating"
                or row["external_freeze_flag"]
                or (latest_epoch != inputs.policy_epoch and row["review_epoch"] != latest_epoch)
            ):
                raise RunRejected("inputs_changed")
            clause = await (
                await conn.execute(
                    f"""
                    SELECT {COLUMNS} FROM policy_clauses WHERE clause_id = %s AND {ACTIVE}
                    """,
                    (
                        proposal.clause_id,
                        inputs.policy_epoch,
                        row["at"],
                        row["at"],
                        inputs.case.domain_type,
                    ),
                )
            ).fetchone()
            if clause is None or Candidate.model_validate(clause) != chosen:
                raise RunRejected("policy_changed")
            limits = RefundLimits(
                paid_cents=row["paid_cents"],
                refunded_cents=row["refunded_cents"],
                policy_cap_cents=policy_limit(
                    chosen.refund_cap_cents,
                    chosen.scope_json,
                    row["paid_cents"] - row["refunded_cents"],
                    (row["items_json"] or [{}])[0],
                ),
            )
            if proposal.limits != limits or check_refund(proposal.refund_cents, limits):
                raise RunRejected("ledger_changed")
            prior = None
            if row["latest_revision_id"] is not None:
                previous = await (
                    await conn.execute(
                        f"SELECT {REVISION_COLUMNS} FROM case_revisions WHERE revision_id = %s",
                        (row["latest_revision_id"],),
                    )
                ).fetchone()
                prior = Revision.model_validate(previous)
            changes = list(proposal_diff(prior, proposal))
            # The held investigation is an immutable non-monetary first assessment.
            first_held = None
            if inputs.supplement_id and (
                prior is None or inputs.supplement_id not in prior.evidence_ids
            ):
                first_held = await (
                    await conn.execute(
                        """SELECT detail_json->>'code' AS reason FROM trace_spans
                    WHERE case_id=%s AND node_name='run.held' ORDER BY seq DESC LIMIT 1""",
                        (case_id,),
                    )
                ).fetchone()

                changes.append(
                    FieldChange(
                        field="supplement",
                        before=(first_held or {}).get("reason", "待审"),
                        after=inputs.supplement_id,
                    )
                )
            record = await (
                await conn.execute(
                    f"""
                    INSERT INTO case_revisions (
                        revision_id, case_id, run_id, rev_number, policy_epoch, trigger_type,
                        evidence_ids, applied_clauses, rejected_clauses, visual_checks,
                        proposal_json, diff_from_prev, used_precedents
                    ) VALUES (%s, %s, %s,
                        (SELECT coalesce(max(rev_number), 0) + 1 FROM case_revisions
                         WHERE case_id = %s),
                        %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING {REVISION_COLUMNS}
                    """,
                    (
                        uuid4(),
                        case_id,
                        run_id,
                        case_id,
                        inputs.policy_epoch,
                        inputs.trigger,
                        Jsonb(evidence),
                        Jsonb([proposal.clause_id]),
                        Jsonb([item.model_dump(mode="json") for item in rejected]),
                        Jsonb([item.model_dump(mode="json") for item in visuals]),
                        Jsonb(proposal.model_dump(mode="json")),
                        Jsonb([item.model_dump(mode="json") for item in changes]),
                        Jsonb([item.model_dump(mode="json") for item in precedents]),
                    ),
                )
            ).fetchone()
            revision = Revision.model_validate(record)
            await conn.execute(
                """
                UPDATE dispute_cases SET latest_revision_id = %s, status = 'review',
                    review_epoch = %s, hold_reason = NULL, active_run_id = NULL WHERE case_id = %s
                """,
                (revision.revision_id, latest_epoch, case_id),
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


class LedgerAmounts(Contract):
    paid_cents: Cents
    refunded_cents: Cents
    remaining_cents: Cents
    gift_opened: bool | None = None
    category: str | None = None
    promotion: bool = False
    channel: str | None = None
    scenario: str | None = None
    item_price_cents: Cents | None = None
    opened_gift_value_cents: Cents | None = None
    fulfilled_nonrefundable_cents: Cents | None = None
