"""OpenTelemetry setup. Everything here is a no-op unless OTEL_ENABLED=true.

Rules: never put image bytes, prompts' raw images, or API keys into span attributes.
"""
import functools
import logging
from contextlib import contextmanager
from typing import Any, Callable, Optional

from opentelemetry import trace

from backend.config import get_settings

logger = logging.getLogger("guardvision.otel")

_provider = None  # our TracerProvider (when configured)
_instrumented = False
_EXCLUDED_URLS = "api/stream/feed,ws/notifications"


def get_tracer():
    if _provider is not None:
        return _provider.get_tracer("guardvision")
    return trace.get_tracer("guardvision")


def configure(exporter=None, endpoint: Optional[str] = None, set_global: bool = False):
    """Create the tracer provider. `exporter` may be injected (tests use InMemorySpanExporter)."""
    global _provider
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": "guardvision-ai"}))
    if exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    else:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    _provider = provider
    if set_global:
        trace.set_tracer_provider(provider)
    return provider


def shutdown() -> None:
    global _provider
    if _provider is not None:
        try:
            _provider.shutdown()
        except Exception:
            pass
    _provider = None


def setup(app, fps_provider: Optional[Callable[[], float]] = None) -> bool:
    """Production setup. Returns True if telemetry was enabled."""
    global _instrumented
    settings = get_settings()
    if not settings.OTEL_ENABLED:
        return False
    try:
        endpoint = settings.OTEL_EXPORTER_OTLP_ENDPOINT
        configure(endpoint=endpoint, set_global=True)
    except Exception as exc:
        logger.warning("OTel configure failed: %s", exc)
        return False
    if _instrumented:
        return True
    _instrumented = True
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app, excluded_urls=_EXCLUDED_URLS)
    except Exception as exc:
        logger.warning("FastAPI instrumentation unavailable: %s", exc)
    try:
        from openinference.instrumentation import TraceConfig
        from openinference.instrumentation.litellm import LiteLLMInstrumentor

        LiteLLMInstrumentor().instrument(
            tracer_provider=_provider, config=TraceConfig(hide_input_images=True)
        )
    except Exception as exc:
        logger.warning("LiteLLM instrumentation unavailable: %s", exc)
    try:
        from openinference.instrumentation import TraceConfig
        from openinference.instrumentation.langchain import LangChainInstrumentor

        LangChainInstrumentor().instrument(
            tracer_provider=_provider, config=TraceConfig(hide_input_images=True)
        )
    except Exception as exc:
        logger.warning("LangChain/LangGraph instrumentation unavailable: %s", exc)
    if fps_provider is not None:
        try:
            from opentelemetry import metrics
            from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
            from opentelemetry.metrics import Observation
            from opentelemetry.sdk.metrics import MeterProvider
            from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader

            m_endpoint = endpoint.replace("/v1/traces", "/v1/metrics")
            reader = PeriodicExportingMetricReader(OTLPMetricExporter(endpoint=m_endpoint), export_interval_millis=5000)
            meter = MeterProvider(metric_readers=[reader]).get_meter("guardvision")
            meter.create_observable_gauge(
                "guardvision.stream.fps",
                callbacks=[lambda _opts: [Observation(float(fps_provider() or 0.0))]],
            )
        except Exception as exc:
            logger.warning("FPS gauge unavailable: %s", exc)
    return True


@contextmanager
def span(name: str, **attrs: Any):
    with get_tracer().start_as_current_span(name) as sp:
        for k, v in attrs.items():
            if v is not None:
                sp.set_attribute(k, v if isinstance(v, (str, bool, int, float)) else str(v))
        yield sp


def traced_node(name: str):
    """Wrap a LangGraph async node in a child span; adds alert.id when state has it."""

    def deco(fn):
        @functools.wraps(fn)
        async def wrapper(state, *args, **kwargs):
            alert = (state or {}).get("alert") or {}
            result = (state or {}).get("result") or {}
            alert_id = alert.get("id", result.get("alert_id"))
            with span(name, **{"alert.id": alert_id}):
                return await fn(state, *args, **kwargs)

        return wrapper

    return deco


def traced_gateway(fn):
    """Wrap gateway.complete in a `gateway.complete` span with safe attributes only."""

    @functools.wraps(fn)
    async def wrapper(self, task, messages, response_model=None, alert_id=None):
        with span("gateway.complete", task=task, **{"alert.id": alert_id}) as sp:
            res = await fn(self, task, messages, response_model, alert_id)
            sp.set_attribute("gateway.model", res.model_used or "")
            sp.set_attribute("gateway.fallback_used", bool(res.fallback_used))
            sp.set_attribute("gateway.prompt_tokens", int(res.prompt_tokens))
            sp.set_attribute("gateway.completion_tokens", int(res.completion_tokens))
            sp.set_attribute("gateway.cost_usd", float(res.cost_usd))
            sp.set_attribute("gateway.error", res.error or "")
            return res

    return wrapper
