"""Golden-dataset evals for the triage pipeline's *logic* (guardrails, degradation, schema).

These use a scripted FakeGateway, so they are deterministic and offline. The `live` test at the bottom
exercises a real provider and is skipped unless `pytest -m live` is used with credentials configured.
"""
import json
import os

import cv2
import numpy as np
import pytest

from tests.conftest import wait_for

with open(os.path.join(os.path.dirname(__file__), "fixtures", "golden_alerts.json"), encoding="utf-8") as fh:
    CASES = json.load(fh)


def _handler(case):
    def handler(task, messages):
        blob = json.dumps(messages)
        if task == "vision":
            return json.dumps(case["vision"])
        if "Triage this security alert" in blob:
            return case["llm_raw"] if "llm_raw" in case else json.dumps(
                {**case["llm"], "rationale": "r", "drafted_manager_note": "n", "cited_sections": []}
            )
        return "{}"

    return handler


@pytest.fixture()
def snapshot_dir():
    os.makedirs("storage/clips", exist_ok=True)
    created = []
    yield created
    for p in created:
        try:
            os.remove(p)
        except OSError:
            pass


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_golden_case(case, ai_client, app_module, fake_gateway, make_alert, snapshot_dir):
    from backend.schemas import AlertResponse

    fake_gateway.handler = _handler(case)
    name = f"_eval_{case['name']}.jpg"
    path = os.path.join("storage", "clips", name)
    cv2.imwrite(path, np.full((64, 64, 3), 128, dtype=np.uint8))
    snapshot_dir.append(path)

    a = make_alert(thumbnail_url=f"/storage/clips/{name}", **case["alert"])
    app_module._threadsafe_event_dispatch("NEW_ALERT", AlertResponse.model_validate(a).model_dump(mode="json"))
    body = wait_for(
        lambda: ai_client.get(f"/api/ai/triage/{a.id}").json()
        if ai_client.get(f"/api/ai/triage/{a.id}").status_code == 200
        else None,
        timeout=20,
    )
    assert body is not None, f"no triage for {case['name']}"
    exp = case["expected"]
    assert body["risk_level"] == exp["risk_level"], body
    assert body["recommendation"] == exp["recommendation"], body
    assert body["degraded"] is exp["degraded"], body
    assert body["requires_human"] is True
    assert 0.0 <= body["risk_score"] <= 1.0 and len(body["drafted_manager_note"]) <= 500


def test_golden_dataset_summary_agreement():
    """Meta check: dataset covers every rule type and both severities, plus degraded paths."""
    assert {c["alert"]["rule_type"] for c in CASES} == {
        "RESTRICTED_ZONE_INTRUSION", "UNATTENDED_OBJECT", "LOITERING_DETECTED"
    }
    assert {c["alert"]["severity"] for c in CASES} == {"HIGH", "MEDIUM"}
    assert sum(1 for c in CASES if c["expected"]["degraded"]) >= 2
    assert len(CASES) >= 10


@pytest.mark.live
async def test_live_gateway_returns_valid_triage_json():
    """Real provider smoke test (requires GEMINI_API_KEY/OPENAI_API_KEY or a running Ollama)."""
    from backend.ai import prompts
    from backend.ai.gateway import LLMGateway
    from backend.ai.schemas import LLMTriageOutput

    gw = LLMGateway(record_calls=False)
    case = CASES[0]
    text = prompts.TRIAGE_PROMPT.format(
        alert_id=1, rule_type=case["alert"]["rule_type"], severity=case["alert"]["severity"], camera="Webcam 0",
        created_at="2026-12-08T10:00:00Z", confidence=0.9, summary=case["alert"]["summary"], vision="none", policy="(none)",
    )
    res = await gw.complete(
        "text", [{"role": "system", "content": prompts.SYSTEM_GUARD}, {"role": "user", "content": text}], LLMTriageOutput
    )
    assert res.error is None, res.error
    assert res.parsed["recommendation"] in {"LIKELY_FALSE_ALARM", "NEEDS_REVIEW", "ESCALATE"}
