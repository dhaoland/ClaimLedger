import asyncio
import os

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection, sql

from claimledger.providers.runtime import provider
from claimledger.providers.search import SearchProvider
from claimledger.settings import database_url
from claimledger.storage.seed import seed_database

ROLES = {
    "claimledger_app": "APP_DATABASE_PASSWORD",
    "claimledger_dispatch": "DISPATCH_DATABASE_PASSWORD",
    "claimledger_fulfill": "FULFILL_DATABASE_PASSWORD",
}


async def bootstrap() -> None:
    async with provider() as (mode, transport):
        await seed_database(SearchProvider(transport), mode)
    async with AsyncPostgresSaver.from_conn_string(database_url()) as saver:
        await saver.setup()
    async with await AsyncConnection.connect(database_url()) as conn:
        for role, setting in ROLES.items():
            await conn.execute(
                sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(os.environ[setting])
                )
            )
        await conn.execute("""
            GRANT SELECT, INSERT, UPDATE, DELETE ON checkpoints, checkpoint_blobs,
                checkpoint_writes TO claimledger_app;
        """)


if __name__ == "__main__":
    asyncio.run(bootstrap())
