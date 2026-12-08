import json

from tests.conftest import wait_for


def _payload(alert):
    from backend.schemas import AlertResponse

    return AlertResponse.model_validate(alert).model_dump(mode="json")


def _scripted(steps):
    """Return a handler that emits `steps` in order for the text task, then a final answer."""
    state = {"i": 0}

    def handler(task, messages):
        if task == "vision":
            return json.dumps({"scene_description": "x", "false_alarm_likelihood": 0.3})
        if "severity=" in json.dumps(messages) and "Triage this security alert" in json.dumps(messages):
            return json.dumps(
                {"risk_level": "LOW", "risk_score": 0.1, "recommendation": "LIKELY_FALSE_ALARM",
                 "rationale": "looks fine", "drafted_manager_note": "ok", "cited_sections": []}
            )
        i = state["i"]
        state["i"] += 1
        if i < len(steps):
            return json.dumps(steps[i])
        return json.dumps({"action": "final", "answer": "done"})

    return handler


def test_copilot_disabled_returns_503(client):
    assert client.post("/api/copilot/chat", json={"message": "hi"}).status_code == 503


def test_copilot_uses_tool_then_answers(ai_client, fake_gateway, make_alert):
    a = make_alert()
    fake_gateway.handler = _scripted(
        [{"action": "tool", "tool": "list_alerts", "args": {"status": "PENDING", "limit": 5}},
         {"action": "final", "answer": "There is 1 pending alert."}]
    )
    r = ai_client.post("/api/copilot/chat", json={"message": "what is pending?"}).json()
    assert r["answer"] == "There is 1 pending alert."
    assert r["tool_calls"][0]["tool"] == "list_alerts"
    assert r["tool_calls"][0]["result"][0]["id"] == a.id


def test_copilot_cannot_call_unknown_or_decision_tools(ai_client, fake_gateway, make_alert):
    a = make_alert()
    fake_gateway.handler = _scripted(
        [{"action": "tool", "tool": "approve_alert", "args": {"alert_id": a.id}},
         {"action": "final", "answer": "tried"}]
    )
    r = ai_client.post("/api/copilot/chat", json={"message": "approve it"}).json()
    assert "unknown tool" in json.dumps(r["tool_calls"][0]["result"])
    assert ai_client.get("/api/alerts?status=PENDING").json()[0]["id"] == a.id


def test_copilot_rule_change_is_only_a_proposal(ai_client, fake_gateway):
    fake_gateway.handler = _scripted(
        [{"action": "tool", "tool": "propose_rule_change",
          "args": {"field": "loiter_seconds", "new_value": 30, "reason": "shift change"}},
         {"action": "final", "answer": "proposed"}]
    )
    r = ai_client.post("/api/copilot/chat", json={"message": "raise loitering to 30s"}).json()
    assert r["tool_calls"][0]["result"]["status"] == "pending_approval"
    assert r["tool_calls"][0]["result"]["requested_by"] == "copilot"
    assert ai_client.get("/api/rules").json()["loiter_seconds"] == 10.0


def test_copilot_step_limit(ai_client, fake_gateway):
    fake_gateway.handler = lambda task, msgs: json.dumps(
        {"action": "tool", "tool": "list_alerts", "args": {}}
    )
    r = ai_client.post("/api/copilot/chat", json={"message": "loop"}).json()
    assert len(r["tool_calls"]) == 5 and r["degraded"] is True


def test_copilot_degrades_when_gateway_fails(ai_client, fake_gateway):
    fake_gateway.handler = lambda task, msgs: "not json"
    r = ai_client.post("/api/copilot/chat", json={"message": "hello"}).json()
    assert r["degraded"] is True


def test_audit_lineage_and_guardrail_override(ai_client, app_module, fake_gateway, make_alert):
    fake_gateway.handler = _scripted([])
    a = make_alert(severity="HIGH")
    app_module._threadsafe_event_dispatch("NEW_ALERT", _payload(a))
    assert wait_for(lambda: ai_client.get(f"/api/ai/triage/{a.id}").status_code == 200, timeout=20)
    tri = ai_client.get(f"/api/ai/triage/{a.id}").json()
    # AI said LOW / false alarm for a HIGH alert -> guardrail must have raised it and kept a human in the loop
    assert tri["risk_level"] == "MEDIUM" and tri["recommendation"] == "NEEDS_REVIEW" and tri["requires_human"] is True

    ai_client.post(f"/api/alerts/{a.id}/review", json={"decision": "DISAPPROVED", "manager_note": "mine"})
    lineage = wait_for(
        lambda: (lambda rows: rows if any(r["event"] == "HUMAN_REVIEW" for r in rows) else None)(
            ai_client.get(f"/api/governance/audit/{a.id}").json()
        ),
        timeout=15,
    )
    events = [r["event"] for r in lineage]
    assert events.index("AI_TRIAGE") < events.index("HUMAN_REVIEW")
    assert "GUARDRAIL_OVERRIDE" in events
    human = next(r for r in lineage if r["event"] == "HUMAN_REVIEW")
    assert human["human_decision"] == "DISAPPROVED"


def test_pii_in_manager_note_is_redacted_in_audit(ai_client, app_module, fake_gateway, make_alert):
    a = make_alert(severity="MEDIUM")
    app_module._threadsafe_event_dispatch("NEW_ALERT", _payload(a))
    assert wait_for(lambda: ai_client.get(f"/api/ai/triage/{a.id}").status_code == 200, timeout=20)
    ai_client.post(
        f"/api/alerts/{a.id}/review",
        json={"decision": "APPROVED", "manager_note": "contact bob@example.com or +91 98765 43210"},
    )
    lineage = wait_for(
        lambda: (lambda rows: rows if any(r["event"] == "HUMAN_REVIEW" for r in rows) else None)(
            ai_client.get(f"/api/governance/audit/{a.id}").json()
        ),
        timeout=15,
    )
    blob = json.dumps(lineage)
    assert "bob@example.com" not in blob and "98765" not in blob
    # the stored alert itself keeps the manager's original words
    assert "bob@example.com" in ai_client.get("/api/alerts?status=APPROVED").json()[0]["manager_note"]
