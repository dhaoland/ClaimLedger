import json
import os
import subprocess
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import pytest

from claimledger.evidence import content_hash
from claimledger.execution.actions import ActionPayload, hash_for

pytestmark = pytest.mark.m3


def compose(*args: str, stdin: str | None = None) -> str:
    return subprocess.run(
        ["docker", "compose", "-p", os.environ["CLAIMLEDGER_TEST_COMPOSE_PROJECT"], *args],
        input=stdin,
        encoding="utf-8",
        capture_output=True,
        check=True,
        timeout=45,
    ).stdout


def sql(statement: str) -> str:
    return compose(
        "exec",
        "-T",
        "db",
        "psql",
        "-qAt",
        "-v",
        "ON_ERROR_STOP=1",
        "-U",
        "claimledger",
        "-d",
        "claimledger",
        stdin=statement,
    ).strip()


@pytest.fixture
def integration() -> Iterator[httpx.Client]:
    url = os.getenv("CLAIMLEDGER_TEST_URL")
    project = os.getenv("CLAIMLEDGER_TEST_COMPOSE_PROJECT")
    if not url or not project:
        pytest.skip("Compose test URL and project are required")
    with httpx.Client(base_url=url, timeout=30) as client:
        yield client


def fixture_case(
    order_id: str | None = None, amount: int = 38500, coupon: int = 0
) -> tuple[str, str, str]:
    suffix = uuid4().hex[:10]
    case_id = "ZZ-TEST-" + suffix
    order_id = order_id or "O-TEST-" + suffix
    revision = str(uuid4())
    evidence = case_id + "-policy"
    original = "Operational evidence."
    proposal = json.dumps(
        {
            "refund_cents": amount,
            "compensation_cents": coupon,
            "rationale": "Verified.",
            "clause_id": "TEST-APPROVAL",
            "citation": {
                "evidence_id": evidence,
                "start": 0,
                "end": len(original),
                "quote": original,
            },
            "limits": {"paid_cents": 42000, "refunded_cents": 0, "policy_cap_cents": 42000},
        }
    )
    sql(f"""
        BEGIN;
        INSERT INTO orders (order_id, paid_cents, refunded_cents, seed_version)
        VALUES ('{order_id}', 42000, 0, 2) ON CONFLICT DO NOTHING;
        INSERT INTO policy_clauses (
            clause_id, doc_id, policy_epoch, status, specificity_tier, effective_from,
            parent_context, norm_content, refund_cap_cents, scope_json, seed_version
        ) VALUES (
            'TEST-APPROVAL', 'integration', 1, 'active', 1, '2025-01-01', '',
            '{original}', 42000, '{{"compensation_cents":3000}}', 2
        ) ON CONFLICT DO NOTHING;
        INSERT INTO dispute_cases (
            case_id, order_id, domain_type, title, customer_claim, requested_cents,
            status, seed_version
        ) VALUES ('{case_id}', '{order_id}', 'goods', 'Approval fixture', 'Valid claim', 42000,
            'review', 2);
        INSERT INTO evidence_items VALUES (
            '{evidence}', '{case_id}', 'POLICY', '{original}', '{content_hash(original)}', '{{}}', 2
        );
        INSERT INTO case_revisions (
            revision_id, case_id, rev_number, run_id, policy_epoch, trigger_type,
            evidence_ids, applied_clauses, proposal_json
        ) VALUES ('{revision}', '{case_id}', 1, '{uuid4()}', 1, 'investigation',
            '["{evidence}"]', '["TEST-APPROVAL"]', '{proposal}');
        UPDATE dispute_cases SET latest_revision_id = '{revision}' WHERE case_id = '{case_id}';
        COMMIT;
    """)
    return case_id, revision, order_id


def approval(client: httpx.Client, case_id: str, revision: str, **fields: object) -> httpx.Response:
    return client.post(
        f"/api/cases/{case_id}/approval",
        json={"decision": "approve", "expected_revision_id": revision, **fields},
    )


def wait_for(client: httpx.Client, case_id: str, status: str) -> dict:
    deadline = time.monotonic() + 15
    dossier = {}
    while time.monotonic() < deadline:
        dossier = client.get(f"/api/cases/{case_id}").json()
        if dossier["case"]["status"] == status:
            return dossier
        time.sleep(0.15)
    raise AssertionError(f"{case_id} did not reach {status}: {dossier}")


def test_two_sessions_compare_and_swap_the_same_revision(integration: httpx.Client) -> None:
    case_id, revision, _ = fixture_case()
    wrong = approval(integration, case_id, str(uuid4()))
    assert wrong.status_code == 409
    assert wrong.json()["detail"]["latest"]["revision"]["revision_id"] == revision
    with ThreadPoolExecutor(2) as threads:
        first = threads.submit(approval, integration, case_id, revision)
        second = threads.submit(approval, integration, case_id, revision)
    assert sorted([first.result().status_code, second.result().status_code]) == [200, 409]
    dossier = wait_for(integration, case_id, "executed")
    assert dossier["limits"]["refunded_cents"] == 38500
    assert len(dossier["actions"]) == 2


