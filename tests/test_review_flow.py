import json
import time
from uuid import uuid4

import httpx
import pytest

from claimledger.storage.precedents import DEMO_NOTE
from tests.test_fulfillment import approval, fixture_case, sql

pytestmark = pytest.mark.m4


def run(client: httpx.Client, case_id: str) -> dict:
    response = client.post(f"/api/cases/{case_id}/runs")
    assert response.status_code == 200, response.text
    assert "proposal" in response.json(), response.text
    return response.json()


def test_policy_publication_blocks_stale_review_and_recomputes_incrementally(
    integration: httpx.Client,
) -> None:
    base = run(integration, "CL-1001")
    billing = run(integration, "CL-1002")
    report = integration.post("/api/policies/publish", json={})
    assert report.status_code == 200, report.text
    publication = report.json()
    assert publication["policy_epoch"] == 2
    assert publication["affected_case_ids"] == ["CL-1001"]
    assert publication["skipped_cases"] >= 1
    assert "C-102" in publication["impact"]["overrides"]

    stale = approval(integration, "CL-1001", base["revision_id"])
    assert stale.status_code == 409
    assert stale.json()["detail"]["latest"]["case"]["status"] in {
        "stale",
        "investigating",
        "review",
    }
    deadline = time.monotonic() + 15
    revision = base
    while time.monotonic() < deadline:
        revision = integration.get("/api/cases/CL-1001").json()["revision"]
        if revision["revision_id"] != base["revision_id"]:
            break
        time.sleep(0.2)
    assert revision["trigger_type"] == "policy_change"
    assert revision["proposal"]["refund_cents"] == 6900
    assert revision["proposal"]["compensation_cents"] == 0
    assert {
        "field": "refund_cents",
        "before": 6400,
        "after": 6900,
    } in revision["diff_from_prev"]
    duplicate = integration.post("/api/policies/publish", json={})
    assert duplicate.json() == publication
    current = integration.get("/api/cases/CL-1002").json()["revision"]
    assert current["revision_id"] == billing["revision_id"]
    assert approval(integration, "CL-1002", billing["revision_id"]).status_code == 200


def test_approved_distillation_recall_revoke_and_holdout_isolation(
    integration: httpx.Client,
) -> None:
    origin = run(integration, "CL-1006")
    approved = approval(
        integration,
        "CL-1006",
        origin["revision_id"],
        decision="override",
        refund_cents=11000,
        note=DEMO_NOTE,
        remember_precedent=True,
    )
    assert approved.status_code == 200, approved.text
    source_revision = approved.json()["revision"]["revision_id"]
    deadline = time.monotonic() + 15
    cards = []
    while time.monotonic() < deadline:
        cards = integration.get("/api/precedents").json()
        if cards:
            break
        time.sleep(0.2)
    assert len(cards) == 1
    card = cards[0]
    assert card["source_revision_id"] == source_revision

    holdout, holdout_revision, _ = fixture_case()
    sql(f"""
        UPDATE dispute_cases SET evaluation_split = 'holdout' WHERE case_id = '{holdout}';
        INSERT INTO precedent_memories (
            precedent_id, source_case_id, source_revision_id, scenario_summary,
            ruling_principle, scope_json, embedding
        ) SELECT '{uuid4()}', '{holdout}', '{holdout_revision}', 'Hidden held-out evidence',
            'Hidden held-out outcome', scope_json, embedding
        FROM precedent_memories WHERE precedent_id = '{card["precedent_id"]}';
    """)
    result = run(integration, "CL-1007")
    assert result["proposal"]["refund_cents"] == 11000
    assert [item["source_case_id"] for item in result["used_precedents"]] == ["CL-1006"]
    sql(
        "UPDATE orders SET items_json=jsonb_set(items_json,'{0,currency}','\"GBP\"',true)"
        " WHERE order_id='ORDER-1007'"
    )
    try:
        assert not run(integration, "CL-1007")["used_precedents"]
    finally:
        sql("UPDATE orders SET items_json=items_json #- '{0,currency}' WHERE order_id='ORDER-1007'")
    exported = integration.get("/api/precedents/export")
    assert exported.status_code == 200
    documents = [json.loads(line) for line in exported.text.splitlines()]
    assert any(item["source_revision_id"] == source_revision for item in documents)
    assert all(item["source_case_id"] != holdout for item in documents)
    revoked = integration.post(f"/api/precedents/{card['precedent_id']}/revoke")
    assert revoked.json() == {"revoked": True}
    again = run(integration, "CL-1007")
    assert again["used_precedents"] == []
    assert again["proposal"]["refund_cents"] == 11000
