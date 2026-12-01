import asyncio
import base64
import json
import logging
import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, cast
from uuid import UUID, uuid4

from fastapi import FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool
from pydantic import ValidationError

from claimledger.api.workflow import process_work
from claimledger.contracts import CaseDossier, HeldRun, QueueCase, Revision, RunRejected
from claimledger.evidence.media import render_media
from claimledger.graphs.investigation import InvestigationGraph
from claimledger.mcp.client import McpClient
from claimledger.providers.deepseek import ChatProvider
from claimledger.providers.replay import ProviderError
from claimledger.providers.runtime import RECORDING, ProviderMode, provider
from claimledger.providers.search import SearchProvider
from claimledger.retrieval.hybrid import HybridSearch
from claimledger.retrieval.policies import PolicyTokenizer, load_policies
from claimledger.settings import ROOT, database_url
from claimledger.storage.approval import (
    ApprovalConflict,
    ApprovalRequest,
    ApprovalService,
    ExternalEvent,
)
from claimledger.storage.intake import (
    ImportOrder,
    Photo,
    Verification,
    append_evidence,
    import_case,
)
from claimledger.storage.investigation import InvestigationRepository
from claimledger.storage.policy_impact import PolicyImpactService, Publication, PublishPolicy
from claimledger.storage.precedents import Precedent
from claimledger.storage.repository import CaseMissing, Repository

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Services:
    repository: InvestigationRepository
    graph: InvestigationGraph
    mode: ProviderMode
    approval: ApprovalService
    policies: PolicyImpactService


def state(request: Request) -> Services:
    return cast(Services, request.app.state.services)


