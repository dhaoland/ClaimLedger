import os
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from claimledger.execution.actions import ActionName
from claimledger.execution.fulfillment import Fulfillment
from claimledger.providers.replay import Wire
from claimledger.settings import database_url


class ExecutionAuth:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            token = os.environ["FULFILLMENT_MCP_TOKEN"]
            header = Headers(scope=scope).get("authorization", "")
            if not token or not secrets.compare_digest(header.encode(), f"Bearer {token}".encode()):
                await JSONResponse({"detail": "unauthorized"}, status_code=401)(
                    scope, receive, send
                )
                return
        await self.app(scope, receive, send)


@dataclass(frozen=True)
class WriteServices:
    fulfillment: Fulfillment


@asynccontextmanager
async def services(_: FastMCP) -> AsyncIterator[WriteServices]:
    async with AsyncConnectionPool[AsyncConnection[DictRow]](
        database_url(), kwargs={"row_factory": dict_row}, open=False, max_size=4, min_size=1
    ) as pool:
        await pool.wait(timeout=15)
        yield WriteServices(
            Fulfillment(
                pool,
                delay_coupon_once=os.getenv("SIMULATE_COUPON_TIMEOUT") == "1",
                lose_refund_receipt_once=os.getenv("SIMULATE_REFUND_REPLY_LOSS") == "1",
            )
        )


server = FastMCP(
    "ClaimLedger execution",
    stateless_http=True,
    json_response=True,
    lifespan=services,
    transport_security=TransportSecuritySettings(
        allowed_hosts=["mcp-write:*", "127.0.0.1:*", "localhost:*"],
        allowed_origins=[],
        enable_dns_rebinding_protection=True,
    ),
)


async def invoke(name: ActionName, action_key: str, payload_hash: str, ctx: Context) -> Wire:
    service: WriteServices = ctx.request_context.lifespan_context
    return await service.fulfillment.execute(name, action_key, payload_hash)


@server.tool()
async def refund(action_key: str, payload_hash: str, ctx: Context) -> Wire:
    """Post an approved refund and return its durable ledger receipt."""
    return await invoke("refund", action_key, payload_hash, ctx)


@server.tool()
async def issue_compensation(action_key: str, payload_hash: str, ctx: Context) -> Wire:
    """Issue the approved voucher or account credit and return its durable receipt."""
    return await invoke("issue_compensation", action_key, payload_hash, ctx)


@server.tool()
async def send_ruling(action_key: str, payload_hash: str, ctx: Context) -> Wire:
    """Record dispatch of the approved decision to the notice ledger."""
    return await invoke("send_ruling", action_key, payload_hash, ctx)


app = ExecutionAuth(server.streamable_http_app())
