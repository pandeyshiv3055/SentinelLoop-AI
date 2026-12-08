import asyncio

import pytest

from backend.ai.gateway import LLMGateway, extract_json
from backend.ai.schemas import LLMTriageOutput
from backend.config import Settings

GOOD = '{"risk_level":"LOW","risk_score":0.2,"recommendation":"NEEDS_REVIEW","rationale":"r","drafted_manager_note":"n","cited_sections":[]}'


def settings(**kw):
    base = dict(
        GEMINI_API_KEY="k",
        LLM_TEXT_MODELS="gemini/primary,ollama/secondary",
        LLM_VISION_MODELS="gemini/primary,ollama/secondary",
        LLM_TIMEOUT_SEC=5,
        LLM_MAX_COST_USD_PER_DAY=2.0,
        GATEWAY_FAKE=False,
        REMOTE_VLM_ALLOWED=True,
    )
    base.update(kw)
    return Settings(**base)


def make_gateway(fn, **kw):
    return LLMGateway(settings=settings(**kw), completion_fn=fn, backoff_sec=0, record_calls=False)


def test_extract_json_handles_fences_and_noise():
    assert extract_json('```json\n{"a":1}\n```') == {"a": 1}
    assert extract_json('here you go {"a": 2} thanks') == {"a": 2}
    assert extract_json("nope") is None


async def test_fallback_to_secondary_model():
    calls = []

    async def fn(model, messages, timeout):
        calls.append(model)
        if model == "gemini/primary":
            raise RuntimeError("boom")
        return {"text": GOOD, "prompt_tokens": 3, "completion_tokens": 4, "cost_usd": 0.0}

    res = await make_gateway(fn).complete("text", [{"role": "user", "content": "x"}], LLMTriageOutput)
    assert res.error is None
    assert res.model_used == "ollama/secondary" and res.fallback_used is True
    assert calls == ["gemini/primary", "ollama/secondary"]
    assert res.parsed["risk_level"] == "LOW"


async def test_invalid_json_retries_same_model_then_succeeds():
    seen = {"n": 0}

    async def fn(model, messages, timeout):
        seen["n"] += 1
        return {"text": "not json" if seen["n"] == 1 else GOOD}

    res = await make_gateway(fn).complete("text", [{"role": "user", "content": "x"}], LLMTriageOutput)
    assert res.error is None and res.model_used == "gemini/primary" and res.fallback_used is False
    assert seen["n"] == 2


async def test_all_models_fail_returns_error_not_exception():
    async def fn(model, messages, timeout):
        return {"text": "garbage"}

    res = await make_gateway(fn).complete("text", [{"role": "user", "content": "x"}], LLMTriageOutput)
    assert res.error is not None and res.parsed is None


async def test_no_provider_available_without_keys():
    async def fn(model, messages, timeout):
        return {"text": GOOD}

    gw = make_gateway(fn, GEMINI_API_KEY=None, LLM_TEXT_MODELS="gemini/primary")
    res = await gw.complete("text", [], LLMTriageOutput)
    assert res.error == "no_provider_available"


async def test_remote_not_allowed_uses_only_ollama():
    used = []

    async def fn(model, messages, timeout):
        used.append(model)
        return {"text": GOOD}

    res = await make_gateway(fn, REMOTE_VLM_ALLOWED=False).complete("text", [], LLMTriageOutput)
    assert used == ["ollama/secondary"] and res.error is None


async def test_transient_error_is_retried_once():
    state = {"n": 0}

    class Transient(Exception):
        status_code = 429

    async def fn(model, messages, timeout):
        state["n"] += 1
        if state["n"] == 1:
            raise Transient("slow down")
        return {"text": GOOD}

    res = await make_gateway(fn).complete("text", [], LLMTriageOutput)
    assert res.error is None and res.model_used == "gemini/primary" and state["n"] == 2


async def test_budget_exceeded_short_circuits(app_module):
    from backend.database import SessionLocal
    from backend.models import GatewayCall

    db = SessionLocal()
    db.add(GatewayCall(task="text", model="m", cost_usd=5.0))
    db.commit()
    called = {"n": 0}

    async def fn(model, messages, timeout):
        called["n"] += 1
        return {"text": GOOD}

    try:
        res = await make_gateway(fn).complete("text", [], LLMTriageOutput)
        assert res.error == "budget_exceeded" and called["n"] == 0
    finally:
        db.query(GatewayCall).delete()
        db.commit()
        db.close()
