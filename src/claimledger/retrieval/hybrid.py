from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg_pool import AsyncConnectionPool
from rank_bm25 import BM25Okapi

from claimledger.contracts import Contract, RejectedClause
from claimledger.providers.search import SearchProvider
from claimledger.retrieval.policies import PolicyScope, PolicyTokenizer

ACTIVE = """
status = 'active' AND policy_epoch <= %s AND effective_from <= %s
AND (effective_to IS NULL OR effective_to > %s)
AND (scope_json->>'domain') IN (%s, 'all')
"""
COLUMNS = """
    clause_id, doc_id, norm_content, parent_context,
    specificity_tier, refund_cap_cents, scope_json, tokens_json
"""
type SearchMode = Literal["hybrid", "sparse", "dense"]


class Candidate(Contract):
    clause_id: str
    doc_id: str
    norm_content: str
    parent_context: str
    specificity_tier: int
    refund_cap_cents: int
    scope_json: dict[str, object]
    tokens_json: list[str]

    @property
    def search_text(self) -> str:
        return f"{self.clause_id}\n{self.parent_context}\n{self.norm_content}"

    def matches(self, domain: str, facts: dict[str, object]) -> bool:
        return PolicyScope.model_validate(
            {
                key: value
                for key, value in self.scope_json.items()
                if key in PolicyScope.model_fields
            }
        ).matches(domain, facts)


@dataclass(frozen=True)
class SearchResult:
    ranked: list[Candidate]
    rejected: list[RejectedClause]


def reciprocal_rank(*rankings: list[str], constant: int = 60) -> list[str]:
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, clause_id in enumerate(ranking, start=1):
            scores[clause_id] = scores.get(clause_id, 0.0) + 1 / (constant + rank)
    return sorted(scores, key=lambda item: (-scores[item], item))


def vector_text(vector: list[float]) -> str:
    return "[" + ",".join(str(value) for value in vector) + "]"


class HybridSearch:
    def __init__(
        self,
        pool: AsyncConnectionPool[AsyncConnection[DictRow]],
        provider: SearchProvider,
        tokenizer: PolicyTokenizer,
    ) -> None:
        self.pool = pool
        self.provider = provider
        self.tokenizer = tokenizer

    async def plain(self, query: str, domain: str, epoch: int) -> SearchResult:
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    f"""
                    SELECT {COLUMNS} FROM policy_clauses
                    WHERE policy_epoch <= %s AND scope_json->>'domain' = %s ORDER BY clause_id
                    """,
                    (epoch, domain),
                )
            ).fetchall()
        words = set(self.tokenizer.tokens(query))
        items = [Candidate.model_validate(row) for row in rows]
        ranked = sorted(
            items,
            key=lambda item: (
                -sum(word in item.norm_content.lower() for word in words),
                item.clause_id,
            ),
        )
        return SearchResult(ranked, [])

    async def search(
        self,
        query: str,
        domain: str,
        epoch: int,
        at: datetime,
        facts: dict[str, object],
        mode: SearchMode = "hybrid",
    ) -> SearchResult:
        vector = None
        if mode != "sparse":
            vector = (await self.provider.embed([query]))[0]
        scoped = (
            ACTIVE
            + """
            AND (scope_json->>'channel' IS NULL OR scope_json->>'channel' = %s)
            AND (scope_json->>'scenario' IS NULL OR scope_json->>'scenario' = %s)
        """
        )
        args = (epoch, at, at, domain, facts.get("channel"), facts.get("scenario"))
        async with self.pool.connection() as conn:
            await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            rows = await (
                await conn.execute(
                    f"SELECT {COLUMNS} FROM policy_clauses WHERE {scoped} ORDER BY clause_id", args
                )
            ).fetchall()
            retired = await (
                await conn.execute(
                    """
                    SELECT clause_id, scope_json,
                        CASE WHEN status = 'superseded' THEN 'superseded'
                            WHEN effective_from > %s THEN 'not_yet_effective' ELSE 'expired'
                        END AS reason
                    FROM policy_clauses
                    WHERE policy_epoch <= %s AND scope_json->>'domain' = %s
                        AND (status <> 'active' OR effective_from > %s OR effective_to <= %s)
                    ORDER BY clause_id
                    """,
                    (at, epoch, domain, at, at),
                )
            ).fetchall()
            dense: list[str] = []
            if vector is not None:
                neighbors = await (
                    await conn.execute(
                        f"""
                        SELECT clause_id FROM policy_clauses
                        WHERE {scoped} AND embedding IS NOT NULL
                        ORDER BY embedding <=> %s::vector, clause_id LIMIT 12
                        """,
                        (*args, vector_text(vector)),
                    )
                ).fetchall()
                dense = [row["clause_id"] for row in neighbors]
        candidates = {row["clause_id"]: Candidate.model_validate(row) for row in rows}
        sparse: list[str] = []
        if candidates and mode != "dense":
            corpus = [
                item.tokens_json or self.tokenizer.tokens(item.search_text)
                for item in candidates.values()
            ]
            scores = BM25Okapi(corpus).get_scores(self.tokenizer.tokens(query))
            sparse = [
                key
                for key, _ in sorted(
                    zip(candidates, scores, strict=True), key=lambda item: (-item[1], item[0])
                )
            ][:12]
        fused = reciprocal_rank(sparse, dense)[:12]
        items = [candidates[key] for key in fused]
        if mode == "hybrid" and items:
            indices = await self.provider.rerank(query, [item.search_text for item in items])
            items = [items[index] for index in indices]
        rejected = [
            RejectedClause(clause_id=row["clause_id"], reason=row["reason"])
            for row in retired
            if PolicyScope.model_validate(
                {
                    key: value
                    for key, value in row["scope_json"].items()
                    if key in PolicyScope.model_fields
                }
            ).matches(domain, facts)
        ]
        return SearchResult(items, rejected)
