from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from claimledger.evidence import EvidenceItem, EvidenceSpan
from claimledger.execution import Cents, RefundLimits
from claimledger.execution.actions import ActionName, ActionStatus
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
    status: Literal[
        "open",
        "investigating",
        "held",
        "review",
        "stale",
        "approved",
        "rejected",
        "executing",
        "executed",
    ]
    hold_reason: str | None = None


class SourceLink(Contract):
    label: str = Field(min_length=1, max_length=160)
    url: str = Field(pattern=r"^https://[^\s]+$", max_length=2048)


class QueueCase(CaseSummary):
    currency: Literal["CNY", "USD", "GBP"] = "CNY"
    sources: list[SourceLink] = Field(default_factory=list)
    fulfillment_state: Literal["unexecuted", "in_progress", "fulfilled"]
    dispute_state: Literal[
        "investigation", "needs_evidence", "review", "fulfillment", "chargeback", "closed"
    ]


class ProposalDraft(Contract):
    refund_cents: Cents
    clause_id: str = Field(min_length=1)
    quote: str = Field(min_length=1, max_length=2000)
    rationale: str = Field(min_length=1, max_length=2000)
    compensation_cents: Cents = 0


class Proposal(Contract):
    refund_cents: Cents
    rationale: str = Field(min_length=1, max_length=2000)
    clause_id: str = Field(min_length=1)
    citation: EvidenceSpan
    limits: RefundLimits
    compensation_cents: Cents = 0


class RejectedClause(Contract):
    clause_id: str
    reason: Literal["superseded", "not_yet_effective", "expired", "lower_priority", "outside_scope"]


class VisualCheck(Contract):
    media_id: str
    status: Literal["matched", "mismatch", "unreadable"]
    extracted: dict[str, str]
    compared: dict[str, str | None]


class FieldChange(Contract):
    field: str
    before: int | str
    after: int | str


class PrecedentRef(Contract):
    precedent_id: UUID
    source_case_id: str
    scenario_summary: str
    ruling_principle: str
    refund_cents: Cents


class Revision(Contract):
    revision_id: UUID
    run_id: UUID
    case_id: str
    rev_number: Positive
    policy_epoch: Positive
    trigger_type: Literal["demo_run", "investigation", "policy_change", "manual_override"]
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    applied_clauses: tuple[str, ...] = Field(min_length=1)
    rejected_clauses: tuple[RejectedClause, ...] = ()
    visual_checks: tuple[VisualCheck, ...] = ()
    review_note: str = ""
    remember_precedent: bool = False
    diff_from_prev: tuple[FieldChange, ...] = ()
    used_precedents: tuple[PrecedentRef, ...] = ()
    proposal: Proposal
    created_at: datetime

    @model_validator(mode="after")
    def check_provenance(self) -> Self:
        if self.proposal.citation.evidence_id not in self.evidence_ids:
            raise ValueError("revision must include the cited evidence")
        if self.proposal.clause_id not in self.applied_clauses:
            raise ValueError("revision must include the cited clause")
        return self


class ActionSummary(Contract):
    action_key: str
    tool_name: ActionName
    status: ActionStatus
    attempts: int
    receipt_json: dict[str, object] | None = None


class CaseDossier(Contract):
    case: QueueCase
    limits: RefundLimits
    evidence: list[EvidenceItem]
    revision: Revision | None
    media_ids: tuple[str, ...] = ()
    visual_checks: tuple[VisualCheck, ...] = ()
    active_run_id: UUID | None = None
    external_freeze_flag: bool = False
    actions: tuple[ActionSummary, ...] = ()


class HeldRun(Contract):
    run_id: UUID
    status: Literal["held"] = "held"
    reason: str
    visual_checks: tuple[VisualCheck, ...] = ()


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
    "tool.completed",
    "context.prepared",
    "search.completed",
    "guard.repair",
    "run.held",
    "review.approved",
    "review.rejected",
    "case.frozen",
    "fulfillment.completed",
    "fulfillment.retry",
    "fulfillment.blocked",
    "policy.affected",
    "precedent.saved",
]


class TraceDetail(Contract):
    mode: Literal["live", "replay"] | None = None
    usage: Usage | None = None
    code: str | None = None
    revision_id: UUID | None = None
    thinking_mode: Literal["fast", "vision", "reasoning"] | None = None
    raw_context_bytes: int | None = Field(default=None, ge=0)
    compacted_context_bytes: int | None = Field(default=None, ge=0)
    raw_tokens: int | None = Field(default=None, ge=0)
    compacted_tokens: int | None = Field(default=None, ge=0)
    tool_name: str | None = None
    latency_ms: int | None = Field(default=None, ge=0)
    visual_checks: tuple[VisualCheck, ...] = ()


class TraceEvent(Contract):
    span_id: UUID
    run_id: UUID
    case_id: str
    seq: Positive
    node_name: EventName
    detail: TraceDetail
    created_at: datetime
