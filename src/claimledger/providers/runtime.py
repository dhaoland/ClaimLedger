import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
from openai import AsyncOpenAI

from claimledger.providers.deepseek import DeepSeekTransport
from claimledger.providers.recording import LiveRecorder
from claimledger.providers.replay import ReplayTransport, Transport
from claimledger.providers.search import RoutedTransport
from claimledger.settings import EMBEDDING_BASE_URL, FIXTURES, RERANK_BASE_URL

RECORDING = FIXTURES / "replay" / "m4-v1.json"
type ProviderMode = Literal["replay", "live"]


@asynccontextmanager
async def provider(
    recording: Path = RECORDING, *, setting: str | None = None
) -> AsyncIterator[tuple[ProviderMode, Transport]]:
    chat_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    setting = setting or os.getenv("CLAIMLEDGER_PROVIDER", "auto")
    if setting == "replay" or (setting == "auto" and not chat_key):
        path = (
            Path(os.environ["CLAIMLEDGER_RECORDING"])
            if "CLAIMLEDGER_RECORDING" in os.environ
            else recording
        )
        yield "replay", ReplayTransport(path)
        return
    if setting not in {"auto", "live"} or not chat_key:
        raise RuntimeError("live mode requires DEEPSEEK_API_KEY")
    request_limit = os.getenv("CLAIMLEDGER_LIVE_REQUEST_LIMIT")
    async with (
        AsyncOpenAI(
            api_key=chat_key,
            base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
            timeout=45.0,
            max_retries=0,
        ) as chat,
        search_client("EMBEDDING", EMBEDDING_BASE_URL) as embedding,
        search_client("RERANK", RERANK_BASE_URL) as rerank,
    ):
        live = RoutedTransport(
            DeepSeekTransport(chat),
            embedding,
            rerank,
            int(request_limit) if request_limit else None,
        )
        capture_path = os.getenv("CLAIMLEDGER_CAPTURE_PATH")
        if not capture_path:
            yield "live", live
            return
        path = Path(capture_path)
        recorder = LiveRecorder(live, previous=path)
        try:
            yield "live", recorder
        finally:
            if recorder.entries:
                recorder.save(path)


def search_client(prefix: str, default_url: str) -> httpx.AsyncClient:
    key = os.getenv(f"{prefix}_API_KEY", "").strip()
    url = os.getenv(f"{prefix}_BASE_URL") or default_url
    return httpx.AsyncClient(
        base_url=url.rstrip("/") + "/",
        headers={"Authorization": f"Bearer {key}"} if key else None,
        timeout=60.0,
        trust_env=False,
    )
