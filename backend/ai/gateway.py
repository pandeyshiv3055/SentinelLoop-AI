"""Multi-model LLM gateway: ordered routing, fallback, retries, budget, structured output.

The gateway NEVER raises to callers; failures are returned in GatewayResult.error.
LiteLLM is imported lazily so the app works without it when AI is disabled.
"""
import asyncio
import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Type

from pydantic import BaseModel, ValidationError

from backend.ai.schemas import GatewayResult
from backend.config import Settings, get_settings
from backend.observability import traced_gateway

logger = logging.getLogger("guardvision.gateway")

# (model, messages, timeout) -> {"text","prompt_tokens","completion_tokens","cost_usd"}
CompletionFn = Callable[[str, List[dict], float], Awaitable[Dict[str, Any]]]


class BudgetExceeded(Exception):
    pass


def provider_available(model: str, settings: Settings) -> bool:
    m = model.lower()
    if m.startswith("ollama/"):
        return True
    if settings.GATEWAY_FAKE:
        return True
    if not settings.REMOTE_VLM_ALLOWED:
        return False
    if m.startswith("gemini/"):
        return bool(settings.GEMINI_API_KEY)
    if m.startswith(("openai/", "gpt")):
        return bool(settings.OPENAI_API_KEY)
    return False


def extract_json(text: str) -> Optional[dict]:
    if not text:
        return None
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", cleaned, re.S)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            obj = json.loads(cleaned[start : end + 1])
            return obj if isinstance(obj, dict) else None
        except Exception:
            return None
    return None


async def _litellm_completion(model: str, messages: List[dict], timeout: float) -> Dict[str, Any]:
    import litellm  # lazy

    settings = get_settings()
    kwargs: Dict[str, Any] = {"model": model, "messages": messages, "timeout": timeout, "temperature": 0.1}
    if model.startswith("ollama/"):
        kwargs["api_base"] = settings.OLLAMA_BASE_URL
    elif model.startswith("gemini/") and settings.GEMINI_API_KEY:
        kwargs["api_key"] = settings.GEMINI_API_KEY
    elif model.startswith(("openai/", "gpt")) and settings.OPENAI_API_KEY:
        kwargs["api_key"] = settings.OPENAI_API_KEY
    resp = await litellm.acompletion(**kwargs)
    text = resp.choices[0].message.content or ""
    usage = getattr(resp, "usage", None)
    try:
        cost = float(litellm.completion_cost(completion_response=resp) or 0.0)
    except Exception:
        cost = 0.0
    return {
        "text": text,
        "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
        "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
        "cost_usd": cost,
    }


def _is_transient(exc: Exception) -> bool:
    code = getattr(exc, "status_code", None)
    if code is None:
        return isinstance(exc, (asyncio.TimeoutError, ConnectionError))
    return code == 429 or 500 <= int(code) < 600


