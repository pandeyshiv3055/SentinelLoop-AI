def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "service": "GuardVision AI"}


def test_rules_defaults(client):
    r = client.get("/api/rules")
    assert r.status_code == 200
    body = r.json()
    assert body["loiter_seconds"] == 10.0
    assert body["unattended_seconds"] == 8.0
    assert body["unattended_distance_px"] == 180.0
    assert body["zone_consecutive_frames"] == 5
    assert body["cooldown_seconds"] == 20.0
    assert len(body["restricted_zone"]) == 4


def test_list_alerts_invalid_status(client):
    assert client.get("/api/alerts?status=BAD").status_code == 400


def test_list_alerts_filter(client, make_alert):
    make_alert(status="PENDING")
    make_alert(status="APPROVED")
    assert len(client.get("/api/alerts?status=ALL").json()) == 2
    pending = client.get("/api/alerts?status=PENDING").json()
    assert len(pending) == 1 and pending[0]["status"] == "PENDING"


def test_alert_response_shape(client, make_alert):
    make_alert()
    item = client.get("/api/alerts").json()[0]
    assert set(item.keys()) == {
        "id", "rule_type", "severity", "camera_source", "tracker_id", "confidence",
        "summary", "thumbnail_url", "clip_url", "status", "manager_note",
        "created_at", "reviewed_at",
    }


def test_review_unknown_alert_404(client):
    r = client.post("/api/alerts/9999/review", json={"decision": "APPROVED"})
    assert r.status_code == 404


def test_review_invalid_decision_422(client, make_alert):
    a = make_alert()
    r = client.post(f"/api/alerts/{a.id}/review", json={"decision": "MAYBE"})
    assert r.status_code == 422


def test_review_approved_persists(client, make_alert):
    a = make_alert()
    r = client.post(f"/api/alerts/{a.id}/review", json={"decision": "APPROVED", "manager_note": "  real  "})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "APPROVED"
    assert body["manager_note"] == "real"
    assert body["reviewed_at"] is not None


def test_upload_rejects_txt(client):
    r = client.post("/api/stream/upload", files={"file": ("x.txt", b"hello", "text/plain")})
    assert r.status_code == 400


def test_stream_start_missing_file_400(client):
    r = client.post("/api/stream/start", json={"source": "no_such_file.mp4", "loiter_seconds": 10})
    assert r.status_code == 400


def test_stream_status_idle(client):
    r = client.get("/api/stream/status")
    assert r.status_code == 200
    assert r.json()["running"] is False
