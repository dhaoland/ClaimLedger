from typing import Literal, Self
from uuid import UUID, uuid4

from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb
from pydantic import Field, model_validator

from claimledger.contracts import Contract, Proposal, Revision, RunRejected, TraceDetail
from claimledger.execution import Cents, RefundLimits, check_refund
from claimledger.execution.actions import ActionName, ActionPayload, hash_for, key_for
from claimledger.retrieval.policies import policy_limit
from claimledger.storage.diff import proposal_diff
from claimledger.storage.investigation import POLICY_LOCK, InvestigationRepository, epoch
from claimledger.storage.repository import REVISION_COLUMNS, _append, _lock_case, lock_order


class ApprovalConflict(RuntimeError):
    pass


class ApprovalRequest(Contract):
    expected_revision_id: UUID
    decision: Literal["approve", "override", "reject"]
    refund_cents: Cents | None = None
    compensation_cents: Cents | None = None
    note: str = Field(default="", max_length=1600)
    remember_precedent: bool = False

    @model_validator(mode="after")
    def validate_override(self) -> Self:
        if self.decision == "override":
            if self.refund_cents is None or not self.note.strip():
                raise ValueError("override requires a refund and a review note")
        elif self.refund_cents is not None or self.compensation_cents is not None:
            raise ValueError("amounts require the override decision")
        if self.remember_precedent and self.decision != "override":
            raise ValueError("precedent capture requires an override")
        return self


class ExternalEvent(Contract):
    kind: Literal["chargeback", "withdrawal"]


async def enqueue(conn: AsyncConnection[DictRow], order_id: str, revision: Revision) -> None:
    proposal = revision.proposal
    actions: list[tuple[ActionName, ActionPayload]] = []
    if proposal.refund_cents:
        actions.append(
            ("refund", ActionPayload(order_id=order_id, amount_cents=proposal.refund_cents))
        )
    if proposal.compensation_cents:
        actions.append(
            (
                "issue_compensation",
                ActionPayload(order_id=order_id, amount_cents=proposal.compensation_cents),
            )
        )
    actions.append(("send_ruling", ActionPayload(order_id=order_id, rationale=proposal.rationale)))
    for name, payload in actions:
        body = payload.model_dump(mode="json")
        await conn.execute(
            """
            INSERT INTO action_executions (
                execution_id, case_id, revision_id, action_key, payload_hash, tool_name,
                payload_json, status
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, 'queued')
            """,
            (
                uuid4(),
                revision.case_id,
                revision.revision_id,
                key_for(revision.case_id, revision.revision_id, name),
                hash_for(name, body),
                name,
                Jsonb(body),
            ),
        )


async def persist_override(
    conn: AsyncConnection[DictRow],
    original: Revision,
    proposal: Proposal,
    command: ApprovalRequest,
    policy_epoch: int,
) -> Revision:
    row = await (
        await conn.execute(
            f"""
            INSERT INTO case_revisions (
                revision_id, case_id, run_id, rev_number, policy_epoch, trigger_type, evidence_ids,
                applied_clauses, rejected_clauses, visual_checks, proposal_json,
                review_note, remember_precedent, diff_from_prev, used_precedents
            )
            SELECT %s, case_id, %s, rev_number + 1, %s, 'manual_override', evidence_ids,
                applied_clauses, rejected_clauses, visual_checks, %s, %s, %s, %s, used_precedents
            FROM case_revisions WHERE revision_id = %s
            RETURNING {REVISION_COLUMNS}
            """,
            (
                uuid4(),
                uuid4(),
                policy_epoch,
                Jsonb(proposal.model_dump(mode="json")),
                command.note,
                command.remember_precedent,
                Jsonb(
                    [change.model_dump(mode="json") for change in proposal_diff(original, proposal)]
                ),
                original.revision_id,
            ),
        )
    ).fetchone()
    revision = Revision.model_validate(row)
    await _append(
        conn,
        revision.case_id,
        revision.run_id,
        "revision.saved",
        TraceDetail(revision_id=revision.revision_id),
    )
    return revision


