import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from backend import observability
from tests.conftest import wait_for


@pytest.fixture()
def spans():
    exporter = InMemorySpanExporter()
    observability.configure(exporter=exporter)
    yield exporter
    observability.shutdown()


def _payload(alert):
    from backend.schemas import AlertResponse

    return AlertResponse.model_validate(alert).model_dump(mode="json")


def test_setup_is_noop_when_disabled(app_module):
    observability.shutdown()
    assert observability.setup(app_module.app) is False
    assert observability._provider is None


def test_triage_produces_one_correlated_trace(spans, ai_client, app_module, make_alert):
    a = make_alert(severity="HIGH")
    app_module._threadsafe_event_dispatch("NEW_ALERT", _payload(a))

    def have_root():
        return [s for s in spans.get_finished_spans() if s.name == "alert.triage"]

    roots = wait_for(have_root, timeout=20)
    assert roots, [s.name for s in spans.get_finished_spans()]
    root = roots[0]
    assert root.attributes["alert.id"] == a.id
    assert root.attributes["alert.rule_type"] == a.rule_type
    assert root.attributes["alert.severity"] == "HIGH"

    names = {s.name for s in spans.get_finished_spans() if s.context.trace_id == root.context.trace_id}
    for expected in (
        "alert.triage",
        "graph.load_image",
        "graph.risk_score",
        "graph.persist_and_notify",
        "graph.await_review",
        "gateway.complete",
        "rag.retrieve",
    ):
        assert expected in names, (expected, names)


def test_no_images_or_secrets_in_span_attributes(spans, ai_client, app_module, make_alert):
    a = make_alert()
    app_module._threadsafe_event_dispatch("NEW_ALERT", _payload(a))
    assert wait_for(lambda: [s for s in spans.get_finished_spans() if s.name == "alert.triage"], timeout=20)
    for s in spans.get_finished_spans():
        for k, v in (s.attributes or {}).items():
            text = str(v)
            assert "base64" not in text and "data:image" not in text, (s.name, k)
            assert len(text) < 1000, (s.name, k)