def test_freeze_override_limit_and_rejection(integration: httpx.Client) -> None:
    case_id, revision, _ = fixture_case()
    invalid = approval(
        integration,
        case_id,
        revision,
        decision="override",
        refund_cents=42001,
        note="Over limit",
    )
    assert invalid.status_code == 422
    assert (
        integration.post(
            f"/api/cases/{case_id}/external-events", json={"kind": "chargeback"}
        ).status_code
        == 200
    )
    conflict = approval(integration, case_id, revision)
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "case_frozen"
    assert not conflict.json()["detail"]["latest"]["actions"]

    case_id, revision, _ = fixture_case()
    denied = approval(integration, case_id, revision, decision="reject", note="Escalated")
    assert denied.status_code == 200
    assert denied.json()["case"]["status"] == "rejected"

    case_id, revision, _ = fixture_case()
    manual = approval(
        integration,
        case_id,
        revision,
        decision="override",
        refund_cents=36000,
        note="Verified floor",
    )
    assert manual.status_code == 200, manual.text
    snapshot = manual.json()["revision"]
    assert snapshot["trigger_type"] == "manual_override"
    assert snapshot["revision_id"] != revision
    assert snapshot["proposal"]["refund_cents"] == 36000
    assert snapshot["review_note"] == "Verified floor"
    assert wait_for(integration, case_id, "executed")["limits"]["refunded_cents"] == 36000


def test_competing_disputes_share_locked_order_balance(integration: httpx.Client) -> None:
    first, first_rev, order_id = fixture_case()
    second, second_rev, _ = fixture_case(order_id)
    compose("stop", "executor")
    try:
        assert approval(integration, first, first_rev).status_code == 200
        assert approval(integration, second, second_rev).status_code == 200
        with ThreadPoolExecutor(2) as threads:
            a = threads.submit(execute, first, "refund")
            b = threads.submit(execute, second, "refund")
        results = [a.result(), b.result()]
        assert [result.get("code") for result in results].count("order_balance_exhausted") == 1
        assert sql(f"SELECT refunded_cents FROM orders WHERE order_id = '{order_id}';") == "38500"
    finally:
        compose("start", "executor")


def execute(case: str, tool: str, wrong_hash: bool = False) -> dict:
    key, digest = sql(
        f"SELECT action_key || ' ' || payload_hash FROM action_executions "
        f"WHERE case_id = '{case}' AND tool_name = '{tool}';"
    ).split()
    if wrong_hash:
        digest = "0" * 64
    program = f"""
import asyncio, json, os
from claimledger.mcp.client import McpClient, ToolError
async def main():
    client = McpClient('http://127.0.0.1:8463/mcp', os.environ["FULFILLMENT_MCP_TOKEN"])
    try:
        result = await client.call({tool!r}, {{"action_key": {key!r}, "payload_hash": {digest!r}}})
    except ToolError:
        result = {{"tool_error": True}}
    print(json.dumps(result))
asyncio.run(main())
"""
    return json.loads(compose("exec", "-T", "mcp-write", "python", "-", stdin=program))


def test_posted_refund_reply_loss_and_coupon_timeout_survive_restart(
    integration: httpx.Client,
) -> None:
    case_id, revision, _ = fixture_case(coupon=3000)
    compose("stop", "executor")
    try:
        assert approval(integration, case_id, revision).status_code == 200
        assert execute(case_id, "refund") == {"tool_error": True}
        refund = execute(case_id, "refund")
        assert refund["status"] == "succeeded"
        assert refund["amount_cents"] == 38500
        assert execute(case_id, "refund", wrong_hash=True) == {"tool_error": True}
        assert execute(case_id, "issue_compensation") == {"tool_error": True}
        action = integration.get(f"/api/cases/{case_id}").json()["actions"]
        assert (
            next(item for item in action if item["tool_name"] == "issue_compensation")["status"]
            == "retry"
        )
        compose("restart", "mcp-write")
    finally:
        compose("start", "executor")
    dossier = wait_for(integration, case_id, "executed")
    receipts = {item["tool_name"]: item for item in dossier["actions"]}
    assert receipts["refund"]["attempts"] == 1
    assert receipts["refund"]["receipt_json"] == refund
    assert receipts["issue_compensation"]["attempts"] == 2
    assert receipts["issue_compensation"]["receipt_json"]["amount_cents"] == 3000
    assert dossier["limits"]["refunded_cents"] == 38500


def test_read_only_process_cannot_reach_or_invoke_write_tools(integration: httpx.Client) -> None:
    script = """
import asyncio, os, socket
from claimledger.mcp.client import McpClient, ToolError
assert 'FULFILLMENT_MCP_TOKEN' not in os.environ
try:
    socket.getaddrinfo('mcp-write', 8463)
except socket.gaierror:
    pass
else:
    raise AssertionError('write endpoint leaked into investigation network')
async def main():
    c = McpClient('http://127.0.0.1:8461/mcp')
    assert 'paid_cents' in await c.call('order_breakdown', {'order_id': 'ORDER-1001'})
    try:
        await c.call('refund', {'action_key': 'missing', 'payload_hash': 'missing'})
    except ToolError:
        pass
    else:
        raise AssertionError('read service accepted a write tool')
asyncio.run(main())
"""
    compose("exec", "-T", "mcp-read", "python", "-", stdin=script)
    assert (
        sql("""
        SELECT has_column_privilege('claimledger_app', 'orders', 'refunded_cents', 'UPDATE')
            OR has_table_privilege('claimledger_evidence', 'action_executions', 'INSERT');
    """)
        == "f"
    )


def test_action_hash_covers_a_cent_change() -> None:
    clean = ActionPayload(order_id="ORDER", amount_cents=100).model_dump(mode="json")
    altered = {**clean, "amount_cents": 101}
    assert hash_for("refund", clean) != hash_for("refund", altered)
