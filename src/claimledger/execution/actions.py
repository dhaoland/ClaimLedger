from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from claimledger.execution import Cents
from claimledger.providers.replay import Wire, fingerprint

type ActionName = Literal["refund", "issue_compensation", "send_ruling"]
type ActionStatus = Literal["queued", "retry", "succeeded", "blocked"]
ORDER = ("refund", "issue_compensation", "send_ruling")


class ActionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    order_id: str
    amount_cents: Cents = 0
    rationale: str | None = None


def key_for(case_id: str, revision: UUID, tool: ActionName) -> str:
    return fingerprint({"case_id": case_id, "revision_id": str(revision), "tool": tool})


def hash_for(tool: ActionName, payload: Wire) -> str:
    return fingerprint({"tool": tool, "payload": payload})
