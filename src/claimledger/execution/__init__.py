from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_CENTS = 9_007_199_254_740_991
Cents = Annotated[int, Field(strict=True, ge=0, le=MAX_CENTS)]
AmountViolation = Literal["ledger_balance", "policy_cap"]


class RefundLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    paid_cents: Cents
    refunded_cents: Cents
    policy_cap_cents: Cents

    @model_validator(mode="after")
    def check_ledger(self) -> Self:
        if self.refunded_cents > self.paid_cents:
            raise ValueError("historical refunds exceed paid balance")
        return self

    @property
    def remaining_cents(self) -> int:
        return self.paid_cents - self.refunded_cents


def check_refund(proposed_cents: Cents, limits: RefundLimits) -> tuple[AmountViolation, ...]:
    if type(proposed_cents) is not int or not 0 <= proposed_cents <= MAX_CENTS:
        raise ValueError("proposed refund must be nonnegative integer cents")
    violations: list[AmountViolation] = []
    if proposed_cents > limits.remaining_cents:
        violations.append("ledger_balance")
    if proposed_cents > limits.policy_cap_cents:
        violations.append("policy_cap")
    return tuple(violations)
