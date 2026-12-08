import statistics
import time

import pytest

pytestmark = pytest.mark.slow


def _payload(alert):
    from backend.schemas import AlertResponse

    return AlertResponse.model_validate(alert).model_dump(mode="json")


def test_ai_latency_does_not_block_dispatch_or_api(ai_client, app_module, make_alert, fake_gateway):
    """20 concurrent alerts with a 2s gateway must not slow dispatch or the API (so not the detector loop)."""
    fake_gateway.delay = 2.0
    alerts = [make_alert(tracker_id=i) for i in range(20)]

    dispatch_ms = []
    for a in alerts:
        t0 = time.perf_counter()
        app_module._threadsafe_event_dispatch("NEW_ALERT", _payload(a))
        dispatch_ms.append((time.perf_counter() - t0) * 1000)

    health_ms = []
    deadline = time.time() + 3.0
    while time.time() < deadline:  # AI jobs are running in the background right now
        t0 = time.perf_counter()
        assert ai_client.get("/api/health").status_code == 200
        health_ms.append((time.perf_counter() - t0) * 1000)
        time.sleep(0.05)

    p95 = lambda xs: sorted(xs)[int(0.95 * (len(xs) - 1))]
    assert p95(dispatch_ms) < 100, dispatch_ms
    assert p95(health_ms) < 100, statistics.median(health_ms)
