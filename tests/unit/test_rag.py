import json

import pytest

from backend.ai.rag import ingest, retriever, store
from backend.config import reset_settings_cache


@pytest.fixture()
def rag_env(monkeypatch, tmp_path):
    monkeypatch.setenv("CHROMA_DIR", str(tmp_path / "chroma").replace("\\", "/"))
    monkeypatch.setenv("EMBEDDER", "hash")
    monkeypatch.setenv("SOP_DIR", "knowledge/sops")
    reset_settings_cache()
    store.reset_caches()
    yield tmp_path
    store.reset_caches()
    monkeypatch.undo()
    reset_settings_cache()


def test_chunk_ids_are_stable_and_sectioned():
    text = open("knowledge/sops/restricted_zone_escalation.md", encoding="utf-8").read()
    chunks = ingest.chunk_document(text)
    assert [c["id"] for c in chunks] == ["SOP-ZONE-01#1.1", "SOP-ZONE-01#1.2", "SOP-ZONE-01#1.3", "SOP-ZONE-01#1.4"]
    assert all(",RESTRICTED_ZONE_INTRUSION," in c["rule_types"] for c in chunks)


def test_ingest_is_idempotent(rag_env):
    n1 = ingest.ingest_sops()
    c1 = store.get_collection("sops").count()
    n2 = ingest.ingest_sops()
    c2 = store.get_collection("sops").count()
    assert n1 == n2 > 0 and c1 == c2 == n1


EVAL = [
    ("RESTRICTED_ZONE_INTRUSION", "Person #3 entered Restricted Zone A and remained for 1.2s (5 consecutive frames).", {"SOP-ZONE-01"}),
    ("RESTRICTED_ZONE_INTRUSION", "Person entered restricted zone at night outside authorised hours", {"SOP-ZONE-01", "SOP-ACCESS-01"}),
    ("RESTRICTED_ZONE_INTRUSION", "cleaning staff in zone at 18:30", {"SOP-ACCESS-01"}),
    ("UNATTENDED_OBJECT", "Unattended backpack #7 detected for 9.2s (nearest person 400px away)", {"SOP-BAG-01"}),
    ("UNATTENDED_OBJECT", "suitcase alone in walkway no person in scene", {"SOP-BAG-01"}),
    ("UNATTENDED_OBJECT", "bag looks like lost property in low risk area", {"SOP-BAG-01"}),
    ("LOITERING_DETECTED", "Person #5 remained in the monitored scene for 25.0s (threshold: 10s).", {"SOP-LOITER-01"}),
    ("LOITERING_DETECTED", "person waiting in queue at reception during shift change", {"SOP-LOITER-01", "SOP-ACCESS-01"}),
]


def test_retrieval_recall_at_3(rag_env):
    hits = 0
    for rule, summary, expected in EVAL:
        alert = {"id": 1, "rule_type": rule, "summary": summary, "created_at": "2026-12-08T18:30:00Z"}
        docs = {c.doc_id for c in retriever.retrieve(alert, k=3)}
        if docs & expected:
            hits += 1
    assert hits / len(EVAL) >= 0.9


def test_rule_type_filter_excludes_other_sops(rag_env):
    alert = {"id": 1, "rule_type": "UNATTENDED_OBJECT", "summary": "restricted zone intrusion backpack"}
    docs = {c.doc_id for c in retriever.retrieve(alert, k=6)}
    assert "SOP-ZONE-01" not in docs and "SOP-LOITER-01" not in docs


def test_empty_store_returns_empty_list(rag_env, monkeypatch, tmp_path):
    empty = tmp_path / "empty_sops"
    empty.mkdir()
    monkeypatch.setenv("SOP_DIR", str(empty))
    reset_settings_cache()
    assert retriever.retrieve({"id": 1, "rule_type": "LOITERING_DETECTED", "summary": "x"}) == []


def test_review_history_is_retrievable_and_redacted(rag_env):
    alert = {"id": 42, "rule_type": "LOITERING_DETECTED", "camera_source": "Webcam 0", "summary": "person loitering"}
    ingest.add_review_history(
        alert, {}, {"decision": "DISAPPROVED", "note": "regular courier, call me bob@example.com"}
    )
    res = retriever.retrieve({"id": 43, "rule_type": "LOITERING_DETECTED", "summary": "person loitering courier"})
    hist = [c for c in res if c.doc_id == "history"]
    assert hist and "bob@example.com" not in hist[0].snippet and "DISAPPROVED" in hist[0].snippet


def _alert_payload(a):
    from backend.schemas import AlertResponse

    return AlertResponse.model_validate(a).model_dump(mode="json")


def test_hallucinated_citations_are_dropped(ai_client, app_module, make_alert, fake_gateway):
    from tests.conftest import wait_for

    def handler(task, messages):
        if task == "vision":
            return json.dumps({"scene_description": "x", "false_alarm_likelihood": 0.1})
        return json.dumps(
            {
                "risk_level": "HIGH", "risk_score": 0.9, "recommendation": "ESCALATE",
                "rationale": "r", "drafted_manager_note": "n",
                "cited_sections": ["SOP-ZONE-01#1.2", "FAKE-DOC#9.9"],
            }
        )

    fake_gateway.handler = handler
    a = make_alert(severity="HIGH", summary="Person #1 entered Restricted Zone A and remained for 2s")
    app_module._threadsafe_event_dispatch("NEW_ALERT", _alert_payload(a))
    body = wait_for(lambda: ai_client.get(f"/api/ai/triage/{a.id}").json() if ai_client.get(f"/api/ai/triage/{a.id}").status_code == 200 else None, timeout=20)
    assert body is not None
    refs = {f"{c['doc_id']}#{c['section']}" for c in body["sop_citations"]}
    assert "FAKE-DOC#9.9" not in refs
    assert "SOP-ZONE-01#1.2" in refs


def test_triage_works_with_empty_knowledge_base(ai_client, app_module, make_alert, monkeypatch, tmp_path):
    from tests.conftest import wait_for

    empty = tmp_path / "none"
    empty.mkdir()
    monkeypatch.setenv("SOP_DIR", str(empty))
    reset_settings_cache()
    a = make_alert()
    app_module._threadsafe_event_dispatch("NEW_ALERT", _alert_payload(a))
    body = wait_for(lambda: ai_client.get(f"/api/ai/triage/{a.id}").json() if ai_client.get(f"/api/ai/triage/{a.id}").status_code == 200 else None, timeout=20)
    assert body is not None and body["sop_citations"] == []


def test_rag_endpoints(ai_client):
    assert ai_client.post("/api/ai/rag/reindex").json()["chunks_indexed"] >= 12
    r = ai_client.get("/api/ai/rag/search", params={"q": "intruder at night", "rule_type": "RESTRICTED_ZONE_INTRUSION"})
    assert r.status_code == 200 and len(r.json()) >= 1
