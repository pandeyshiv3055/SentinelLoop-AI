import json
import os
import zipfile

import pytest
import yaml

from backend.ai.workflows import actions, engine
from tests.conftest import wait_for


def _payload(alert):
    from backend.schemas import AlertResponse

    return AlertResponse.model_validate(alert).model_dump(mode="json")


@pytest.fixture(autouse=True)
def _reset_playbook():
    engine.reset_active()
    yield
    engine.reset_active()


@pytest.fixture()
def outbox(tmp_path):
    return str(tmp_path / "outbox")


def _runs(client, alert_id):
    return client.get("/api/workflows/runs", params={"alert_id": alert_id}).json()


def _approve_flow(ai_client, app_module, alert, decision="APPROVED", note="real"):
    app_module._threadsafe_event_dispatch("NEW_ALERT", _payload(alert))
    assert wait_for(lambda: ai_client.get(f"/api/ai/triage/{alert.id}").status_code == 200, timeout=20)
    r = ai_client.post(f"/api/alerts/{alert.id}/review", json={"decision": decision, "manager_note": note})
    assert r.status_code == 200
    runs = wait_for(lambda: [x for x in _runs(ai_client, alert.id) if x["status"] != "RUNNING"], timeout=20)
    assert runs, "workflow run not recorded"
    return runs[0]


def _run_dir(outbox, run):
    return os.path.join(outbox, f"run_{run['id']}")


# ---------------------------------------------------------------- loading
def test_both_shipped_playbooks_load(client):
    items = {p["name"]: p for p in client.get("/api/workflows/playbooks").json()}
    assert items["security_ops"]["valid"] and items["warehouse_safety"]["valid"]


def test_invalid_playbooks_are_rejected_with_clear_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "PLAYBOOK_DIR", str(tmp_path))

    def write(name, data):
        (tmp_path / f"{name}.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")

    write("bad_action", {"name": "bad_action", "workflows": [{"on": "alert_approved", "steps": [{"id": "a", "action": "nope"}]}]})
    write("bad_trigger", {"name": "bad_trigger", "workflows": [{"on": "whenever", "steps": []}]})
    write("dup", {"name": "dup", "workflows": [{"on": "alert_approved", "steps": [
        {"id": "a", "action": "ehs_log"}, {"id": "a", "action": "ehs_log"}]}]})
    with pytest.raises(engine.PlaybookError, match="unknown action"):
        engine.load_playbook("bad_action")
    with pytest.raises(engine.PlaybookError, match="unknown trigger"):
        engine.load_playbook("bad_trigger")
    with pytest.raises(engine.PlaybookError, match="duplicate step id"):
        engine.load_playbook("dup")
    with pytest.raises(engine.PlaybookError):
        engine.load_playbook("../etc/passwd")


def test_set_active_rejects_unknown_playbook(client):
    assert client.post("/api/workflows/active", json={"name": "nope"}).status_code == 422
    assert client.post("/api/workflows/active", json={"name": "warehouse_safety"}).json()["name"] == "warehouse_safety"
    assert client.get("/api/workflows/active").json()["name"] == "warehouse_safety"


# ---------------------------------------------------------------- execution
def test_approved_alert_runs_security_ops_in_dry_run(ai_client, app_module, make_alert, outbox):
    a = make_alert(severity="HIGH")
    run = _approve_flow(ai_client, app_module, a)
    assert run["playbook"] == "security_ops" and run["dry_run"] is True
    assert run["status"] == "SUCCESS", run
    d = _run_dir(outbox, run)
    for name in ("summarize.json", "notify.json", "ticket.json", "archive.json", f"evidence_alert_{a.id}.zip"):
        assert os.path.exists(os.path.join(d, name)), (name, os.listdir(d))
    ticket = json.load(open(os.path.join(d, "ticket.json")))
    assert ticket["project"] == "SEC" and ticket["issue_type"] == "Incident"


def test_switching_playbook_changes_outputs_without_code_change(ai_client, app_module, make_alert, outbox):
    ai_client.post("/api/workflows/active", json={"name": "warehouse_safety"})
    a = make_alert(severity="MEDIUM")
    run = _approve_flow(ai_client, app_module, a)
    assert run["playbook"] == "warehouse_safety" and run["status"] == "SUCCESS", run
    d = _run_dir(outbox, run)
    files = set(os.listdir(d))
    assert {"ehs.json", "ehs_email.json"} <= files
    assert "ticket.json" not in files and "notify.json" not in files
    assert os.path.exists(os.path.join(outbox, "ehs_log.jsonl"))


