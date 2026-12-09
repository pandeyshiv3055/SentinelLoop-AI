"""API & pipeline integration tests for /api/zones CRUD + live detector reload, rule toggles,
bulk-dismiss noise cleanup, Copilot rule filtering, 5-frame temporal LangGraph triage,
high-priority weapon/fighting playbook routing, and /api/ai/ops error_detail reporting."""
import numpy as np

from backend.clip_recorder import KeyframeSet, keyframe_store
from tests.conftest import wait_for


def test_zones_crud_validation_source_fallback_and_live_detector_reload(client, app_module):
    # 1. Default seeded fallback zone is returned for any unconfigured source
    initial = client.get("/api/zones?source_key=webcam:0").json()
    assert len(initial) == 1
    assert initial[0]["source_key"] == "default"
    assert initial[0]["zone_type"] == "RESTRICTED_POLYGON"

    # 2. Validation rejects out-of-range coordinates and <2 points for TRIPWIRE or <3 for polygons
    bad_coords = client.post(
        "/api/zones",
        json={
            "source_key": "webcam:0",
            "name": "Bad",
            "zone_type": "TRIPWIRE",
            "points": [[-0.1, 0.5], [1.2, 0.5]],
        },
    )
    assert bad_coords.status_code == 422

    bad_poly = client.post(
        "/api/zones",
        json={
            "source_key": "webcam:0",
            "name": "TooFew",
            "zone_type": "ASSET_ZONE",
            "points": [[0.1, 0.1], [0.5, 0.5]],
        },
    )
    assert bad_poly.status_code == 422

    # 3. Create a TRIPWIRE for webcam:0 and verify live reload in VideoMonitorService
    app_module.monitor_service._source = "0"
    created = client.post(
        "/api/zones",
        json={
            "source_key": "webcam:0",
            "name": "Main Entry Gate",
            "zone_type": "TRIPWIRE",
            "points": [[0.2, 0.5], [0.8, 0.5]],
            "meta": {"in_side": "left"},
            "schedule_mode": "AFTER_HOURS",
            "active_hours": {"start": "18:00", "end": "08:00"},
        },
    )
    assert created.status_code == 201, created.text
    zone = created.json()
    assert zone["source_key"] == "webcam:0"
    assert zone["meta"]["in_side"] == "left" and zone["meta"]["entry_direction"] == "IN"

    # Live detector must immediately hold the new webcam:0 zone without restarting the stream
    live_defs = app_module.monitor_service.get_zone_defs()
    assert any(z["id"] == zone["id"] and z["name"] == "Main Entry Gate" for z in live_defs)

    # Another unconfigured source (e.g. file:lobby.mp4) still falls back to "default"
    other = client.get("/api/zones?source_key=file:lobby.mp4").json()
    assert len(other) == 1 and other[0]["source_key"] == "default"

    # 4. PUT updates zone schedule & points and reloads live
    updated = client.put(
        f"/api/zones/{zone['id']}",
        json={"name": "North Gate", "schedule_mode": "ALWAYS", "points": [[0.15, 0.4], [0.85, 0.4]]},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "North Gate" and updated.json()["schedule_mode"] == "ALWAYS"
    assert any(z["name"] == "North Gate" for z in app_module.monitor_service.get_zone_defs())

    # 5. DELETE removes zone and reloads live back to default fallback
    deleted = client.delete(f"/api/zones/{zone['id']}")
    assert deleted.status_code == 200 and deleted.json()["deleted"] == zone["id"]
    after = client.get("/api/zones?source_key=webcam:0").json()
    assert len(after) == 1 and after[0]["source_key"] == "default"


def test_rule_toggles_persist_and_suppress_disabled_rule_live(client, app_module):
    rules = client.get("/api/rules").json()
    assert set(rules["enabled_rules"]) == {
        "RESTRICTED_ZONE_INTRUSION",
        "UNATTENDED_OBJECT",
        "LOITERING_DETECTED",
        "UNAUTHORIZED_GATE_ENTRY",
        "WEAPON_DETECTED",
        "THEFT_DETECTED",
        "FIGHTING_DETECTED",
    }
    assert all(rules["enabled_rules"].values())

    res = client.put("/api/rules/toggles", json={"enabled_rules": {"WEAPON_DETECTED": False}})
    assert res.status_code == 200
    assert res.json()["enabled_rules"]["WEAPON_DETECTED"] is False
    assert app_module.monitor_service.rule_enabled("WEAPON_DETECTED") is False

    # Disabled rule must not persist an alert even when _maybe_trigger_alert is called
    frame = np.zeros((32, 32, 3), dtype=np.uint8)
    aid = app_module.monitor_service._maybe_trigger_alert(
        rule_type="WEAPON_DETECTED",
        severity="HIGH",
        tracker_id=9,
        confidence=0.91,
        summary="Person #9 holding knife",
        now_ts=500.0,
        annotated_frame=frame,
    )
    assert aid is None
    assert client.get("/api/alerts").json() == []


def test_bulk_dismiss_archives_only_pending_alerts_and_filters_by_rule(client, make_alert):
    a1 = make_alert(rule_type="WEAPON_DETECTED", status="PENDING")
    a2 = make_alert(rule_type="THEFT_DETECTED", status="PENDING")
    a3 = make_alert(rule_type="FIGHTING_DETECTED", status="APPROVED")

    # Dismiss only WEAPON_DETECTED pending alerts first
    r1 = client.post("/api/alerts/bulk-dismiss", json={"rule_type": "WEAPON_DETECTED"})
    assert r1.status_code == 200 and r1.json()["alert_ids"] == [a1.id]

    # Dismiss remaining PENDING alerts; APPROVED alert a3 must remain untouched
    r2 = client.post("/api/alerts/bulk-dismiss", json={"manager_note": "Shift cleanup"})
    assert r2.status_code == 200 and r2.json()["alert_ids"] == [a2.id]

    assert client.get("/api/alerts?status=PENDING").json() == []
    approved = client.get("/api/alerts?status=APPROVED").json()
    assert [x["id"] for x in approved] == [a3.id]

    # Rule filter on GET /api/alerts works for behavioral rules
    filtered = client.get("/api/alerts?status=ALL&rule_type=WEAPON_DETECTED,THEFT_DETECTED").json()
    assert {x["id"] for x in filtered} == {a1.id, a2.id}


def test_copilot_tools_filter_and_summarize_behavioral_rules(make_alert):
    from backend.ai.tools import list_alerts, summarize_alerts

    make_alert(rule_type="WEAPON_DETECTED", summary="Knife held near gate")
    make_alert(rule_type="THEFT_DETECTED", summary="Laptop removed from counter")
    make_alert(rule_type="UNAUTHORIZED_GATE_ENTRY", summary="Gate crossed IN after hours")
    make_alert(rule_type="LOITERING_DETECTED", severity="MEDIUM", summary="Person waiting")

    wt = list_alerts(status="ALL", rule_type="weapon or theft", since="today")
    assert {a["rule_type"] for a in wt} == {"WEAPON_DETECTED", "THEFT_DETECTED"}

    gate_summary = summarize_alerts(rule_type="UNAUTHORIZED_GATE_ENTRY", since="today")
    assert gate_summary["total"] == 1
    assert gate_summary["by_rule"]["UNAUTHORIZED_GATE_ENTRY"]["PENDING"] == 1


def test_temporal_5_frame_triage_hitl_pause_and_weapon_playbook_escalation(
    ai_client, app_module, make_alert, fake_gateway
):
    from backend.schemas import AlertResponse

    alert = make_alert(
        rule_type="WEAPON_DETECTED",
        severity="HIGH",
        summary="Person #4 appears to be holding a knife (28px from wrist, 3 consecutive inspections).",
    )

    # Pre-populate a complete 5-frame KeyframeSet so load_image builds the face-blurred 5-frame grid immediately
    t0 = 200.0
    mk = lambda c: np.full((180, 320, 3), c, dtype=np.uint8)
    kf = KeyframeSet(
        alert_id=alert.id,
        t0=t0,
        trigger_bgr=mk(120),
        pre=[(t0 - 3.0, mk(60)), (t0 - 1.5, mk(90))],
    )
    kf.offer(t0 + 1.5, mk(150))
    kf.offer(t0 + 3.0, mk(180))
    keyframe_store.register(kf)

    payload = AlertResponse.model_validate(alert).model_dump(mode="json")
    payload["metadata"] = {"weapon_class": "knife", "wrist_proximity_px": 28.0, "tracker_id": 4}
    app_module._threadsafe_event_dispatch("NEW_ALERT", payload)

    triage = wait_for(
        lambda: ai_client.get(f"/api/ai/triage/{alert.id}").json()
        if ai_client.get(f"/api/ai/triage/{alert.id}").status_code == 200
        else None,
        timeout=15,
    )
    assert triage is not None
    assert triage["behavioral_intent"] == "weapon_or_sharp_object_held"
    assert triage["vision_frames"] == 5
    assert "Frames 1-2" in triage["temporal_progression"]
    assert triage["requires_human"] is True

    # Invariant 3: Alert MUST remain PENDING at await_review until human reviews
    assert ai_client.get("/api/alerts?status=PENDING").json()[0]["id"] == alert.id

    # Human approves -> triggers high-priority weapon route in security_ops.yaml (escalate + export_evidence_zip)
    rv = ai_client.post(
        f"/api/alerts/{alert.id}/review",
        json={"decision": "APPROVED", "manager_note": "Confirmed knife on 5-frame sequence; dispatching security."},
    )
    assert rv.status_code == 200

    def finished_run():
        rows = ai_client.get(f"/api/workflows/runs?alert_id={alert.id}").json()
        return rows[0] if rows and rows[0]["status"] != "RUNNING" else None

    run = wait_for(finished_run, timeout=15)
    assert run is not None and run["status"] in {"SUCCESS", "PARTIAL"}
    step_actions = {s["id"]: s["action"] for s in run["steps"]}
    assert step_actions.get("escalate") == "slack_webhook"
    assert step_actions.get("evidence_zip") == "export_evidence_zip"


def test_ai_ops_exposes_gateway_error_detail(ai_client, db_session):
    from backend.models import GatewayCall

    db_session.add(
        GatewayCall(
            alert_id=1,
            task="vision",
            model="gemini/gemini-2.5-flash",
            success=False,
            fallback_used=False,
            latency_ms=412.0,
            error_detail="gemini/gemini-2.5-flash: RateLimitError: quota exceeded",
        )
    )
    db_session.commit()

    ops = ai_client.get("/api/ai/ops").json()
    assert "gemini/gemini-2.5-flash" in ops["routing"]["vision_models"]
    assert any("quota exceeded" in (c.get("error_detail") or "") for c in ops["recent_calls"])
