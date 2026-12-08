import asyncio
import json

import pytest

from backend import mcp_server
from backend.ai.tools import ALLOWED_TOOL_NAMES, TOOL_REGISTRY


@pytest.fixture()
def mcp_via_client(client):
    original = mcp_server._request_impl
    mcp_server._request_impl = lambda method, path, **kw: client.request(method, path, **kw)
    yield client
    mcp_server._request_impl = original


def _rule_cfg():
    from backend.database import SessionLocal
    from backend.models import RuleChangeRequest, RuleConfig

    db = SessionLocal()
    try:
        return db.query(RuleConfig).first().loiter_seconds
    finally:
        db.close()


@pytest.fixture(autouse=True)
def _reset_rules(app_module):
    from backend.database import SessionLocal
    from backend.models import RuleChangeRequest, RuleConfig

    db = SessionLocal()
    db.query(RuleChangeRequest).delete()
    cfg = db.query(RuleConfig).first()
    cfg.loiter_seconds = 10.0
    db.commit()
    db.close()
    yield


def test_mcp_tool_allow_list_is_enforced():
    tools = asyncio.run(mcp_server.mcp.list_tools())
    names = {t.name for t in tools}
    assert names == mcp_server.ALLOWED_TOOLS
    forbidden = ("approve", "disapprove", "stream", "start", "stop")
    assert not any(any(f in n for f in forbidden) for n in names)
    assert not any(n.startswith("review") for n in names)  # draft_review_note is allowed: it cannot decide


def test_copilot_registry_has_no_decision_or_stream_tools():
    assert ALLOWED_TOOL_NAMES == set(TOOL_REGISTRY)
    forbidden = ("approve", "disapprove", "stream", "start", "stop")
    assert not any(any(f in n for f in forbidden) for n in ALLOWED_TOOL_NAMES)
    assert not any(n.startswith("review") for n in ALLOWED_TOOL_NAMES)


def test_mcp_list_alerts_reads_seeded_alert(mcp_via_client, make_alert):
    a = make_alert()
    items = mcp_server.list_alerts("PENDING", 5)
    assert [i["id"] for i in items] == [a.id]
    both = mcp_server.get_alert_with_triage(a.id)
    assert both["alert"]["id"] == a.id and both["triage"] is None


def test_mcp_update_loiter_rule_only_proposes(mcp_via_client):
    out = mcp_server.update_loiter_rule(30, "shift change")
    assert out["status"] == "pending_approval" and out["field"] == "loiter_seconds"
    assert _rule_cfg() == 10.0
    assert mcp_via_client.get("/api/rules").json()["loiter_seconds"] == 10.0


def test_mcp_update_loiter_rule_validates_range(mcp_via_client):
    with pytest.raises(ValueError):
        mcp_server.update_loiter_rule(5000, "too high")


def test_mcp_call_tool_through_protocol_layer(mcp_via_client, make_alert):
    a = make_alert()
    result = asyncio.run(mcp_server.mcp.call_tool("list_alerts", {"status": "ALL", "limit": 3}))
    assert str(a.id) in json.dumps(result, default=str)


def test_mcp_draft_note_cannot_decide_and_redacts(mcp_via_client, make_alert):
    a = make_alert()
    out = mcp_server.draft_review_note(a.id, "courier, reach me at bob@example.com")
    assert "bob@example.com" not in out["note"]
    assert mcp_via_client.get("/api/alerts?status=PENDING").json()[0]["status"] == "PENDING"


def test_rule_change_approve_applies_and_requires_restart(client):
    created = client.post(
        "/api/governance/rule-changes", json={"field": "loiter_seconds", "new_value": 45, "reason": "shift"}
    ).json()
    assert created["status"] == "pending_approval"
    r = client.post(f"/api/governance/rule-changes/{created['id']}/approve")
    assert r.status_code == 200 and r.json()["restart_required"] is True
    assert _rule_cfg() == 45.0
    assert client.post(f"/api/governance/rule-changes/{created['id']}/approve").status_code == 409


def test_rule_change_viewer_cannot_approve(client):
    created = client.post("/api/governance/rule-changes", json={"field": "loiter_seconds", "new_value": 20}).json()
    r = client.post(f"/api/governance/rule-changes/{created['id']}/approve", headers={"X-Role": "viewer"})
    assert r.status_code == 403
    assert _rule_cfg() == 10.0


def test_rule_change_reject_and_invalid_field(client):
    created = client.post("/api/governance/rule-changes", json={"field": "cooldown_seconds", "new_value": 30}).json()
    r = client.post(f"/api/governance/rule-changes/{created['id']}/reject")
    assert r.json()["status"] == "REJECTED"
    assert client.post("/api/governance/rule-changes", json={"field": "bogus", "new_value": 1}).status_code == 422


def test_governance_summary_shape(client):
    body = client.get("/api/governance/summary").json()
    assert {"triage_count", "human_reviews", "ai_human_agreement_rate", "guardrail_overrides"} <= set(body)
