import asyncio
from pathlib import Path
from typing import Literal

from claimledger.contracts import CaseSummary, Contract, RunInput
from claimledger.evidence import EvidenceItem, content_hash, normalize_text
from claimledger.execution import Cents, RefundLimits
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


async def seed_database() -> None:
    from psycopg import AsyncConnection
    from psycopg.types.json import Jsonb

    seed = load_seed()
    async with await AsyncConnection.connect(database_url()) as conn:
        for record in seed.cases:
            run = record.run_input()
            version = seed.version
            items = [{"name": record.item_name}]
            if record.batch_code is not None:
                items[0]["batch_code"] = record.batch_code
            await conn.execute(
                """
                INSERT INTO orders (order_id, paid_cents, refunded_cents, items_json, seed_version)
                VALUES (%s, %s, %s, %s, %s) ON CONFLICT (order_id) DO NOTHING
            """,
                (
                    record.order_id,
                    run.limits.paid_cents,
                    run.limits.refunded_cents,
                    Jsonb(items),
                    version,
                ),
            )
            await conn.execute(
                """
                INSERT INTO policy_clauses (
                    clause_id, doc_id, policy_epoch, status, specificity_tier, effective_from,
                    parent_context, norm_content, refund_cap_cents, seed_version
                ) VALUES (%s, %s, %s, 'active', 1, '2025-01-01T00:00:00Z', %s, %s, %s, %s)
                ON CONFLICT (clause_id) DO NOTHING
            """,
                (
                    record.clause_id,
                    f"POLICY-{record.domain_type}",
                    run.policy_epoch,
                    record.title,
                    run.policy_evidence.norm_text_utf8_lf,
                    run.limits.policy_cap_cents,
                    version,
                ),
            )
            await conn.execute(
                """
                INSERT INTO dispute_cases (
                    case_id, order_id, domain_type, title, customer_claim, requested_cents,
                    demo_clause_id, seed_version
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (case_id) DO NOTHING
            """,
                (
                    record.case_id,
                    record.order_id,
                    record.domain_type,
                    record.title,
                    record.customer_claim,
                    record.requested_cents,
                    record.clause_id,
                    version,
                ),
            )
            for item in (run.policy_evidence, record.evidence("TOOL")):
                metadata = {"clause_id": record.clause_id} if item.source_type == "POLICY" else {}
                await conn.execute(
                    """
                    INSERT INTO evidence_items (
                        evidence_id, case_id, source_type, norm_text_utf8_lf, content_hash,
                        meta_json, seed_version
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (evidence_id) DO NOTHING
                """,
                    (
                        item.evidence_id,
                        item.case_id,
                        item.source_type,
                        item.norm_text_utf8_lf,
                        item.content_hash,
                        Jsonb(metadata),
                        version,
                    ),
                )


if __name__ == "__main__":
    asyncio.run(seed_database())
