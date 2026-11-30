from dataclasses import dataclass
from typing import Literal

from claimledger.providers.deepseek import Mode


@dataclass(frozen=True)
class RunFeatures:
    hybrid: bool = True
    investigation: bool = True
    guardrails: bool = True
    folding: bool = True
    precedents: bool = True
    thinking: Literal["fast", "all", "dynamic"] = "dynamic"

    def text_mode(self, *, conflict: bool = False) -> Mode:
        if self.thinking == "all" or (self.thinking == "dynamic" and conflict):
            return "reasoning"
        return "fast"


PRODUCTION = RunFeatures()
