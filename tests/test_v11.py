import base64
import json
import time

import httpx
import pytest

from claimledger.retrieval.policies import AmountRule, policy_limit
from claimledger.settings import FIXTURES
from tests.test_fulfillment import sql

SAMPLES = json.loads((FIXTURES / "intake.json").read_text(encoding="utf-8"))


def submit(client: httpx.Client, path: str, body: dict | None = None) -> dict:
    response = client.post("/api/" + path, json=body)
    assert response.is_success, response.text
    return response.json()


def investigate(client: httpx.Client, case: str) -> dict:
    return submit(client, f"cases/{case}/runs")


def inspect_unit(client: httpx.Client, case: str, serial: str) -> dict:
    return submit(
        client,
        f"cases/{case}/evidence",
        {
            "kind": "human_verified",
            "reviewer": "仓检专员",
            "note": "已当面核对退件序列号与外观。",
            "serial_number": serial,
        },
    )


def test_formula_operands_and_half_up() -> None:
    assert (
        policy_limit(0, {"amount_rule": {"operator": "absolute_cap", "amount_cents": 100}}, 500, {})
        == 100
    )
    assert (
        policy_limit(
            0, {"amount_rule": {"operator": "fixed_deduction"}}, 5, {"opened_gift_value_cents": 10}
        )
        == 0
    )
    assert (
        policy_limit(
            0,
            {"amount_rule": {"operator": "percentage_deduction", "fee_bps": 5000}},
            9999,
            {"item_price_cents": 101},
        )
        == 51
    )
    with pytest.raises(ValueError):
        AmountRule(operator="percentage_deduction", fee_bps=10001)


def test_import_and_warehouse_supplement(integration: httpx.Client) -> None:
    submit(integration, "cases", SAMPLES["coffee"])
    assert investigate(integration, "CL-600")["proposal"]["limits"]["policy_cap_cents"] == 56500
    assert integration.post("/api/cases", json=SAMPLES["coffee"]).status_code == 409
    submit(integration, "cases", SAMPLES["damaged"])
    assert investigate(integration, "CL-601")["reason"] == "warehouse_inspection_required"
    key = inspect_unit(integration, "CL-601", "ERP-601-SN")["evidence_id"]
    result = investigate(integration, "CL-601")
    assert result["proposal"]["limits"]["policy_cap_cents"] == 11000
    assert key in result["evidence_ids"] and result["rev_number"] == 2
    err = integration.post(
        "/api/cases/CL-601/approval",
        json={
            "decision": "override",
            "refund_cents": 11001,
            "note": "review",
            "expected_revision_id": result["revision_id"],
        },
    )
    assert err.status_code == 422


def test_blurred_return_and_human_review(integration: httpx.Client) -> None:
    case = "CL-603"
    submit(integration, "cases", SAMPLES["return_dispute"])
    assert investigate(integration, case)["reason"] == "unreadable_evidence"
    image = integration.get("/api/examples/clear-label.png")
    assert image.headers["content-type"] == "image/png"
    key = submit(
        integration,
        f"cases/{case}/evidence",
        {"kind": "photo", "image_base64": base64.b64encode(image.content).decode()},
    )["evidence_id"]
    fresh = investigate(integration, case)
    assert fresh["rev_number"] == 2 and fresh["visual_checks"][0]["status"] == "matched"
    assert key in fresh["evidence_ids"] and fresh["diff_from_prev"]
    case = "CL-1004"
    if integration.get("/api/cases/" + case).json()["case"]["status"] == "open":
        assert investigate(integration, case)["reason"] == "unreadable_evidence"
    key = inspect_unit(integration, case, "CX20-0031")["evidence_id"]
    result = investigate(integration, case)
    assert result["rev_number"] == 2 and key in result["evidence_ids"]
    assert any(row["after"] == key for row in result["diff_from_prev"])
    assert (
        sql(
            "SELECT proposal_json->>'reason' FROM case_revisions"
            " WHERE case_id='CL-1004' AND rev_number=1"
        )
        == "unreadable_evidence"
    )


def test_time_window_preview_and_incremental_safe_t(integration: httpx.Client) -> None:
    submit(integration, "cases", SAMPLES["safe_t"])
    original = investigate(integration, "CL-602")
    assert original["applied_clauses"] == ["AMZ-503"]
    safe = integration.get("/api/policies/templates").json()["safe-t-30"]
    future = (
        safe.replace("AMZ-530", "AMZ-531")
        .replace("2025-01-01", "2099-01-01")
        .replace('"effective_to":null', '"effective_to":"2099-02-01T00:00:00Z"')
    )
    data = {"doc_id": "future-safe", "markdown": future}
    for route in ["preview", "publish"]:
        report = submit(integration, "policies/" + route, data)
        assert not report["affected_case_ids"]
        assert (
            next(r for r in report["cases"] if r["case_id"] == "CL-602")["reason"]
            == "不在生效时间窗"
        )
    assert (
        sql(
            "SELECT effective_from::date || '/' || effective_to::date"
            " FROM policy_clauses WHERE clause_id='AMZ-531'"
        )
        == "2099-01-01/2099-02-01"
    )
    assert (
        integration.get("/api/cases/CL-602").json()["revision"]["revision_id"]
        == original["revision_id"]
    )
    changed = dict(data, markdown=future.replace("2099-02-01", "2099-03-01"))
    assert integration.post("/api/policies/publish", json=changed).status_code == 422
    data = {"doc_id": "safe-t-30", "markdown": safe}
    for route in ["preview", "publish"]:
        assert submit(integration, "policies/" + route, data)["affected_case_ids"] == ["CL-602"]
    revision = original
    for _ in range(100):
        revision = integration.get("/api/cases/CL-602").json()["revision"]
        if revision["rev_number"] == 2:
            break
        time.sleep(0.15)
    assert revision["applied_clauses"] == ["AMZ-530"]
    assert {"field": "clause_id", "before": "AMZ-503", "after": "AMZ-530"} in revision[
        "diff_from_prev"
    ]


def test_chargeback_keeps_original_receipt(integration: httpx.Client) -> None:
    url = "/api/cases/CL-1002"
    dossier = integration.get(url).json()
    if dossier["case"]["status"] == "open":
        investigate(integration, "CL-1002")
        dossier = integration.get(url).json()
    rev = dossier["revision"]["revision_id"]
    command = {"decision": "approve", "expected_revision_id": rev}
    if dossier["case"]["status"] == "review":
        assert integration.post(url + "/approval", json=command).is_success
    for _ in range(100):
        dossier = integration.get(url).json()
        if dossier["case"]["status"] == "executed":
            break
        time.sleep(0.15)
    receipts = [a["receipt_json"] for a in dossier["actions"] if a["tool_name"] == "refund"]
    assert len(receipts) == 1 and receipts[0]["receipt_id"]
    updated = submit(integration, "cases/CL-1002/external-events", {"kind": "chargeback"})
    assert updated["external_freeze_flag"] and updated["case"]["status"] == "executed"
    assert updated["case"]["hold_reason"] == "chargeback"
    assert updated["case"]["dispute_state"] == "chargeback"
    assert updated["case"]["fulfillment_state"] == "fulfilled"
    assert receipts[0] in [a["receipt_json"] for a in updated["actions"]]
    assert integration.post(url + "/approval", json=command).status_code == 409
