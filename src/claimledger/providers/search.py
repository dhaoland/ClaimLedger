import math

import httpx
from pydantic import BaseModel, Field, ValidationError

from claimledger.providers.replay import Operation, ProviderError, Transport, Wire

EMBED_MODEL = "BAAI/bge-m3"
RERANK_MODEL = "BAAI/bge-reranker-v2-m3"
DIMENSIONS = 1024


class RoutedTransport:
    def __init__(
        self, chat: Transport, retrieval: httpx.AsyncClient, chat_limit: int | None = None
    ) -> None:
        self.chat = chat
        self.retrieval = retrieval
        self.remaining = chat_limit

    async def exchange(self, operation: Operation, request: Wire) -> Wire:
        if self.remaining is not None:
            if self.remaining <= 0:
                raise ProviderError("live request limit reached")
            self.remaining -= 1
        if operation == "chat":
            return await self.chat.exchange(operation, request)
        try:
            response = await self.retrieval.post(
                "embeddings" if operation == "embed" else "rerank", json=request
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise ProviderError(
                f"retrieval provider request failed ({type(error).__name__})"
            ) from None
        if not isinstance(body, dict):
            raise ProviderError("invalid retrieval provider response")
        return body


class Embedding(BaseModel):
    index: int = Field(strict=True, ge=0)
    embedding: list[float] = Field(min_length=DIMENSIONS, max_length=DIMENSIONS)


class Embeddings(BaseModel):
    data: list[Embedding]


class Score(BaseModel):
    index: int = Field(strict=True, ge=0)
    relevance_score: float = Field(allow_inf_nan=False)


class Scores(BaseModel):
    results: list[Score]


class SearchProvider:
    def __init__(self, transport: Transport) -> None:
        self.transport = transport

    async def embed(self, texts: list[str]) -> list[list[float]]:
        body = await self.transport.exchange("embed", {"model": EMBED_MODEL, "input": texts})
        try:
            items = sorted(Embeddings.model_validate(body).data, key=lambda item: item.index)
        except ValidationError:
            raise ProviderError("invalid embedding response") from None
        if [item.index for item in items] != list(range(len(texts))) or any(
            not all(math.isfinite(value) for value in item.embedding) or not any(item.embedding)
            for item in items
        ):
            raise ProviderError("embedding indices or vectors are invalid")
        return [item.embedding for item in items]

    async def rerank(self, query: str, texts: list[str]) -> list[int]:
        body = await self.transport.exchange(
            "rerank",
            {"model": RERANK_MODEL, "query": query, "documents": texts, "top_n": len(texts)},
        )
        try:
            scores = Scores.model_validate(body).results
        except ValidationError:
            raise ProviderError("invalid rerank response") from None
        if sorted(score.index for score in scores) != list(range(len(texts))):
            raise ProviderError("rerank indices are missing or duplicated")
        return [
            score.index for score in sorted(scores, key=lambda s: (-s.relevance_score, s.index))
        ]
