import asyncio
import os
from pathlib import Path
from typing import Literal

from psycopg import AsyncConnection, sql
from psycopg.types.json import Jsonb

from claimledger.contracts import CaseSummary, Contract, RunInput
from claimledger.evidence import EvidenceItem, content_hash, normalize_text
from claimledger.execution import Cents, RefundLimits
from claimledger.providers.runtime import ProviderMode, provider
from claimledger.providers.search import SearchProvider
from claimledger.retrieval.hybrid import vector_text
from claimledger.retrieval.policies import CORPUS, PolicyTokenizer, load_policies
from claimledger.settings import FIXTURES, database_url


class SeedCase(Contract):
    case_id: str
    order_id: str
    domain_type: Literal["goods", "billing"]
    title: str
    customer_claim: str
    requested_cents: Cents
    paid_cents: Cents
    refunded_cents: Cents
    item_name: str
    batch_code: str | None = None
    clause_id: str
    policy_cap_cents: Cents
    policy_content: str
    ledger_content: str
    baseline_quote: str
    baseline_rationale: str

    def evidence(self, source: Literal["POLICY", "TOOL"]) -> EvidenceItem:
        text = normalize_text(self.policy_content if source == "POLICY" else self.ledger_content)
        return EvidenceItem(
            evidence_id=f"{self.case_id}-{source.lower()}-v1",
            case_id=self.case_id,
            source_type=source,
            norm_text_utf8_lf=text,
            content_hash=content_hash(text),
        )

    def run_input(self) -> RunInput:
        case = CaseSummary(
            case_id=self.case_id,
            order_id=self.order_id,
            domain_type=self.domain_type,
            title=self.title,
            customer_claim=self.customer_claim,
            requested_cents=self.requested_cents,
            status="open",
        )
        limits = RefundLimits(
            paid_cents=self.paid_cents,
            refunded_cents=self.refunded_cents,
            policy_cap_cents=self.policy_cap_cents,
        )
        return RunInput(
            case=case,
            limits=limits,
            clause_id=self.clause_id,
            policy_epoch=1,
            policy_evidence=self.evidence("POLICY"),
        )


class Seed(Contract):
    version: Literal[1]
    cases: list[SeedCase]


def load_seed(path: Path = FIXTURES / "seed-v1.json") -> Seed:
    return Seed.model_validate_json(path.read_bytes())


class OrderSeed(Contract):
    case_id: str
    order_id: str
    domain_type: Literal["goods", "billing"]
    title: str
    customer_claim: str
    requested_cents: Cents
    paid_cents: Cents
    refunded_cents: Cents
    item_name: str


class InvestigationSeed(Contract):
    orders: dict[str, dict[str, object]]
    media: dict[str, list[str]]
    cases: list[OrderSeed]


