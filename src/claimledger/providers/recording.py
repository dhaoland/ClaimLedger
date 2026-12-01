"""Record provider responses for the bundled synthetic cases and assessment inputs."""

import asyncio
import os
import re
from copy import deepcopy
from pathlib import Path

from claimledger.providers.replay import (
    Entry,
    Operation,
    ProviderError,
    ReplayTransport,
    Transport,
    Wire,
    fingerprint,
    request_key,
    save_entries,
)

PRIVATE_TEXT = re.compile(
    r"(?i)(?:[A-Z]:[\\/]{1,2}|\\{2,4}[A-Z0-9_.-]+[\\/]|"
    r"/(?:home|users|mnt|app|workspace|workspaces|var|tmp|root|opt|etc)/)[^\s\"<>，。]*"
    r"|\b(?:sk-[A-Za-z0-9_-]{12,}|Bearer [A-Za-z0-9_.-]{12,})\b"
    r"|\b(?:host\.docker\.internal|localhost|127\.0\.0\.1)(?::\d+)?\b"
)


class LiveRecorder:
    def __init__(
        self, live: Transport, *, concurrency: int = 2, previous: Path | None = None
    ) -> None:
        self.live = live
        self.entries: dict[str, Entry] = {}
        if previous is not None and previous.exists():
            replay = ReplayTransport(previous)
            if replay.origin != "sanitized_live":
                raise ValueError("capture can extend only a sanitized Live recording")
            self.entries.update(replay.entries)
        self.pending: dict[str, asyncio.Task[Wire]] = {}
        self.limit = asyncio.Semaphore(concurrency)
        self.embedding_lock = asyncio.Lock()
        self.vectors: dict[tuple[str, int, str], list[float]] = {}
        self.secrets = tuple(
            value.strip()
            for key, value in os.environ.items()
            if key.endswith(("_API_KEY", "_PASSWORD", "_MCP_TOKEN")) and value.strip()
        )
        self.live_calls: dict[Operation, int] = {"chat": 0, "embed": 0, "rerank": 0}

    async def call(self, operation: Operation, request: Wire) -> Wire:
        async with self.limit:
            self.live_calls[operation] += 1
            return await self.live.exchange(operation, request)

    async def embed(self, request: Wire) -> Wire:
        keys = [(request["model"], request["dimensions"], text) for text in request["input"]]
        async with self.embedding_lock:
            missing = list(dict.fromkeys(key for key in keys if key not in self.vectors))
            if missing:
                raw = await self.call("embed", {**request, "input": [key[2] for key in missing]})
                by_index = {entry["index"]: entry["embedding"] for entry in raw.get("data", [])}
                if len(raw.get("data", [])) != len(missing) or set(by_index) != set(
                    range(len(missing))
                ):
                    raise ProviderError("invalid live embedding indices")
                self.vectors.update((key, by_index[index]) for index, key in enumerate(missing))
            return {
                "data": [{"index": i, "embedding": self.vectors[k]} for i, k in enumerate(keys)]
            }

    def redact(self, value: str) -> str:
        for secret in self.secrets:
            value = value.replace(secret, "[redacted]")
        return PRIVATE_TEXT.sub("[redacted]", value)

    def chat_response(self, raw: Wire, model: str) -> Wire:
        return {
            "object": raw.get("object"),
            "model": model,
            "choices": [
                {
                    "finish_reason": item.get("finish_reason"),
                    "message": {
                        "role": item.get("message", {}).get("role"),
                        "content": self.redact(content) if isinstance(content, str) else None,
                        "reasoning_content": "[redacted]"
                        if item.get("message", {}).get("reasoning_content")
                        else None,
                    },
                }
                for item in raw.get("choices", [])
                for content in [item.get("message", {}).get("content")]
            ],
            "usage": {
                key: value
                for key, value in (raw.get("usage") or {}).items()
                if key
                in {
                    "prompt_tokens",
                    "completion_tokens",
                    "total_tokens",
                    "prompt_cache_hit_tokens",
                    "prompt_cache_miss_tokens",
                }
            },
        }

    async def record(self, key: str, operation: Operation, request: Wire) -> Wire:
        try:
            if operation == "embed":
                response = await self.embed(request)
            else:
                raw = await self.call(operation, request)
                response = (
                    self.chat_response(raw, request["model"])
                    if operation == "chat"
                    else {
                        "results": [
                            {"index": item["index"], "relevance_score": item["relevance_score"]}
                            for item in raw["results"]
                        ]
                    }
                )
        except ProviderError as error:
            response = {"error": "provider_error", "category": self.redact(str(error))}
        self.entries[key] = Entry(
            operation=operation,
            request_sha256=key,
            response_sha256=fingerprint(response),
            response=response,
        )
        return response

    async def exchange(self, operation: Operation, request: Wire) -> Wire:
        key = request_key(operation, request)
        if key not in self.entries:
            task = self.pending.get(key)
            if task is None:
                task = self.pending[key] = asyncio.create_task(self.record(key, operation, request))
            try:
                await asyncio.shield(task)
            finally:
                if task.done():
                    self.pending.pop(key, None)
        response = self.entries[key].response
        if response.get("error") == "provider_error":
            raise ProviderError(response["category"])
        return deepcopy(response)

    def save(self, path: Path) -> None:
        save_entries(path, "sanitized_live", self.entries.values(), compact=True)
