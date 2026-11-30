from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from claimledger.contracts import ProposalDraft, Revision, RunRejected, TraceDetail, TraceEvent
from claimledger.evidence import EvidenceItem, EvidenceSpan, content_hash, normalize_text
from claimledger.execution import RefundLimits, check_refund
from claimledger.graphs.demo import verify_proposal
from claimledger.storage.seed import load_seed
from evals.manifest import Manifest, score_sample

pytestmark = pytest.mark.m1


@pytest.mark.parametrize(
    ("amount", "cap", "violations"),
    [
        (0, 200, ()),
        (199, 200, ()),
        (200, 200, ()),
        (201, 200, ("policy_cap",)),
        (300, 400, ()),
        (301, 400, ("ledger_balance",)),
        (301, 300, ("ledger_balance", "policy_cap")),
    ],
)
def test_double_guard(amount: int, cap: int, violations: tuple[str, ...]) -> None:
    limits = RefundLimits(paid_cents=500, refunded_cents=200, policy_cap_cents=cap)
    assert limits.remaining_cents == 300
    assert check_refund(amount, limits) == violations


@pytest.mark.parametrize("amount", [-1, True, 1.0, "1", 9_007_199_254_740_992])
def test_reject_invalid_integer_cents(amount: int) -> None:
    with pytest.raises(ValidationError):
        RefundLimits(paid_cents=amount, refunded_cents=0, policy_cap_cents=0)
    with pytest.raises(ValueError, match="integer cents"):
        check_refund(amount, RefundLimits(paid_cents=10, refunded_cents=0, policy_cap_cents=10))


def test_refund_fully_consumed_and_invalid_history() -> None:
    limits = RefundLimits(paid_cents=25, refunded_cents=25, policy_cap_cents=40)
    assert check_refund(0, limits) == ()
    assert check_refund(1, limits) == ("ledger_balance",)
    with pytest.raises(ValidationError, match="historical refunds"):
        RefundLimits(paid_cents=25, refunded_cents=26, policy_cap_cents=40)


def test_evidence_codepoint_span_and_negative_cases() -> None:
    raw = "\ufeff单据📄\r\nCafe\u0301\r末"
    text = normalize_text(raw)
    assert text == "单据📄\nCafe\u0301\n末"
    item = EvidenceItem(
        evidence_id="proof",
        case_id="case",
        source_type="TOOL",
        norm_text_utf8_lf=text,
        content_hash=content_hash(text),
    )
    EvidenceSpan(evidence_id="proof", start=2, end=6, quote="📄\nCa").verify(item)
    for span in (
        EvidenceSpan(evidence_id="other", start=2, end=6, quote="📄\nCa"),
        EvidenceSpan(evidence_id="proof", start=3, end=7, quote="📄\nCa"),
        EvidenceSpan(evidence_id="proof", start=2, end=600, quote="📄\nCa"),
    ):
        with pytest.raises(ValueError, match="does not match"):
            span.verify(item)
    with pytest.raises(ValidationError, match="span requires"):
        EvidenceSpan(evidence_id="proof", start=3, end=3, quote="📄")
    for invalid, digest in ((raw, content_hash(raw)), (text, "0" * 64)):
        with pytest.raises(ValidationError):
            EvidenceItem(
                evidence_id="proof",
                case_id="case",
                source_type="TOOL",
                norm_text_utf8_lf=invalid,
                content_hash=digest,
            )
    with pytest.raises(ValidationError):
        item.__setattr__("norm_text_utf8_lf", "changed")


def test_revision_links_and_trace_seq() -> None:
    seed = load_seed().cases[0]
    run = seed.run_input()
    proposal = verify_proposal(
        run,
        ProposalDraft(
            refund_cents=38500,
            clause_id=seed.clause_id,
            quote=seed.baseline_quote,
            rationale="合规",
        ),
    )
    revision = Revision(
        revision_id=uuid4(),
        run_id=uuid4(),
        case_id=seed.case_id,
        rev_number=1,
        policy_epoch=1,
        trigger_type="demo_run",
        applied_clauses=(seed.clause_id,),
        evidence_ids=(run.policy_evidence.evidence_id,),
        proposal=proposal,
        created_at=datetime.now(UTC),
    )
    revision_input = revision.model_dump()
    for field, value in [
        ("evidence_ids", ["other"]),
        ("applied_clauses", ["other"]),
        ("rev_number", 0),
    ]:
        with pytest.raises(ValidationError):
            Revision.model_validate(revision_input | {field: value})
    trace = TraceEvent(
        span_id=uuid4(),
        run_id=revision.run_id,
        case_id=seed.case_id,
        seq=1,
        node_name="guard.accepted",
        detail=TraceDetail(),
        created_at=datetime.now(UTC),
    )
    for seq in (0, True, "1", 2_147_483_648):
        with pytest.raises(ValidationError):
            TraceEvent.model_validate(trace.model_dump() | {"seq": seq})


def test_wrong_clause_quote_and_proposal_amount_are_rejected() -> None:
    seed = load_seed().cases[0]
    run = seed.run_input()
    base = {
        "refund_cents": 38500,
        "clause_id": seed.clause_id,
        "quote": seed.baseline_quote,
        "rationale": "合规",
    }
    for update, code in (
        ({"clause_id": "missing"}, "wrong_clause"),
        ({"quote": "虚构条款"}, "invalid_evidence_quote"),
        ({"refund_cents": 50000}, "ledger_balance,policy_cap"),
    ):
        with pytest.raises(RunRejected, match=code):
            verify_proposal(run, ProposalDraft.model_validate(base | update))


def test_evaluation_manifest() -> None:
    path = Path(__file__).resolve().parents[1] / "evals" / "manifest-v1.json"
    manifest = Manifest.model_validate_json(path.read_bytes())
    sample = manifest.samples[0]
    assert score_sample(sample, {sample.checks[0]: True, sample.checks[1]: False}).passed == 1
    with pytest.raises(ValueError, match="must match"):
        score_sample(sample, {sample.checks[0]: True})
    payload = manifest.model_dump(mode="json")
    payload["samples"].append(
        sample.model_dump(mode="json")
        | {
            "split": "holdout",
            "sample_id": "holdout-from-the-same-case",
        }
    )
    with pytest.raises(ValidationError, match="cannot span"):
        Manifest.model_validate(payload)
