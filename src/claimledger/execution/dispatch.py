import asyncio
import logging
import os

from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row

from claimledger.mcp.client import McpClient, ToolError
from claimledger.settings import database_url

logger = logging.getLogger(__name__)


async def pending() -> list[DictRow]:
    async with await AsyncConnection[DictRow].connect(database_url(), row_factory=dict_row) as conn:
        return await (
            await conn.execute(
                """
                SELECT DISTINCT ON (case_id) case_id, action_key, payload_hash, tool_name
                FROM action_executions
                WHERE status IN ('queued', 'retry')
                ORDER BY case_id, CASE tool_name
                    WHEN 'refund' THEN 1 WHEN 'issue_compensation' THEN 2 ELSE 3 END
                LIMIT 32
                """
            )
        ).fetchall()


async def dispatch() -> None:
    logging.basicConfig(level=logging.INFO)
    client = McpClient(os.environ["FULFILLMENT_MCP_URL"], os.environ["FULFILLMENT_MCP_TOKEN"])
    while True:
        for action in await pending():
            try:
                await client.call(
                    action["tool_name"],
                    {
                        "action_key": action["action_key"],
                        "payload_hash": action["payload_hash"],
                    },
                )
            except ToolError:
                logger.warning("Fulfillment will recheck action %s", action["action_key"][:12])
        await asyncio.sleep(0.5)


if __name__ == "__main__":
    asyncio.run(dispatch())
