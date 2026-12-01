from hashlib import sha256
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


def normalize_text(text: str) -> str:
    normalized = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if not normalized or "\x00" in normalized:
        raise ValueError("evidence requires nonempty text without NUL")
    normalized.encode("utf-8", errors="strict")
    return normalized


def content_hash(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


class EvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: str = Field(min_length=1)
    case_id: str = Field(min_length=1)
    source_type: Literal["POLICY", "TOOL", "MEDIA"]
    origin: (
        Literal[
            "customer_statement",
            "erp_ledger",
            "vision_extracted",
            "human_verified",
            "attachment",
            "policy",
        ]
        | None
    ) = None
    norm_text_utf8_lf: str
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def check_original(self) -> Self:
        if self.norm_text_utf8_lf != normalize_text(self.norm_text_utf8_lf):
            raise ValueError("evidence text must already use UTF-8/LF")
        if self.content_hash != content_hash(self.norm_text_utf8_lf):
            raise ValueError("evidence hash mismatch")
        return self


class EvidenceSpan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: str = Field(min_length=1)
    start: int = Field(strict=True, ge=0)
    end: int = Field(strict=True, gt=0)
    quote: str = Field(min_length=1)

    @model_validator(mode="after")
    def check_range(self) -> Self:
        if self.end <= self.start:
            raise ValueError("span requires start < end")
        return self

    def verify(self, item: EvidenceItem) -> None:
        if (
            self.evidence_id != item.evidence_id
            or self.end > len(item.norm_text_utf8_lf)
            or item.norm_text_utf8_lf[self.start : self.end] != self.quote
        ):
            raise ValueError("evidence span does not match the original")