async def seed_database(
    search: SearchProvider,
    mode: ProviderMode,
    *,
    refresh_policy_vectors: bool = False,
    corpus: Path = CORPUS,
    historical: bool = False,
) -> None:
    initial = load_seed() if historical else Seed(version=1, cases=[])
    expanded = InvestigationSeed.model_validate_json(
        (FIXTURES / ("investigation-v2.json" if historical else "workbench.json")).read_bytes()
    )
    policies = load_policies(corpus)
    tokenizer = PolicyTokenizer(
        [item.clause_id for item in policies]
        + [str(item["batch_code"]) for item in expanded.orders.values() if "batch_code" in item]
    )
    async with await AsyncConnection.connect(database_url()) as conn:
        evidence_password = os.getenv("EVIDENCE_DATABASE_PASSWORD")
        if evidence_password:
            await conn.execute(
                sql.SQL("ALTER ROLE claimledger_evidence LOGIN PASSWORD {}").format(
                    sql.Literal(evidence_password)
                )
            )
        existing = dict(
            await (
                await conn.execute(
                    "SELECT clause_id, embedding_origin FROM policy_clauses WHERE seed_version >= 3"
                )
            ).fetchall()
        )
        pending = [
            item
            for item in policies
            if refresh_policy_vectors or existing.get(item.clause_id) != mode
        ]
        if pending:
            vectors = await search.embed([item.search_text for item in pending])
            for item, vector in zip(pending, vectors, strict=True):
                await conn.execute(
                    """
                    INSERT INTO policy_clauses (
                        clause_id, doc_id, policy_epoch, status, specificity_tier, effective_from,
                        effective_to, parent_context, norm_content, refund_cap_cents, scope_json,
                        tokens_json, embedding, embedding_origin, seed_version
                    ) VALUES (%s, %s, 1, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector, %s, 3)
                    ON CONFLICT (clause_id) DO UPDATE SET
                        doc_id = EXCLUDED.doc_id, scope_json = EXCLUDED.scope_json,
                        tokens_json = EXCLUDED.tokens_json,
                        parent_context = EXCLUDED.parent_context,
                        norm_content = EXCLUDED.norm_content, embedding = EXCLUDED.embedding,
                        embedding_origin = EXCLUDED.embedding_origin,
                        refund_cap_cents = EXCLUDED.refund_cap_cents,
                        specificity_tier = EXCLUDED.specificity_tier,
                        effective_from = EXCLUDED.effective_from,
                        effective_to = EXCLUDED.effective_to,
                        status = EXCLUDED.status, seed_version = 3
                    WHERE policy_clauses.policy_epoch = 1
                    """,
                    (
                        item.clause_id,
                        item.doc_id,
                        item.status,
                        item.specificity_tier,
                        item.effective_from,
                        item.effective_to,
                        item.parent_context,
                        item.norm_content,
                        item.refund_cap_cents,
                        Jsonb(item.stored_scope),
                        Jsonb(tokenizer.tokens(item.search_text)),
                        vector_text(vector),
                        mode,
                    ),
                )
        for record in [*initial.cases, *expanded.cases]:
            identity = expanded.orders[record.order_id]
            first = {
                "kind": "billing_posted" if record.domain_type == "billing" else "delivered",
                "at": str(identity.get("policy_event_at", "2026-11-08"))[:10],
                "description": "客观签收或记账记录已落库。",
            }
            timeline = [
                first,
                *[
                    {
                        "kind": "audit_observation",
                        "sequence": index,
                        "at": "2026-11-09" if historical else first["at"],
                        "description": "物流或账单事件已复核，关联编号仅用于内部台账追溯。",
                    }
                    for index in range(20 if record.case_id == "CL-1001" else 2)
                ],
            ]
            await conn.execute(
                """
                INSERT INTO orders (
                    order_id, paid_cents, refunded_cents, items_json, timeline_events, seed_version
                ) VALUES (%s, %s, %s, %s, %s, 3)
                ON CONFLICT (order_id) DO UPDATE SET items_json = EXCLUDED.items_json,
                    timeline_events = EXCLUDED.timeline_events,
                    paid_cents = CASE WHEN %s THEN EXCLUDED.paid_cents ELSE orders.paid_cents END,
                    refunded_cents = CASE WHEN %s THEN EXCLUDED.refunded_cents
                        ELSE orders.refunded_cents END,
                    seed_version = 3
                WHERE orders.seed_version < 3 OR %s
                """,
                (
                    record.order_id,
                    record.paid_cents,
                    record.refunded_cents,
                    Jsonb([{"name": record.item_name, **identity}]),
                    Jsonb(timeline),
                    historical,
                    historical,
                    historical,
                ),
            )
            await conn.execute(
                """
                INSERT INTO dispute_cases (
                    case_id, order_id, domain_type, title, customer_claim, requested_cents,
                    media_refs, seed_version
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, 2)
                ON CONFLICT (case_id) DO UPDATE SET
                    media_refs = EXCLUDED.media_refs, title = EXCLUDED.title,
                    domain_type = EXCLUDED.domain_type, customer_claim = EXCLUDED.customer_claim,
                    requested_cents = EXCLUDED.requested_cents, seed_version = 2
                WHERE dispute_cases.seed_version = 1 OR %s
                """,
                (
                    record.case_id,
                    record.order_id,
                    record.domain_type,
                    record.title,
                    record.customer_claim,
                    record.requested_cents,
                    Jsonb(expanded.media.get(record.case_id, [])),
                    historical,
                ),
            )
            if not historical:
                text = normalize_text(
                    f"{record.item_name} · {identity.get('currency', 'CNY')} · "
                    f"实付 {record.paid_cents} 分，已退 {record.refunded_cents} 分。"
                )
                await conn.execute(
                    """INSERT INTO evidence_items(evidence_id,case_id,source_type,
                    norm_text_utf8_lf,content_hash,meta_json,seed_version)
                    VALUES (%s,%s,'TOOL',%s,%s,'{"origin":"erp_ledger"}',3)
                    ON CONFLICT(evidence_id) DO NOTHING""",
                    (f"{record.case_id}-ledger-v1", record.case_id, text, content_hash(text)),
                )
        for record in initial.cases:
            for item in (record.evidence("POLICY"), record.evidence("TOOL")):
                await conn.execute(
                    """
                    INSERT INTO evidence_items (
                        evidence_id, case_id, source_type, norm_text_utf8_lf, content_hash,
                        meta_json, seed_version
                    ) VALUES (%s, %s, %s, %s, %s, %s, 1) ON CONFLICT (evidence_id) DO NOTHING
                    """,
                    (
                        item.evidence_id,
                        item.case_id,
                        item.source_type,
                        item.norm_text_utf8_lf,
                        item.content_hash,
                        Jsonb(
                            {"clause_id": record.clause_id} if item.source_type == "POLICY" else {}
                        ),
                    ),
                )


async def main() -> None:
    async with provider() as (mode, transport):
        await seed_database(SearchProvider(transport), mode)


if __name__ == "__main__":
    asyncio.run(main())
