import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
from PIL import Image

from claimledger.evidence import EvidenceItem, EvidenceSpan, content_hash
from claimledger.evidence.budget import BudgetExhausted, ContextBudgetManager
from claimledger.evidence.media import VisualReading
from claimledger.graphs.investigation import compare
from claimledger.providers.replay import (
    Operation,
    ReplayError,
    ReplayTransport,
    Wire,
    write_recording,
)
from claimledger.retrieval.hybrid import reciprocal_rank
from claimledger.retrieval.policies import PolicyTokenizer, load_policies

pytestmark = pytest.mark.m2


def test_mixed_identifiers_and_parent_rules_are_preserved() -> None:
    tokenizer = PolicyTokenizer(["2026-11-B4", "C-102"])
    assert {"2026-11-b4", "c-102"} <= set(tokenizer.tokens("咖啡机2026-11-B4按C-102复核"))
    clause = next(item for item in load_policies() if item.clause_id == "C-102")
    assert "拆封事实" in clause.parent_context
    assert not clause.scope.matches("goods", {"category": "coffee", "gift_opened": False})
    assert reciprocal_rank(["A", "B", "C"], ["B", "D", "C"]) == ["B", "C", "A", "D"]


def test_replay_overlap_deduplication_checks_response_hash(tmp_path: Path) -> None:
    request, response = {"text": "同一输入"}, {"answer": "同一输出"}
    output = tmp_path / "shared.json"
    call: tuple[Operation, Wire, Wire] = ("chat", request, response)
    write_recording(output, "synthetic_baseline", [call, call])
    transport = ReplayTransport(output)
    assert len(transport.entries) == 1
    assert asyncio.run(transport.exchange("chat", request)) == response
    with pytest.raises(ReplayError, match="conflicting"):
        write_recording(
            output,
            "synthetic_baseline",
            [("chat", request, response), ("chat", request, {"answer": "different"})],
        )
    assert len(ReplayTransport(output).entries) == 1


def test_folding_preserves_exact_unicode_span_and_bounded_reopen() -> None:
    original = "原始订单 📄\n退款 385 元。\n" + "复核观测事件\n" * 90
    item = EvidenceItem(
        evidence_id="tool-01",
        case_id="CL",
        source_type="TOOL",
        norm_text_utf8_lf=original,
        content_hash=content_hash(original),
    )
    quote = "退款 385 元。"
    start = original.index(quote)
    citation = EvidenceSpan(evidence_id="tool-01", start=start, end=start + len(quote), quote=quote)
    citation.verify(item)
    manager = ContextBudgetManager()
    view = manager.prepare("研判", "漏水", "", [item])
    assert view.compacted_tokens < view.raw_tokens
    assert view.tools[0].evidence_id == item.evidence_id
    assert item.norm_text_utf8_lf == original
    citation.verify(item)
    with pytest.raises(BudgetExhausted, match="reopened_evidence_budget"):
        manager.reopen(item.evidence_id, [item])
    with pytest.raises(KeyError):
        manager.reopen("untrusted-unrelated-id", [item])
    with pytest.raises(BudgetExhausted, match="claim_budget"):
        manager.prepare("研判", "noise" * 1000, "", [item])


def test_nonmatching_identifier_cannot_pass_because_model_matches() -> None:
    facts = {"model": "CL-X20", "batch_code": "2026-11-B4", "serial_number": "X-001"}
    assert (
        compare(
            "sample",
            VisualReading(readable=True, model="CL-X20", serial_number="X-002"),
            facts,
        ).status
        == "mismatch"
    )
    assert (
        compare("sample", VisualReading(readable=True, model="CL-X20"), facts).status
        == "unreadable"
    )
    assert (
        compare("sample", VisualReading(readable=True, serial_number="X-001"), facts).status
        == "matched"
    )


@pytest.fixture
def gateway():
    url = os.getenv("CLAIMLEDGER_TEST_URL")
    if not url:
        pytest.skip("CLAIMLEDGER_TEST_URL runs integration tests against a fresh Compose database")
    with httpx.Client(base_url=url, timeout=45) as client:
        yield client


def test_real_mcp_graph_and_policy_pipeline(gateway: httpx.Client, tmp_path: Path) -> None:
    clean = gateway.post("/api/cases/CL-1001/runs")
    assert clean.status_code == 200, clean.text
    revision = clean.json()
    assert revision["applied_clauses"] == ["C-102"]
    assert {"clause_id": "C-090", "reason": "superseded"} in revision["rejected_clauses"]
    assert revision["proposal"]["refund_cents"] == 38500
    assert revision["visual_checks"][0]["status"] == "matched"
    original = gateway.get("/api/cases/CL-1001").json()["evidence"]
    piece = revision["proposal"]["citation"]
    citation = EvidenceSpan.model_validate(piece)
    citation.verify(
        EvidenceItem.model_validate(
            next(item for item in original if item["evidence_id"] == piece["evidence_id"])
        )
    )
    receipt = gateway.get("/api/cases/CL-1001/media/a450f019")
    path = tmp_path / "receipt.png"
    path.write_bytes(receipt.content)
    with Image.open(path) as image:
        assert image.size == (640, 360)
        assert image.getexif() == {}
    assert gateway.get("/api/cases/CL-1002/media/a450f019").status_code == 404
    text = gateway.post("/api/cases/CL-1002/runs").json()
    assert text["proposal"]["refund_cents"] == 12000
    assert text["visual_checks"] == []


@pytest.mark.parametrize(
    ("case_id", "reason", "visual"),
    [
        ("CL-1003", "identity_mismatch", "mismatch"),
        ("CL-1004", "unreadable_evidence", "unreadable"),
    ],
)
def test_persisted_held_case_requires_the_current_run(
    gateway: httpx.Client, case_id: str, reason: str, visual: str
) -> None:
    url = f"/api/cases/{case_id}"
    case = gateway.get(url).json()
    resume = {"resume": case["active_run_id"]} if case["active_run_id"] else None
    response = gateway.post(f"{url}/runs", params=resume)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["reason"] == reason
    assert result["visual_checks"][0]["status"] == visual
    assert gateway.post(f"{url}/runs").status_code == 409
    assert (
        gateway.post(
            f"{url}/runs", params={"resume": "00000000-0000-0000-0000-000000000000"}
        ).status_code
        == 409
    )
    case = gateway.get(url).json()
    assert case["case"]["status"] == "held"
    assert case["revision"] is None
    assert case["visual_checks"] == result["visual_checks"]


def test_two_investigations_cannot_own_one_case(gateway: httpx.Client) -> None:
    url = "/api/cases/CL-1005"
    before = gateway.get(url).json()["revision"]
    with ThreadPoolExecutor(2) as threads:
        first = threads.submit(gateway.post, f"{url}/runs")
        second = threads.submit(gateway.post, f"{url}/runs")
    assert sorted([first.result().status_code, second.result().status_code]) == [200, 409]
    after = gateway.get(url).json()["revision"]
    assert after["rev_number"] == (before["rev_number"] if before else 0) + 1
