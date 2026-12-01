import asyncio
import base64
import json
import os
import struct
import zlib

import pytest
from openai import AsyncOpenAI

from claimledger.providers.deepseek import ChatResponse, DeepSeekTransport, Mode, chat_request
from claimledger.providers.runtime import provider
from claimledger.providers.search import DIMENSIONS, SearchProvider


def solid_blue_png() -> str:
    def chunk(name: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
        )

    size = 64
    header = struct.pack(">2I5B", size, size, 8, 2, 0, 0, 0)
    pixels = (b"\x00" + b"\x00\x00\xff" * size) * size
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(pixels))
        + chunk(b"IEND", b"")
    )
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


@pytest.mark.live_smoke
def test_deepseek_live_modes() -> None:
    key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not key:
        pytest.skip("Configure DEEPSEEK_API_KEY to validate the live interface.")

    async def smoke() -> None:
        probes: tuple[tuple[Mode, str, str], ...] = (
            ("fast", 'Return exactly {"value":"fast"}.', "fast"),
            (
                "vision",
                'Name the dominant color in English. Return JSON as {"value":"color"}.',
                "blue",
            ),
            (
                "reasoning",
                'Calculate 17 × 19 and return it as a string in {"value":"result"}.',
                "323",
            ),
        )
        async with AsyncOpenAI(
            api_key=key,
            base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
            timeout=60.0,
            max_retries=0,
        ) as client:
            live = DeepSeekTransport(client)
            for mode, prompt, expected in probes:
                request = chat_request(
                    "Respond with a single JSON object.",
                    prompt,
                    mode,
                    solid_blue_png() if mode == "vision" else None,
                )
                response = ChatResponse.model_validate(await live.exchange("chat", request))
                result = response.result()
                content = json.loads(result.content)
                assert isinstance(content, dict)
                assert set(content) == {"value"}
                assert str(content["value"]).lower() == expected
                assert result.reasoning_present == (mode == "reasoning")
                assert result.usage.prompt_tokens > 0
                assert result.usage.completion_tokens > 0
                assert result.usage.total_tokens >= result.usage.prompt_tokens

    asyncio.run(smoke())


@pytest.mark.live_smoke
def test_local_embedding_and_rerank_live() -> None:
    if not os.getenv("DEEPSEEK_API_KEY", "").strip():
        pytest.skip("Configure DEEPSEEK_API_KEY and both local model endpoints.")

    async def smoke() -> None:
        async with provider(setting="auto") as (mode, transport):
            assert mode == "live"
            search = SearchProvider(transport)
            texts = ["定期为室内植物浇水", "订单账单出现重复扣费"]
            vectors = await search.embed(texts)
            assert [len(vector) for vector in vectors] == [DIMENSIONS, DIMENSIONS]
            assert vectors[0] != vectors[1]
            assert await search.rerank("订单重复扣费", texts) == [1, 0]

    asyncio.run(smoke())
