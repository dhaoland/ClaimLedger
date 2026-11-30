import json
import re
from collections.abc import Iterable
from typing import Literal

import jieba
from pydantic import Field

from claimledger.contracts import Contract
from claimledger.evidence import normalize_text
from claimledger.execution import Cents
from claimledger.settings import FIXTURES

IDENTIFIER = re.compile(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+")
HEADING = re.compile(r"^(#{1,6}) (.+)$", re.MULTILINE)
CORPUS = FIXTURES / "policies"


class PolicyScope(Contract):
    domain: Literal["goods", "billing"]
    batch_code: str | None = None
    category: str | None = None
    gift_opened: bool | None = None
    promotion: bool | None = None

    def matches(self, domain: str, facts: dict[str, object]) -> bool:
        if self.domain != domain:
            return False
        return all(
            facts.get(key) == value
            for key, value in self.model_dump(exclude_none=True, exclude={"domain"}).items()
        )


class Rules(Contract):
    scope: PolicyScope
    specificity_tier: int = Field(gt=0)
    refund_cap_cents: Cents
    compensation_cents: Cents = 0
    status: Literal["active", "superseded"] = "active"
    effective_from: str = "2025-01-01T00:00:00Z"
    effective_to: str | None = None


class Clause(Rules):
    clause_id: str
    doc_id: str
    parent_context: str
    norm_content: str

    @property
    def search_text(self) -> str:
        return f"{self.clause_id}\n{self.parent_context}\n{self.norm_content}"

    @property
    def stored_scope(self) -> dict[str, object]:
        return {
            **self.scope.model_dump(exclude_none=True),
            "compensation_cents": self.compensation_cents,
        }


def parse_policy(doc_id: str, markdown: str) -> list[Clause]:
    markdown = normalize_text(markdown)
    matches = list(HEADING.finditer(markdown))
    parents: list[tuple[int, str]] = []
    clauses: list[Clause] = []
    for index, match in enumerate(matches):
        level = len(match[1])
        title = match[2]
        end = matches[index + 1].start() if index + 1 < len(matches) else len(markdown)
        body = markdown[match.end() : end].strip()
        while parents and parents[-1][0] >= level:
            parents.pop()
        clause_id = title.split(maxsplit=1)[0]
        if not IDENTIFIER.fullmatch(clause_id):
            parents.append((level, f"{title}\n{body}".strip()))
            continue
        metadata, _, text = body.partition("\n")
        if not metadata.startswith("<!-- ") or not metadata.endswith(" -->") or not text.strip():
            raise ValueError(f"missing metadata or text for clause {clause_id}")
        rules = Rules.model_validate(json.loads(metadata[5:-4]))
        clauses.append(
            Clause(
                **rules.model_dump(),
                clause_id=clause_id,
                doc_id=doc_id,
                parent_context="\n".join(text for _, text in parents),
                norm_content=f"{title}\n{text.strip()}\n",
            )
        )
    if not clauses or len({item.clause_id for item in clauses}) != len(clauses):
        raise ValueError(f"policy {doc_id} requires unique clause identifiers")
    return clauses


def load_policies() -> list[Clause]:
    return [
        clause
        for path in sorted(CORPUS.glob("*.md"))
        for clause in parse_policy(path.stem, path.read_text(encoding="utf-8"))
    ]


class PolicyTokenizer:
    def __init__(self, dictionary: Iterable[str] = ()) -> None:
        self.seg = jieba.Tokenizer()
        self.seg.initialize()
        self.protected = {word.upper() for word in dictionary}
        for word in sorted(self.protected):
            self.seg.add_word(word, freq=200_000)

    def tokens(self, text: str) -> list[str]:
        result: list[str] = []
        start = 0
        for match in IDENTIFIER.finditer(text):
            result.extend(self._words(text[start : match.start()]))
            result.append(match[0].lower())
            start = match.end()
        result.extend(self._words(text[start:]))
        return result

    def _words(self, text: str) -> list[str]:
        return [word.lower() for word in self.seg.cut(text, HMM=False) if word.isalnum()]
