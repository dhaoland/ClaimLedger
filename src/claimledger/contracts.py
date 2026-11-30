from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from claimledger.evidence import EvidenceItem, EvidenceSpan
from claimledger.execution import Cents, RefundLimits
from claimledger.providers.deepseek import Usage

Positive = Annotated[int, Field(strict=True, gt=0, le=2_147_483_647)]


class RunRejected(ValueError):
    pass


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CaseSummary(Contract):
    case_id: str
    order_id: str
    domain_type: Literal["goods", "billing"]
    title: str
    customer_claim: str
    requested_cents: Cents
    status: Literal["open", "review"]


class ProposalDraft(Contract):
    refund_cents: Cents
    clause_id: str = Field(min_length=1)
    quote: str = Field(min_length=1, max_length=2000)
    rationale: str = Field(min_length=1, max_length=2000)


class Proposal(Contract):
    refund_cents: Cents
    rationale: str = Field(min_length=1, max_length=2000)
    clause_id: str = Field(min_length=1)
    citation: EvidenceSpan
    limits: RefundLimits


class Revision(Contract):
    revision_id: UUID
    run_id: UUID
    case_id: str
    rev_number: Positive
    policy_epoch: Positive
    trigger_type: Literal["demo_run"]
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    applied_clauses: tuple[str, ...] = Field(min_length=1)
    proposal: Proposal
    created_at: datetime

    @model_validator(mode="after")
    def check_provenance(self) -> Self:
        if self.proposal.citation.evidence_id not in self.evidence_ids:
            raise ValueError("revision must include the cited evidence")
        if self.proposal.clause_id not in self.applied_clauses:
            raise ValueError("revision must include the cited clause")
        return self


class CaseDossier(Contract):
    case: CaseSummary
    limits: RefundLimits
    evidence: list[EvidenceItem]
    revision: Revision | None


class RunInput(Contract):
    case: CaseSummary
    limits: RefundLimits
    clause_id: str
    policy_epoch: Positive
    policy_evidence: EvidenceItem


type EventName = Literal[
    "run.started",
    "case.loaded",
    "provider.completed",
    "guard.accepted",
    "revision.saved",
    "run.rejected",
    "run.failed",
]


class TraceDetail(Contract):
    mode: Literal["live", "replay"] | None = None
    usage: Usage | None = None
    code: str | None = None
    revision_id: UUID | None = None


class TraceEvent(Contract):
    span_id: UUID
    run_id: UUID
    case_id: str
    seq: Positive
    node_name: EventName
    detail: TraceDetail
    created_at: datetime