def create_app(recording: Path = RECORDING) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as resources:
            mode, transport = await resources.enter_async_context(provider(recording))
            embedding = SearchProvider(transport)
            pool = AsyncConnectionPool[AsyncConnection[DictRow]](
                database_url(), kwargs={"row_factory": dict_row}, min_size=1, max_size=6, open=False
            )
            await resources.enter_async_context(pool)
            await pool.wait(timeout=15)
            checkpointer = await resources.enter_async_context(
                AsyncPostgresSaver.from_conn_string(database_url())
            )
            repository = InvestigationRepository(pool)
            tokenizer = PolicyTokenizer(item.clause_id for item in load_policies())
            chat = ChatProvider(transport)
            graph = InvestigationGraph(
                repository,
                chat,
                HybridSearch(pool, embedding, tokenizer),
                McpClient(os.getenv("EVIDENCE_MCP_URL", "http://127.0.0.1:8461/mcp")),
                checkpointer,
            )
            policies = PolicyImpactService(repository, embedding, chat, mode)
            app.state.services = Services(
                repository,
                graph,
                mode,
                ApprovalService(repository),
                policies,
            )
            work = asyncio.create_task(process_work(graph, policies))
            try:
                yield
            finally:
                work.cancel()
                with suppress(asyncio.CancelledError):
                    await work

    api = FastAPI(title="ClaimLedger", lifespan=lifespan)

    @api.get("/api/health")
    async def health(request: Request) -> dict[str, str]:
        service = state(request)
        async with service.repository.pool.connection() as conn:
            await conn.execute("SELECT 1")
        return {"status": "ok", "provider": service.mode}

    @api.get("/api/cases")
    async def cases(request: Request) -> list[QueueCase]:
        return await state(request).repository.list_cases()

    @api.get("/api/examples/clear-label.png")
    async def example_label() -> Response:
        encoded = (ROOT / "fixtures/media/clear-label.base64").read_bytes()
        return Response(base64.b64decode(encoded), media_type="image/png")

    @api.get("/api/cases/examples/orders")
    async def order_examples() -> dict:
        return json.loads((ROOT / "fixtures/intake.json").read_text(encoding="utf-8"))

    @api.post("/api/cases", status_code=201)
    async def intake(request: Request, data: ImportOrder) -> dict[str, str]:
        try:
            return {"case_id": await import_case(state(request).repository, data)}
        except RunRejected as error:
            raise HTTPException(409, str(error)) from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @api.post("/api/cases/{case_id}/evidence", status_code=201)
    async def supplement(
        request: Request, case_id: str, data: Photo | Verification
    ) -> dict[str, str]:
        try:
            return {"evidence_id": await append_evidence(state(request).repository, case_id, data)}
        except CaseMissing:
            raise HTTPException(404, "case_not_found") from None
        except RunRejected as error:
            raise HTTPException(409, str(error)) from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @api.get("/api/cases/{case_id}")
    async def dossier(request: Request, case_id: str) -> CaseDossier:
        try:
            return await state(request).repository.dossier(case_id)
        except CaseMissing:
            raise HTTPException(404, "case_not_found") from None

    @api.get("/api/cases/{case_id}/media/{media_id}")
    async def media(request: Request, case_id: str, media_id: str) -> Response:
        case = await dossier(request, case_id)
        image = state(request).graph.media.get(media_id)
        if image is None:
            stored = await state(request).repository.attachment(case_id, media_id)
            if stored:
                return Response(base64.b64decode(stored["image_base64"]), media_type=stored["mime"])
        if image is None or media_id not in case.media_ids:
            raise HTTPException(404, "media_not_found")
        return Response(render_media(image), media_type="image/png")

    @api.post("/api/cases/{case_id}/runs")
    async def start_run(
        request: Request, case_id: str, resume: UUID | None = None
    ) -> Revision | HeldRun:
        service = state(request)
        run_id = uuid4()
        try:
            inputs = await service.repository.begin(
                case_id, run_id, mode=service.mode, resume=resume
            )
        except CaseMissing:
            raise HTTPException(404, "case_not_found") from None
        except RunRejected as error:
            raise HTTPException(409, str(error)) from None
        try:
            return await service.graph.run(inputs, run_id)
        except Exception as error:
            logger.exception("Run %s failed (%s)", run_id, type(error).__name__)
            await service.repository.hold(case_id, HeldRun(run_id=run_id, reason="internal_error"))
            raise HTTPException(500, "internal_error") from None

    @api.post("/api/cases/{case_id}/approval")
    async def approve(request: Request, case_id: str, command: ApprovalRequest) -> CaseDossier:
        service = state(request)
        try:
            await service.approval.review(case_id, command)
        except CaseMissing:
            raise HTTPException(404, "case_not_found") from None
        except ApprovalConflict as error:
            latest = await dossier(request, case_id)
            raise HTTPException(
                409, {"code": str(error), "latest": latest.model_dump(mode="json")}
            ) from None
        except RunRejected as error:
            raise HTTPException(422, str(error)) from None
        return await dossier(request, case_id)

    @api.post("/api/cases/{case_id}/external-events")
    async def external_event(request: Request, case_id: str, event: ExternalEvent) -> CaseDossier:
        try:
            await state(request).approval.external_event(case_id, event)
        except CaseMissing:
            raise HTTPException(404, "case_not_found") from None
        return await dossier(request, case_id)

    @api.get("/api/policies/templates")
    async def templates() -> dict[str, str]:
        return {
            path.stem: path.read_text(encoding="utf-8")
            for path in sorted((ROOT / "fixtures/changes").glob("*.md"))
        }

    @api.post("/api/policies/preview")
    @api.post("/api/policies/publish")
    async def publish(request: Request, command: PublishPolicy) -> Publication:
        try:
            return await state(request).policies.publish(
                command, preview=request.url.path.endswith("/preview")
            )
        except RunRejected as error:
            raise HTTPException(
                409 if str(error) == "preview_changed" else 422, str(error)
            ) from None
        except (ValidationError, ValueError):
            raise HTTPException(422, "policy_publication_rejected") from None
        except ProviderError:
            raise HTTPException(502, "policy_provider_error") from None

    @api.get("/api/precedents")
    async def precedents(request: Request) -> list[Precedent]:
        return await state(request).graph.precedents.list()

    @api.post("/api/precedents/{precedent_id}/revoke")
    async def revoke(request: Request, precedent_id: UUID) -> dict[str, bool]:
        if not await state(request).graph.precedents.revoke(precedent_id):
            raise HTTPException(404, "precedent_not_found")
        return {"revoked": True}

    @api.get("/api/precedents/export")
    async def export(request: Request) -> Response:
        body = "".join(
            item.model_dump_json() + "\n"
            for item in await state(request).graph.precedents.list()
            if not item.revoked
        )
        return Response(
            body,
            media_type="application/x-ndjson",
            headers={"Content-Disposition": 'attachment; filename="reviewed-candidates.jsonl"'},
        )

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
