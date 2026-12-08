import os
import sys
import tempfile

# Must be set BEFORE importing anything from `backend`.
_TMP_DIR = tempfile.mkdtemp(prefix="guardvision_tests_")
_DB_PATH = os.path.join(_TMP_DIR, "test.db").replace("\\", "/")
os.environ["DATABASE_URL"] = f"sqlite:///{_DB_PATH}"
os.environ.setdefault("AI_ENABLED", "false")
os.environ.setdefault("OTEL_ENABLED", "false")
os.environ.setdefault("YOLO_CONFIG_DIR", os.path.join(_TMP_DIR, "ultralytics"))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest  # noqa: E402


@pytest.fixture(scope="session")
def app_module():
    import backend.main as main

    return main


@pytest.fixture()
def client(app_module):
    from fastapi.testclient import TestClient

    with TestClient(app_module.app) as c:
        yield c


@pytest.fixture()
def db_session():
    from backend.database import SessionLocal

    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def _clean_tables(app_module):
    from backend.database import SessionLocal
    from backend.models import AiAuditLog, AiTriage, Alert, GatewayCall, RuleChangeRequest, RuleConfig, WorkflowRun

    db = SessionLocal()
    try:
        db.query(Alert).delete()
        db.query(AiTriage).delete()
        db.query(AiAuditLog).delete()
        db.query(WorkflowRun).delete()
        db.query(GatewayCall).delete()
        db.query(RuleChangeRequest).delete()
        cfg = db.query(RuleConfig).first()
        if cfg is not None:
            cfg.loiter_seconds = 10.0
            cfg.unattended_seconds = 8.0
            cfg.zone_consecutive_frames = 5
        db.commit()
    finally:
        db.close()
    yield


@pytest.fixture()
def fake_gateway():
    from backend.ai.gateway import FakeGateway, set_gateway

    gw = FakeGateway()
    set_gateway(gw)
    yield gw
    set_gateway(None)


@pytest.fixture()
def ai_client(app_module, fake_gateway, monkeypatch, tmp_path):
    """TestClient with AI enabled, FakeGateway, temp LangGraph DB, temp outbox."""
    from fastapi.testclient import TestClient

    from backend.config import reset_settings_cache
    from backend.database import SessionLocal
    from backend.models import AiAuditLog, AiTriage

    monkeypatch.setenv("AI_ENABLED", "true")
    monkeypatch.setenv("LANGGRAPH_DB", str(tmp_path / "lg.db").replace("\\", "/"))
    monkeypatch.setenv("OUTBOX_DIR", str(tmp_path / "outbox").replace("\\", "/"))
    monkeypatch.setenv("CHROMA_DIR", str(tmp_path / "chroma").replace("\\", "/"))
    monkeypatch.setenv("EMBEDDER", "hash")
    reset_settings_cache()
    db = SessionLocal()
    db.query(AiTriage).delete()
    db.query(AiAuditLog).delete()
    db.commit()
    db.close()
    with TestClient(app_module.app) as c:
        yield c
    monkeypatch.delenv("AI_ENABLED", raising=False)
    reset_settings_cache()


def wait_for(predicate, timeout=8.0, interval=0.05):
    import time

    end = time.time() + timeout
    while time.time() < end:
        val = predicate()
        if val:
            return val
        time.sleep(interval)
    return None


@pytest.fixture()
def make_alert(db_session):
    from backend.models import Alert

    def _make(**overrides):
        data = dict(
            rule_type="RESTRICTED_ZONE_INTRUSION",
            severity="HIGH",
            camera_source="Webcam 0",
            tracker_id=1,
            confidence=0.9,
            summary="Person #1 entered Restricted Zone A.",
            thumbnail_url="/storage/clips/alert_1.jpg",
            clip_url=None,
            status="PENDING",
        )
        data.update(overrides)
        alert = Alert(**data)
        db_session.add(alert)
        db_session.commit()
        db_session.refresh(alert)
        return alert

    return _make