class ApprovalService:
    def __init__(self, repository: InvestigationRepository) -> None:
        self.repo = repository

    async def review(self, case_id: str, command: ApprovalRequest) -> Revision:
        async with self.repo.pool.connection() as conn:
            await conn.execute("SELECT pg_advisory_xact_lock_shared(%s)", (POLICY_LOCK,))
            await _lock_case(conn, case_id)
            case = await (
                await conn.execute(
                    """
                    SELECT order_id, domain_type, status, requested_cents, latest_revision_id,
                        external_freeze_flag, review_epoch FROM dispute_cases WHERE case_id = %s
                    """,
                    (case_id,),
                )
            ).fetchone()
            assert case is not None
            if case["external_freeze_flag"]:
                raise ApprovalConflict("case_frozen")
            if case["latest_revision_id"] != command.expected_revision_id:
                raise ApprovalConflict("revision_changed")
            if case["status"] != "review":
                raise ApprovalConflict("case_not_pending_review")
            record = await (
                await conn.execute(
                    f"SELECT {REVISION_COLUMNS} FROM case_revisions WHERE revision_id = %s",
                    (command.expected_revision_id,),
                )
            ).fetchone()
            revision = Revision.model_validate(record)
            current = await epoch(conn)
            if (case["review_epoch"] or revision.policy_epoch) != current:
                raise ApprovalConflict("policy_changed")
            if command.decision == "reject":
                await conn.execute(
                    """
                    UPDATE dispute_cases SET status = 'rejected', hold_reason = %s
                    WHERE case_id = %s
                    """,
                    (command.note or "rejected_by_reviewer", case_id),
                )
                await _append(conn, case_id, revision.run_id, "review.rejected", TraceDetail())
                return revision
            await lock_order(conn, case["order_id"])
            proposal = await self.checked_proposal(conn, case, revision, command)
            if command.decision == "override":
                revision = await persist_override(conn, revision, proposal, command, current)
            cursor = await conn.execute(
                """
                UPDATE dispute_cases
                SET status = 'approved', latest_revision_id = %s, approved_revision_id = %s
                WHERE case_id = %s AND status = 'review' AND latest_revision_id = %s
                    AND external_freeze_flag = false
                """,
                (revision.revision_id, revision.revision_id, case_id, command.expected_revision_id),
            )
            if cursor.rowcount != 1:
                raise ApprovalConflict("case_changed")
            await enqueue(conn, case["order_id"], revision)
            await _append(
                conn,
                case_id,
                revision.run_id,
                "review.approved",
                TraceDetail(revision_id=revision.revision_id),
            )
            return revision

    async def checked_proposal(
        self,
        conn: AsyncConnection[DictRow],
        case: DictRow,
        revision: Revision,
        command: ApprovalRequest,
    ) -> Proposal:
        ledger = await (
            await conn.execute(
                """SELECT paid_cents, refunded_cents, items_json, least(statement_timestamp(),
                    (items_json->0->>'policy_event_at')::timestamptz) AS rule_at
                    FROM orders WHERE order_id = %s""",
                (case["order_id"],),
            )
        ).fetchone()
        if ledger is None:
            raise ApprovalConflict("ledger_changed")
        policy = await (
            await conn.execute(
                """
                SELECT refund_cap_cents, scope_json,
                    (scope_json->>'compensation_cents')::bigint AS coupon_cap
                FROM policy_clauses p WHERE clause_id = %s AND status = 'active'
                    AND policy_epoch <= %s AND effective_from <= %s
                    AND (effective_to IS NULL OR effective_to > %s)
                    AND NOT EXISTS (SELECT 1 FROM policy_clauses n
                        WHERE n.policy_epoch > %s AND n.status='active'
                        AND n.specificity_tier >= p.specificity_tier
                        AND n.effective_from <= %s AND (n.effective_to IS NULL OR n.effective_to>%s)
                        AND n.scope_json->>'domain'=%s
                        AND %s::jsonb @> (n.scope_json - 'domain' - 'compensation_cents'
                                                       - 'amount_rule'))
                """,
                (
                    revision.proposal.clause_id,
                    revision.policy_epoch,
                    ledger["rule_at"],
                    ledger["rule_at"],
                    revision.policy_epoch,
                    ledger["rule_at"],
                    ledger["rule_at"],
                    case["domain_type"],
                    Jsonb((ledger["items_json"] or [{}])[0]),
                ),
            )
        ).fetchone()
        if policy is None:
            raise ApprovalConflict("policy_changed")
        limits = RefundLimits(
            paid_cents=ledger["paid_cents"],
            refunded_cents=ledger["refunded_cents"],
            policy_cap_cents=policy_limit(
                policy["refund_cap_cents"],
                policy["scope_json"],
                ledger["paid_cents"] - ledger["refunded_cents"],
                (ledger["items_json"] or [{}])[0],
            ),
        )
        refund = (
            revision.proposal.refund_cents if command.refund_cents is None else command.refund_cents
        )
        coupon = (
            revision.proposal.compensation_cents
            if command.compensation_cents is None
            else command.compensation_cents
        )
        if check_refund(refund, limits) or refund > case["requested_cents"]:
            if command.decision == "override":
                raise RunRejected("override_over_refund_limit")
            raise ApprovalConflict("ledger_changed")
        if coupon > (policy["coupon_cap"] or 0):
            raise RunRejected("override_over_compensation_limit")
        return revision.proposal.model_copy(
            update={
                "refund_cents": refund,
                "compensation_cents": coupon,
                "rationale": command.note
                if command.decision == "override"
                else revision.proposal.rationale,
                "limits": limits,
            }
        )

    async def external_event(self, case_id: str, event: ExternalEvent) -> None:
        async with self.repo.pool.connection() as conn:
            await _lock_case(conn, case_id)
            await conn.execute(
                """
                UPDATE dispute_cases SET external_freeze_flag = true, hold_reason = %s,
                    status = CASE WHEN status = 'executed' THEN 'executed' ELSE %s END
                WHERE case_id = %s
                """,
                (event.kind, "held" if event.kind == "chargeback" else "rejected", case_id),
            )
            await _append(conn, case_id, uuid4(), "case.frozen", TraceDetail(code=event.kind))
