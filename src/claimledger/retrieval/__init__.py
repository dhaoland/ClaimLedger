from collections.abc import Sequence
from typing import Protocol

from pydantic import BaseModel, Field

EMBEDDING_MODEL = "BAAI/bge-m3"
RERANK_MODEL = "BAAI/bge-reranker-v2-m3"


class Embedder(Protocol):
    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class RankedDocument(BaseModel):
    index: int = Field(strict=True, ge=0)
    score: float = Field(allow_inf_nan=False)


class Reranker(Protocol):
    async def rerank(self, query: str, documents: Sequence[str]) -> list[RankedDocument]: ...
