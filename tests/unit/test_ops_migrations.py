from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine, inspect

from backend.ai.storage.adapter import LocalStorage, S3Storage


def _seed_reviews(make_alert, n, disapproved, rule="LOITERING_DETECTED", camera="Webcam 0"):
    now = datetime.now(timezone.utc)
    for i in range(n):
        make_alert(
            rule_type=rule,
            severity="MEDIUM",
            camera_source=camera,
            status="DISAPPROVED" if i < disapproved else "APPROVED",
            reviewed_at=now - timedelta(minutes=i),
        )


# ---------------------------------------------------------------- drift
def test_drift_flags_high_false_positive_rate_and_proposes_without_applying(client, make_alert):
    _seed_reviews(make_alert, 10, 10)
    body = client.get("/api/ops/drift").json()
    g = next(x for x in body["groups"] if x["rule_type"] == "LOITERING_DETECTED")
    assert g["flagged"] is True and g["false_positive_rate"] == 1.0
    assert g["recommendation"] == {"field": "loiter_seconds", "current": 10.0, "suggested": 15.0}

    created = client.post("/api/ops/drift/propose").json()["created"]
    assert len(created) == 1 and created[0]["field"] == "loiter_seconds" and created[0]["requested_by"] == "ops-drift"
    assert client.get("/api/rules").json()["loiter_seconds"] == 10.0  # human approval still required
    assert client.post("/api/ops/drift/propose").json()["created"] == []  # de-duplicated while pending


def test_drift_not_flagged_with_too_few_reviews_or_low_rate(client, make_alert):
    _seed_reviews(make_alert, 9, 9, camera="Cam A")
    _seed_reviews(make_alert, 10, 5, camera="Cam B")
    groups = {g["camera_source"]: g for g in client.get("/api/ops/drift").json()["groups"]}
    assert groups["Cam A"]["flagged"] is False
    assert groups["Cam B"]["flagged"] is False and groups["Cam B"]["false_positive_rate"] == 0.5


def test_drift_uses_only_latest_window(client, make_alert):
    _seed_reviews(make_alert, 20, 0)  # newest 20 are all approved...
    now = datetime.now(timezone.utc)
    for i in range(30):  # ...older 30 were false alarms
        make_alert(rule_type="LOITERING_DETECTED", camera_source="Webcam 0", status="DISAPPROVED",
                   reviewed_at=now - timedelta(days=2, minutes=i))
    g = client.get("/api/ops/drift").json()["groups"][0]
    assert g["reviewed"] == 20 and g["false_positives"] == 0


# ---------------------------------------------------------------- telemetry
def test_telemetry_math(client, db_session):
    from backend.models import GatewayCall

    rows = [
        dict(alert_id=1, latency_ms=100, cost_usd=0.1, success=True, fallback_used=False),
        dict(alert_id=1, latency_ms=200, cost_usd=0.1, success=True, fallback_used=True),
        dict(alert_id=2, latency_ms=300, cost_usd=0.1, success=True, fallback_used=False),
        dict(alert_id=2, latency_ms=0, cost_usd=0.1, success=False, fallback_used=False),
    ]
    for r in rows:
        db_session.add(GatewayCall(task="text", model="m", **r))
    db_session.commit()
    t = client.get("/api/ops/telemetry").json()
    assert t["calls_today"] == 4 and t["failed_calls"] == 1
    assert t["cost_today_usd"] == pytest.approx(0.4)
    assert t["cost_per_alert_usd"] == pytest.approx(0.2)
    assert t["fallback_rate"] == 0.25
    assert t["latency_p50_ms"] == 200.0 and t["latency_p95_ms"] == 300.0


# ---------------------------------------------------------------- storage adapter
def test_local_storage_is_a_noop_returning_served_url(tmp_path):
    import os

    os.makedirs("storage/clips", exist_ok=True)
    path = os.path.abspath("storage/clips/_adapter_test.txt")
    open(path, "w").write("x")
    try:
        assert LocalStorage().put(path, "k") == "/storage/clips/_adapter_test.txt"
    finally:
        os.remove(path)


def test_s3_storage_uploads_with_injected_client():
    client = MagicMock()
    client.generate_presigned_url.return_value = "https://signed"
    s3 = S3Storage(client=client, bucket="bkt")
    assert s3.put("/tmp/a.mp4", "evidence/a.mp4") == "s3://bkt/evidence/a.mp4"
    client.upload_file.assert_called_once_with("/tmp/a.mp4", "bkt", "evidence/a.mp4")
    assert s3.signed_url("evidence/a.mp4") == "https://signed"


def test_s3_storage_requires_bucket(monkeypatch):
    from backend.config import reset_settings_cache

    monkeypatch.delenv("S3_BUCKET", raising=False)
    reset_settings_cache()
    with pytest.raises(ValueError):
        S3Storage(client=MagicMock())


# ---------------------------------------------------------------- alembic
def _schema(url):
    insp = inspect(create_engine(url))
    return {t: sorted(c["name"] for c in insp.get_columns(t)) for t in insp.get_table_names() if t != "alembic_version"}


def test_alembic_upgrade_head_matches_create_all(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config

    from backend.database import Base

    migrated = f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}"
    created = f"sqlite:///{(tmp_path / 'created.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", migrated)
    command.upgrade(Config("alembic.ini"), "head")
    Base.metadata.create_all(create_engine(created))
    assert _schema(migrated) == _schema(created)
