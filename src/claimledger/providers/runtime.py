import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
from openai import AsyncOpenAI

from claimledger.providers.deepseek import DeepSeekTransport
from claimledger.providers.replay import ReplayTransport, Transport
from claimledger.providers.search import RoutedTransport
from claimledger.settings import FIXTURES

RECORDING = FIXTURES / "replay" / "m4-v1.json"
type ProviderMode = Literal["replay", "live"]


@asynccontextmanager
async def provider(recording: Path = RECORDING) -> AsyncIterator[tuple[ProviderMode, Transport]]:
    chat_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    search_key = os.getenv("EMBEDDING_API_KEY", "").strip()
    setting = os.getenv("CLAIMLEDGER_PROVIDER", "auto")
    if setting == "replay" or (setting == "auto" and not (chat_key and search_key)):
        yield "replay", ReplayTransport(recording)
        return
    if setting not in {"auto", "live"} or not (chat_key and search_key):
        raise RuntimeError("live mode requires both chat and retrieval keys")
    request_limit = os.getenv("CLAIMLEDGER_LIVE_REQUEST_LIMIT")
    async with (
        AsyncOpenAI(
            api_key=chat_key,
            base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
            timeout=45.0,
            max_retries=0,
        ) as chat,
        httpx.AsyncClient(
            base_url=os.getenv("EMBEDDING_BASE_URL", "https://api.siliconflow.cn/v1/").rstrip("/")
            + "/",
            headers={"Authorization": f"Bearer {search_key}"},
            timeout=30.0,
        ) as retrieval,
    ):
        yield (
            "live",
            RoutedTransport(
                DeepSeekTransport(chat), retrieval, int(request_limit) if request_limit else None
            ),
        )
