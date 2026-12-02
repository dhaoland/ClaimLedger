import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import cast

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row

from claimledger.providers.replay import Wire


def read_security() -> TransportSecuritySettings:
    return TransportSecuritySettings(
        allowed_hosts=["mcp-read:*", "127.0.0.1:*", "localhost:*"],
        allowed_origins=[],
        enable_dns_rebinding_protection=True,
    )


@asynccontextmanager
async def ledger() -> AsyncIterator[AsyncConnection[DictRow]]:
    dsn = os.environ["EVIDENCE_DATABASE_URL"]
    async with await AsyncConnection[DictRow].connect(dsn, row_factory=dict_row) as conn:
        await conn.execute("SET TRANSACTION READ ONLY")
        yield conn


async def order(conn: AsyncConnection[DictRow], order_id: str) -> DictRow:
    row = await (
        await conn.execute(
            """
            SELECT paid_cents, refunded_cents, items_json, timeline_events
            FROM orders WHERE order_id = %s
            """,
            (order_id,),
        )
    ).fetchone()
    if row is None:
        raise ValueError("order_not_found")
    return row


def make_server() -> FastMCP:
    service = FastMCP(
        "ClaimLedger evidence",
        stateless_http=True,
        json_response=True,
        transport_security=read_security(),
    )

    @service.tool()
    async def order_breakdown(order_id: str) -> Wire:
        """Inspect the objective paid, previously refunded, and remaining amounts."""
        async with ledger() as conn:
            row = await order(conn, order_id)
        item = row["items_json"][0] if row["items_json"] else {}
        breakdown: Wire = {
            "paid_cents": row["paid_cents"],
            "refunded_cents": row["refunded_cents"],
            "remaining_cents": row["paid_cents"] - row["refunded_cents"],
            "gift_opened": item.get("gift_opened"),
            "category": item.get("category"),
            "promotion": item.get("promotion", False),
        }
        for key in ("channel", "scenario", "item_price_cents", "opened_gift_value_cents"):
            if key in item:
                breakdown[key] = item[key]
        if "fulfilled_nonrefundable_cents" in item:
            breakdown["fulfilled_nonrefundable_cents"] = item["fulfilled_nonrefundable_cents"]
        return breakdown

    @service.tool()
    async def shipment_identity(order_id: str) -> Wire:
        """Inspect the shipped model, batch code, and optional serial or bill number."""
        async with ledger() as conn:
            row = await order(conn, order_id)
        item = row["items_json"][0] if row["items_json"] else {}
        return {
            **{
                name: item.get(name)
                for name in ("model", "batch_code", "serial_number", "bill_number")
            },
            **{name: item[name] for name in ("visual_form", "warehouse_condition") if name in item},
        }

    @service.tool()
    async def objective_timeline(order_id: str) -> Wire:
        """Read the ordered logistics or billing events without altering the ledger."""
        async with ledger() as conn:
            row = await order(conn, order_id)
        return {"events": row["timeline_events"]}

    @service.tool()
    async def buyer_risk(order_id: str) -> Wire:
        """Read the aggregate dispute count and open external payment disputes."""
        async with ledger() as conn:
            row = await order(conn, order_id)
        events = cast(list[Wire], row["timeline_events"])
        return {
            "prior_disputes": sum(event.get("kind") == "prior_dispute" for event in events),
            "chargeback": any(event.get("kind") == "chargeback" for event in events),
        }

    return service


app = make_server().streamable_http_app()
