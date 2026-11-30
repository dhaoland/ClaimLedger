import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, cast
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from openai import AsyncOpenAI
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

from claimledger.contracts import CaseDossier, CaseSummary, Revision, RunRejected, TraceDetail
from claimledger.graphs.demo import DemoGraph
from claimledger.providers.deepseek import ChatProvider, DeepSeekTransport
from claimledger.providers.replay import ProviderError, ReplayTransport, Transport
from claimledger.settings import FIXTURES, ROOT, database_url
from claimledger.storage.repository import CaseMissing, Repository

logger = logging.getLogger(__name__)
BASELINE = FIXTURES / "replay" / "m1-v1.json"
type ProviderMode = Literal["replay", "live"]


@dataclass(frozen=True)
class Services:
    repository: Repository
    graph: DemoGraph
    mode: ProviderMode


def provider_mode(key: str) -> ProviderMode:
    setting = os.getenv("CLAIMLEDGER_PROVIDER", "auto")
    if setting == "auto":
        return "live" if key else "replay"
    if setting == "replay":
        return "replay"
    if setting == "live" and key:
        return "live"
    raise RuntimeError("provider must be auto, replay, or live with a configured key")


def state(request: Request) -> Services:
    return cast(Services, request.app.state.services)


def create_app(recording: Path = BASELINE) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        key = os.getenv("DEEPSEEK_API_KEY", "").strip()
        mode = provider_mode(key)
        async with AsyncExitStack() as resources:
            transport: Transport
            if mode == "live":
                client = await resources.enter_async_context(
                    AsyncOpenAI(
                        api_key=key,
                        base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
                        timeout=45.0,
                        max_retries=0,
                    )
                )
                transport = DeepSeekTransport(client)
            else:
                transport = ReplayTransport(recording)
            pool = AsyncConnectionPool[AsyncConnection[DictRow]](
                database_url(), kwargs={"row_factory": dict_row}, min_size=1, max_size=6, open=False
            )
            await resources.enter_async_context(pool)
            await pool.wait(timeout=15)
            checkpointer = await resources.enter_async_context(
                AsyncPostgresSaver.from_conn_string(database_url())
            )
            await checkpointer.setup()
            repository = Repository(pool)
            app.state.services = Services(
                repository, DemoGraph(repository, ChatProvider(transport), checkpointer), mode
            )
            yield

    api = FastAPI(title="ClaimLedger", lifespan=lifespan)

    @api.get("/api/health")
    async def health(request: Request) -> dict[str, str]:
        service = state(request)
        async with service.repository.pool.connection() as conn:
            await conn.execute("SELECT 1")
        return {"status": "ok", "provider": service.mode}

    @api.get("/api/cases")
    async def cases(request: Request) -> list[CaseSummary]:
        return await state(request).repository.list_cases()

    @api.get("/api/cases/{case_id}")
    async def dossier(request: Request, case_id: str) -> CaseDossier:
        try:
            return await state(request).repository.dossier(case_id)
        except CaseMissing:
            raise HTTPException(404, "case_not_found") from None

    @api.post("/api/cases/{case_id}/runs")
    async def start_run(request: Request, case_id: str) -> Revision:
        service = state(request)
        run_id = uuid4()
        try:
            await service.repository.append(
                case_id, run_id, "run.started", TraceDetail(mode=service.mode)
            )
        except CaseMissing:
            raise HTTPException(404, "case_not_found") from None
        try:
            return await service.graph.run(case_id, run_id)
        except RunRejected as error:
            code = str(error)
            await service.repository.append(case_id, run_id, "run.rejected", TraceDetail(code=code))
            raise HTTPException(422, code) from None
        except ProviderError as error:
            logger.warning("Provider request failed: %s", error)
            await service.repository.append(
                case_id, run_id, "run.failed", TraceDetail(code="provider_error")
            )
            raise HTTPException(502, "provider_error") from None
        except Exception as error:
            logger.error("Run %s failed: %s", run_id, type(error).__name__)
            await service.repository.append(
                case_id, run_id, "run.failed", TraceDetail(code="internal_error")
            )
            raise HTTPException(500, "internal_error") from None

    @api.get("/api/cases/{case_id}/events")
    async def stream_events(
        request: Request,
        case_id: str,
        after: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0,
        last_event_id: Annotated[str | None, Header()] = None,
    ) -> StreamingResponse:
        repository = state(request).repository
        cursor = sse_cursor(after, last_event_id)
        if not await repository.case_exists(case_id):
            raise HTTPException(404, "case_not_found")
        return StreamingResponse(
            event_stream(repository, case_id, cursor),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    static = ROOT / "web" / "dist"
    if (static / "index.html").is_file():
        api.mount("/", StaticFiles(directory=static, html=True), name="web")
    return api


def sse_cursor(after: int, last_event_id: str | None) -> int:
    if last_event_id is None:
        return after
    if (
        not last_event_id.isascii()
        or not last_event_id.isdecimal()
        or len(last_event_id) > 10
        or int(last_event_id) > 2_147_483_647
    ):
        raise HTTPException(422, "invalid_event_cursor")
    return int(last_event_id)


async def event_stream(repository: Repository, case_id: str, cursor: int) -> AsyncIterator[str]:
    yield ": connected\n\n"
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 10
    while True:
        events = await repository.events_after(case_id, cursor)
        for event in events:
            cursor = event.seq
            yield f"id: {cursor}\nevent: trace\ndata: {event.model_dump_json()}\n\n"
        if len(events) == 100:
            continue
        if loop.time() >= deadline:
            deadline = loop.time() + 10
            yield ": keepalive\n\n"
        await asyncio.sleep(0.3)


app = create_app()
