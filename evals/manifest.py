"""Five-dimensional sample contract and deterministic check aggregation."""

from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Text = Annotated[str, Field(min_length=1)]


class Dimension(StrEnum):
    LEDGER = "ledger_balance"
    POLICY = "policy_conflict"
    MEDIA = "cross_modal_grounding"
    CONTEXT = "injection_and_noise"
    RECOVERY = "policy_change_and_recovery"


class Sample(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sample_id: Text
    case_id: Text
    dimension: Dimension
    split: Literal["development", "holdout"]
    checks: list[Text] = Field(min_length=1)


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    samples: list[Sample] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_samples(self) -> Self:
        ids = {sample.sample_id for sample in self.samples}
        if len(ids) != len(self.samples):
            raise ValueError("sample IDs must be unique")
        splits: dict[str, str] = {}
        for sample in self.samples:
            if splits.setdefault(sample.case_id, sample.split) != sample.split:
                raise ValueError("a source case cannot span development and holdout")
            if len(set(sample.checks)) != len(sample.checks):
                raise ValueError("sample checks must be unique")
        return self


class Score(BaseModel):
    passed: int
    total: int


def score_sample(sample: Sample, observed: Mapping[str, bool]) -> Score:
    if set(sample.checks) != observed.keys():
        raise ValueError("observed checks must match declared checks")
    return Score(passed=sum(observed.values()), total=len(sample.checks))
