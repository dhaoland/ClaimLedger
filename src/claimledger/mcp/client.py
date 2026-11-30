from contextlib import AsyncExitStack
from typing import Literal

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from claimledger.providers.replay import Wire

type ReadTool = Literal["order_breakdown", "shipment_identity", "objective_timeline", "buyer_risk"]
READ_TOOLS = ("order_breakdown", "shipment_identity", "objective_timeline", "buyer_risk")


class ToolError(RuntimeError):
    pass


class McpClient:
    def __init__(self, url: str, token: str = "") -> None:
        self.url = url
        self.token = token

    async def call(self, name: str, arguments: Wire) -> Wire:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else None
        try:
            async with AsyncExitStack() as stack:
                incoming, outgoing, _ = await stack.enter_async_context(
                    streamablehttp_client(self.url, headers=headers, timeout=15)
                )
                session = await stack.enter_async_context(ClientSession(incoming, outgoing))
                await session.initialize()
                result = await session.call_tool(name, arguments)
                if result.isError or not isinstance(result.structuredContent, dict):
                    raise ToolError(f"MCP rejected {name}")
                payload = result.structuredContent
                if set(payload) == {"result"} and isinstance(payload["result"], dict):
                    payload = payload["result"]
        except (ExceptionGroup, httpx.HTTPError) as error:
            raise ToolError(f"MCP transport failed for {name}") from error
        return payload