class LLMGateway:
    def __init__(
        self,
        settings: Optional[Settings] = None,
        completion_fn: Optional[CompletionFn] = None,
        backoff_sec: float = 0.5,
        record_calls: bool = True,
    ):
        self._settings = settings
        self._completion_fn = completion_fn or _litellm_completion
        self.backoff_sec = backoff_sec
        self.record_calls = record_calls
        self.stats = {"calls": 0, "fallbacks": 0, "failures": 0, "last_latency_ms": 0.0}

    @property
    def settings(self) -> Settings:
        return self._settings or get_settings()

    def models_for(self, task: str) -> List[str]:
        models = self.settings.vision_models if task == "vision" else self.settings.text_models
        return [m for m in models if provider_available(m, self.settings)]

    def providers_status(self) -> dict:
        s = self.settings
        return {
            "vision": [{"model": m, "available": provider_available(m, s)} for m in s.vision_models],
            "text": [{"model": m, "available": provider_available(m, s)} for m in s.text_models],
            "stats": dict(self.stats),
        }

    def _spent_today(self) -> float:
        try:
            from sqlalchemy import func

            from backend.database import SessionLocal
            from backend.models import GatewayCall

            start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
            db = SessionLocal()
            try:
                total = db.query(func.coalesce(func.sum(GatewayCall.cost_usd), 0.0)).filter(
                    GatewayCall.created_at >= start
                ).scalar()
                return float(total or 0.0)
            finally:
                db.close()
        except Exception:
            return 0.0

    def _record(self, task: str, alert_id: Optional[int], res: GatewayResult) -> None:
        if not self.record_calls:
            return
        try:
            from backend.database import SessionLocal
            from backend.models import GatewayCall

            db = SessionLocal()
            try:
                db.add(
                    GatewayCall(
                        alert_id=alert_id,
                        task=task,
                        model=res.model_used,
                        success=res.error is None,
                        fallback_used=res.fallback_used,
                        latency_ms=res.latency_ms,
                        prompt_tokens=res.prompt_tokens,
                        completion_tokens=res.completion_tokens,
                        cost_usd=res.cost_usd,
                    )
                )
                db.commit()
            finally:
                db.close()
        except Exception as exc:  # pragma: no cover
            logger.warning("Failed recording gateway call: %s", exc)

    async def _call_with_retry(self, model: str, messages: List[dict]) -> Dict[str, Any]:
        timeout = self.settings.LLM_TIMEOUT_SEC
        try:
            return await asyncio.wait_for(self._completion_fn(model, messages, timeout), timeout + 2)
        except Exception as exc:
            if not _is_transient(exc):
                raise
            await asyncio.sleep(self.backoff_sec)
            return await asyncio.wait_for(self._completion_fn(model, messages, timeout), timeout + 2)

    @traced_gateway
    async def complete(
        self,
        task: str,
        messages: List[dict],
        response_model: Optional[Type[BaseModel]] = None,
        alert_id: Optional[int] = None,
    ) -> GatewayResult:
        start = time.monotonic()
        if self._spent_today() >= self.settings.LLM_MAX_COST_USD_PER_DAY:
            res = GatewayResult(error="budget_exceeded")
            self._record(task, alert_id, res)
            return res

        models = self.models_for(task)
        if not models:
            return GatewayResult(error="no_provider_available")

        last_error = "unknown"
        for idx, model in enumerate(models):
            msgs = list(messages)
            for attempt in range(2 if response_model else 1):
                try:
                    out = await self._call_with_retry(model, msgs)
                except Exception as exc:
                    last_error = f"{model}: {type(exc).__name__}: {str(exc)[:200]}"
                    logger.warning("Gateway model failed (%s)", last_error)
                    break
                text = out.get("text", "") or ""
                parsed = None
                if response_model is not None:
                    raw = extract_json(text)
                    try:
                        parsed = response_model.model_validate(raw).model_dump() if raw is not None else None
                    except ValidationError:
                        parsed = None
                    if parsed is None:
                        last_error = f"{model}: invalid_json"
                        msgs = msgs + [{"role": "user", "content": "Return valid JSON only, matching the schema."}]
                        continue
                latency = (time.monotonic() - start) * 1000.0
                res = GatewayResult(
                    text=text,
                    parsed=parsed,
                    model_used=model,
                    fallback_used=idx > 0,
                    latency_ms=latency,
                    prompt_tokens=int(out.get("prompt_tokens", 0) or 0),
                    completion_tokens=int(out.get("completion_tokens", 0) or 0),
                    cost_usd=float(out.get("cost_usd", 0.0) or 0.0),
                )
                self.stats["calls"] += 1
                self.stats["fallbacks"] += 1 if res.fallback_used else 0
                self.stats["last_latency_ms"] = latency
                self._record(task, alert_id, res)
                return res

        res = GatewayResult(error=last_error, latency_ms=(time.monotonic() - start) * 1000.0)
        self.stats["failures"] += 1
        self._record(task, alert_id, res)
        return res


class FakeGateway(LLMGateway):
    """Deterministic gateway for tests / E2E (GATEWAY_FAKE=1). No network."""

    def __init__(self, handler: Optional[Callable[[str, List[dict]], str]] = None, delay: float = 0.0):
        super().__init__(record_calls=False)
        self.handler = handler or self._default_handler
        self.delay = delay
        self.calls: List[dict] = []

    @staticmethod
    def _default_handler(task: str, messages: List[dict]) -> str:
        blob = json.dumps(messages, default=str)
        if task == "vision":
            return json.dumps(
                {
                    "scene_description": "A person is visible near a restricted area.",
                    "is_person_authorized_likely": False,
                    "object_correctly_identified": True,
                    "false_alarm_likelihood": 0.2,
                }
            )
        high = "severity=HIGH" in blob
        return json.dumps(
            {
                "risk_level": "HIGH" if high else "MEDIUM",
                "risk_score": 0.85 if high else 0.5,
                "recommendation": "ESCALATE" if high else "NEEDS_REVIEW",
                "rationale": "Deterministic fake triage.",
                "drafted_manager_note": "Verified on snapshot; fake gateway note.",
                "cited_sections": [],
            }
        )

    def models_for(self, task: str) -> List[str]:
        return ["fake/model"]

    @traced_gateway
    async def complete(self, task, messages, response_model=None, alert_id=None) -> GatewayResult:
        self.calls.append({"task": task, "messages": messages, "alert_id": alert_id})
        if self.delay:
            await asyncio.sleep(self.delay)
        text = self.handler(task, messages)
        parsed = None
        if response_model is not None:
            raw = extract_json(text)
            try:
                parsed = response_model.model_validate(raw).model_dump() if raw is not None else None
            except ValidationError:
                parsed = None
            if parsed is None:
                return GatewayResult(error="fake: invalid_json", text=text)
        return GatewayResult(text=text, parsed=parsed, model_used="fake/model", latency_ms=1.0)


_gateway: Optional[LLMGateway] = None


def get_gateway() -> LLMGateway:
    global _gateway
    if _gateway is None:
        _gateway = FakeGateway() if get_settings().GATEWAY_FAKE else LLMGateway()
    return _gateway


def set_gateway(gw: Optional[LLMGateway]) -> None:
    global _gateway
    _gateway = gw
