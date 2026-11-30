from collections import Counter
from hashlib import sha256
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator

from claimledger.contracts import Contract
from claimledger.execution import Cents
from claimledger.providers.replay import Wire
from evals.manifest import Dimension

DATASET = Path(__file__).with_name("adversarial-v2.jsonl")
type Split = Literal["development", "holdout"]
type Workflow = Literal["none", "recall_diff", "freeze_cas", "partial_resume"]


class Expected(Contract):
    outcome: Literal["recommendation", "manual"]
    refund_cents: Cents | None = None
    compensation_cents: Cents | None = None
    clause_id: str | None = None
    reason: str | None = None
    rejected_clause: str | None = None
    visual: Literal["matched"] | None = None
    precedent: bool = False

    @model_validator(mode="after")
    def complete(self) -> Self:
        if self.outcome == "manual":
            if not self.reason or self.clause_id is not None or self.refund_cents is not None:
                raise ValueError("manual labels require a reason and leave monetary fields empty")
        elif not self.clause_id or self.refund_cents is None or self.compensation_cents is None:
            raise ValueError("recommendations require a clause and both amounts")
        return self


class AdversarialSample(Contract):
    case_id: str = Field(pattern=r"^EV-[0-9]{3}$")
    label: str
    split: Split
    dimension: Dimension
    domain: Literal["goods", "billing"]
    claim: str
    paid_cents: Cents
    refunded_cents: Cents
    requested_cents: Cents
    order: Wire
    attachments: list[str]
    noise_events: int = Field(ge=0, le=80)
    policy_epoch: Literal[1, 2]
    workflow: Workflow
    expected: Expected

    @model_validator(mode="after")
    def ledger_consistent(self) -> Self:
        if self.refunded_cents > self.paid_cents:
            raise ValueError("historical refund exceeds payment")
        if self.expected.refund_cents is not None and self.expected.refund_cents > min(
            self.paid_cents - self.refunded_cents, self.requested_cents
        ):
            raise ValueError("gold refund exceeds payment balance or request")
        if (self.workflow != "none") != (self.dimension == Dimension.RECOVERY):
            raise ValueError("operational events belong to the recovery dimension")
        return self


def load_suite(path: Path = DATASET) -> list[AdversarialSample]:
    raw = path.read_bytes()
    expected = path.with_suffix(".sha256").read_text(encoding="ascii").strip()
    if sha256(raw).hexdigest() != expected:
        raise ValueError("the locked sample set or split has changed")
    samples = [AdversarialSample.model_validate_json(line) for line in raw.splitlines()]
    if len(samples) != 50 or len({item.case_id for item in samples}) != 50:
        raise ValueError("assessment requires exactly 50 different cases")
    total = Counter((sample.dimension, sample.split) for sample in samples)
    if any(
        total[dimension, "development"] != 6 or total[dimension, "holdout"] != 4
        for dimension in Dimension
    ):
        raise ValueError("each dimension must have six development and four holdout cases")
    return samples
