from hashlib import sha256
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from claimledger.contracts import Proposal, TraceDetail
from claimledger.execution.actions import ORDER, ActionName, ActionPayload, hash_for, key_for
from claimledger.providers.replay import Wire
from claimledger.storage.repository import _append, _lock_case, lock_order


class FulfillmentConflict(ValueError):
    pass


class Fulfillment:
    def __init__(
        self,
        pool: AsyncConnectionPool[AsyncConnection[DictRow]],
        *,
        delay_coupon_once: bool = False,
        lose_refund_receipt_once: bool = False,
    ) -> None:
        self.pool = pool
        self.delay_coupon_once = delay_coupon_once
        self.lose_refund_receipt_once = lose_refund_receipt_once

    async def execute(self, name: ActionName, key: str, digest: str) -> Wire:
        async with self.pool.connection() as conn:
            action = await self.find(conn, key)
            case_id: str = action["case_id"]
            await _lock_case(conn, case_id)
            action = await self.find(conn, key)
            if (
                action["tool_name"] != name
                or action["payload_hash"] != digest
                or key_for(case_id, action["revision_id"], name) != key
                or hash_for(name, action["payload_json"]) != digest
            ):
                raise FulfillmentConflict("action identity or payload hash changed")
            if action["status"] in {"succeeded", "blocked"}:
                return action["receipt_json"]
            payload = ActionPayload.model_validate(action["payload_json"])
            proposal = Proposal.model_validate(action["proposal_json"])
            expected = {
                "refund": proposal.refund_cents,
                "issue_compensation": proposal.compensation_cents,
                "send_ruling": 0,
            }
            note = proposal.rationale if name == "send_ruling" else None
            if payload.amount_cents != expected[name] or payload.rationale != note:
                raise FulfillmentConflict("action differs from the approved revision")
            result = await self.advance(conn, name, key, action, payload)
        if result["status"] == "retry":
            raise TimeoutError("simulated transient fulfillment failure")
        if name == "refund" and result["status"] == "succeeded" and self.lose_refund_receipt_once:
            raise TimeoutError("simulated reply loss after committing the refund")
        return result

    @staticmethod
    async def find(conn: AsyncConnection[DictRow], key: str) -> DictRow:
        record = await (
            await conn.execute(
                """
                SELECT a.*, r.run_id, r.proposal_json FROM action_executions a
                JOIN case_revisions r USING (revision_id) WHERE a.action_key = %s
                """,
                (key,),
            )
        ).fetchone()
        if record is None:
            raise FulfillmentConflict("action was not approved")
        return record

    async def advance(
        self,
        conn: AsyncConnection[DictRow],
        name: ActionName,
        key: str,
        action: DictRow,
        payload: ActionPayload,
    ) -> Wire:
        case_id: str = action["case_id"]
        revision_id: UUID = action["revision_id"]
        case = await (
            await conn.execute(
                """
                SELECT order_id, status, approved_revision_id, external_freeze_flag
                FROM dispute_cases WHERE case_id = %s
                """,
                (case_id,),
            )
        ).fetchone()
        assert case is not None
        if (
            case["external_freeze_flag"]
            or case["approved_revision_id"] != revision_id
            or case["status"] not in ("approved", "executing")
            or case["order_id"] != payload.order_id
        ):
            return await self.block(conn, action, "frozen_or_unapproved")
        earlier = ORDER[: ORDER.index(name)]
        if earlier:
            prior = await (
                await conn.execute(
                    """
                    SELECT status FROM action_executions
                    WHERE revision_id = %s AND tool_name = ANY(%s)
                    """,
                    (revision_id, list(earlier)),
                )
            ).fetchall()
            if any(row["status"] == "blocked" for row in prior):
                return await self.block(conn, action, "preceding_action_blocked")
            if any(row["status"] != "succeeded" for row in prior):
                raise FulfillmentConflict("preceding action pending")

        await lock_order(conn, payload.order_id)
        await conn.execute(
            "UPDATE dispute_cases SET status = 'executing' WHERE case_id = %s", (case_id,)
        )
        if name == "issue_compensation" and self.delay_coupon_once and action["attempts"] == 0:
            await self.record(conn, action, "retry", None)
            await _append(
                conn,
                case_id,
                action["run_id"],
                "fulfillment.retry",
                TraceDetail(tool_name=name, code="provider_timeout"),
            )
            return {"status": "retry"}
        if name == "refund":
            updated = await conn.execute(
                """
                UPDATE orders SET refunded_cents = refunded_cents + %s
                WHERE order_id = %s AND %s <= paid_cents - refunded_cents
                """,
                (payload.amount_cents, payload.order_id, payload.amount_cents),
            )
            if updated.rowcount != 1:
                return await self.block(conn, action, "order_balance_exhausted")

        receipt = {
            "status": "succeeded",
            "receipt_id": sha256(key.encode("ascii")).hexdigest()[:24],
            "kind": name,
            "order_id": payload.order_id,
            "amount_cents": payload.amount_cents,
        }
        await self.record(conn, action, "succeeded", receipt)
        await _append(
            conn,
            case_id,
            action["run_id"],
            "fulfillment.completed",
            TraceDetail(tool_name=name, revision_id=revision_id),
        )
        await conn.execute(
            """
            UPDATE dispute_cases SET status = 'executed'
            WHERE case_id = %s AND NOT EXISTS (
                SELECT 1 FROM action_executions WHERE revision_id = %s AND status <> 'succeeded'
            )
            """,
            (case_id, revision_id),
        )
        return receipt

    async def block(self, conn: AsyncConnection[DictRow], action: DictRow, reason: str) -> Wire:
        receipt = {"status": "blocked", "code": reason}
        await self.record(conn, action, "blocked", receipt)
        await conn.execute(
            """
            UPDATE dispute_cases SET status = 'held', hold_reason = %s
            WHERE case_id = %s AND status IN ('approved', 'executing')
            """,
            (reason, action["case_id"]),
        )
        await _append(
            conn,
            action["case_id"],
            action["run_id"],
            "fulfillment.blocked",
            TraceDetail(code=reason, tool_name=action["tool_name"]),
        )
        return receipt

    @staticmethod
    async def record(
        conn: AsyncConnection[DictRow], action: DictRow, status: str, receipt: Wire | None
    ) -> None:
        await conn.execute(
            """
            UPDATE action_executions SET status = %s, receipt_json = %s,
                attempts = attempts + 1, updated_at = statement_timestamp()
            WHERE action_key = %s
            """,
            (status, Jsonb(receipt) if receipt is not None else None, action["action_key"]),
        )