def test_disapproved_does_not_run_approval_steps(ai_client, app_module, make_alert, outbox):
    a = make_alert(severity="HIGH")
    run = _approve_flow(ai_client, app_module, a, decision="DISAPPROVED", note="false alarm")
    assert [s["id"] for s in run["steps"]] == ["false_alarm_log"]
    files = set(os.listdir(_run_dir(outbox, run)))
    assert "ticket.json" not in files and "notify.json" not in files
    assert os.path.exists(os.path.join(outbox, "false_alarms.jsonl"))


def test_severity_filter_skips_low_alerts(app_module, make_alert):
    a = make_alert(severity="LOW")
    assert engine.execute(_payload(a), None, {"decision": "APPROVED"}, "alert_approved") is None


def test_continue_on_error_marks_run_partial(ai_client, make_alert, monkeypatch):
    def boom(ctx, params):
        raise RuntimeError("slack down")

    monkeypatch.setitem(actions.ACTIONS, "slack_webhook", boom)
    a = make_alert(severity="HIGH")
    run = ai_client.post(f"/api/workflows/dry-run/{a.id}").json()
    by_id = {s["id"]: s for s in run["steps"]}
    assert run["status"] == "PARTIAL"
    assert by_id["notify"]["status"] == "FAILED" and by_id["notify"]["attempts"] == 3
    assert by_id["ticket"]["status"] == "SUCCESS"


def test_hard_failure_aborts_and_skips_remaining(ai_client, make_alert, monkeypatch):
    def boom(ctx, params):
        raise RuntimeError("disk full")

    monkeypatch.setitem(actions.ACTIONS, "evidence_pack", boom)
    a = make_alert(severity="HIGH")
    run = ai_client.post(f"/api/workflows/dry-run/{a.id}").json()
    by_id = {s["id"]: s for s in run["steps"]}
    assert run["status"] == "FAILED"
    assert by_id["evidence"]["status"] == "FAILED" and by_id["archive"]["status"] == "SKIPPED"


def test_evidence_pack_is_built_even_when_clip_not_ready(ai_client, make_alert, outbox):
    a = make_alert(severity="HIGH", clip_url=None)
    run = ai_client.post(f"/api/workflows/dry-run/{a.id}").json()
    zpath = os.path.join(_run_dir(outbox, run), f"evidence_alert_{a.id}.zip")
    with zipfile.ZipFile(zpath) as zf:
        names = set(zf.namelist())
        assert {"alert.json", "triage.json", "audit.json", "NOTE.txt"} <= names
        assert "clip not ready" in zf.read("NOTE.txt").decode()


def test_pii_is_redacted_in_workflow_payloads(ai_client, fake_gateway, make_alert, outbox):
    fake_gateway.handler = lambda task, msgs: ""  # force the template summary (contains the note)
    a = make_alert(severity="HIGH", manager_note="call bob@example.com", status="APPROVED")
    run = ai_client.post(f"/api/workflows/dry-run/{a.id}").json()
    d = _run_dir(outbox, run)
    blob = "".join(open(os.path.join(d, f), encoding="utf-8").read() for f in os.listdir(d) if f.endswith(".json"))
    assert "bob@example.com" not in blob and "[REDACTED]" in blob


def test_dry_run_endpoint_404_and_real_mode_requires_config(ai_client, make_alert, monkeypatch):
    assert ai_client.post("/api/workflows/dry-run/9999").status_code == 404
    # real (non dry-run) Slack without a webhook URL must fail cleanly, not crash
    a = make_alert(severity="HIGH")
    run = engine.execute(_payload(a), None, {"decision": "APPROVED", "note": ""}, "alert_approved", dry_run=False)
    by_id = {s["id"]: s for s in run["steps"]}
    assert by_id["notify"]["status"] == "FAILED" and "SLACK_WEBHOOK_URL" in by_id["notify"]["error"]
    assert run["status"] == "PARTIAL"
