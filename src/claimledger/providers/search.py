import math
import os

import httpx
from pydantic import BaseModel, Field, ValidationError

from claimledger.providers.replay import Operation, ProviderError, Transport, Wire
from claimledger.settings import EMBEDDING_MODEL, RERANK_MODEL

DIMENSIONS = 1024


class RoutedTransport:
    def __init__(
        self,
        chat: Transport,
        embedding: httpx.AsyncClient,
        rerank: httpx.AsyncClient,
        request_limit: int | None = None,
    ) -> None:
        self.chat = chat
        self.embedding = embedding
        self.rerank = rerank
        self.remaining = request_limit

    async def exchange(self, operation: Operation, request: Wire) -> Wire:
        if self.remaining is not None:
            if self.remaining <= 0:
                raise ProviderError("live request limit reached")
            self.remaining -= 1
        if operation == "chat":
            return await self.chat.exchange(operation, request)
        try:
            client, route = (
                (self.embedding, "embeddings") if operation == "embed" else (self.rerank, "rerank")
            )
            response = await client.post(route, json=request)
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
        self.embedding_model = os.getenv("EMBEDDING_MODEL") or EMBEDDING_MODEL
        self.rerank_model = os.getenv("RERANK_MODEL") or RERANK_MODEL

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        body = await self.transport.exchange(
            "embed", {"model": self.embedding_model, "input": texts, "dimensions": DIMENSIONS}
        )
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
        if not texts:
            return []
        body = await self.transport.exchange(
            "rerank",
            {"model": self.rerank_model, "query": query, "documents": texts, "top_n": len(texts)},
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
