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
    from backend.models import Alert

    db = SessionLocal()
    try:
        db.query(Alert).delete()
        db.commit()
    finally:
        db.close()
    yield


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
