from dataclasses import dataclass
from typing import Literal

from claimledger.evidence import EvidenceItem

type Partition = Literal["instructions", "claim", "policy", "tools"]
DEFAULT_BUDGETS: dict[Partition, int] = {
    "instructions": 1700,
    "claim": 2200,
    "policy": 6800,
    "tools": 1200,
}


class BudgetExhausted(ValueError):
    pass


@dataclass(frozen=True)
class ToolView:
    evidence_id: str
    view: str


@dataclass(frozen=True)
class ContextView:
    tools: tuple[ToolView, ...]
    raw_bytes: int
    compacted_bytes: int

    @property
    def raw_tokens(self) -> int:
        return self.raw_bytes

    @property
    def compacted_tokens(self) -> int:
        return self.compacted_bytes


class ContextBudgetManager:
    def __init__(self, budgets: dict[Partition, int] | None = None) -> None:
        self.budgets = dict(DEFAULT_BUDGETS if budgets is None else budgets)

    def utf8_bytes(self, text: str) -> int:
        # One token per UTF-8 byte is a conservative offline BPE bound.
        return len(text.encode("utf-8"))

    def prepare(
        self,
        instructions: str,
        claim: str,
        policy: str,
        evidence: list[EvidenceItem],
        *,
        fold: bool = True,
    ) -> ContextView:
        protected: dict[Partition, str] = {
            "instructions": instructions,
            "claim": claim,
            "policy": policy,
        }
        fixed = 0
        for name, text in protected.items():
            count = self.utf8_bytes(text)
            if fold and count > self.budgets[name]:
                raise BudgetExhausted(f"{name}_budget")
            fixed += count
        originals = [ToolView(item.evidence_id, item.norm_text_utf8_lf) for item in evidence]
        sizes = [self.utf8_bytes(f"{item.evidence_id}\n{item.view}") for item in originals]
        raw = fixed + sum(sizes)
        if not fold:
            return ContextView(tuple(originals), raw, raw)
        views = originals.copy()
        for index in range(len(views)):
            if sum(sizes) <= self.budgets["tools"]:
                break
            item = originals[index]
            first_line = item.view.splitlines()[0][:120]
            views[index] = ToolView(item.evidence_id, f"{first_line} … [reopen evidence_id]")
            sizes[index] = self.utf8_bytes(f"{item.evidence_id}\n{views[index].view}")
        if sum(sizes) > self.budgets["tools"]:
            raise BudgetExhausted("tools_budget")
        return ContextView(tuple(views), raw, fixed + sum(sizes))

    def reopen(self, evidence_id: str, evidence: list[EvidenceItem]) -> str:
        for item in evidence:
            if item.evidence_id == evidence_id:
                text = item.norm_text_utf8_lf
                if self.utf8_bytes(text) > self.budgets["tools"]:
                    raise BudgetExhausted("reopened_evidence_budget")
                return text
        raise KeyError(evidence_id)
