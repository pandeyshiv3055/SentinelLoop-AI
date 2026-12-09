"""GuardVision MCP server (separate process).

Run:  .venv\\Scripts\\python.exe -m backend.mcp_server            (stdio)
      .venv\\Scripts\\python.exe -m backend.mcp_server --http     (streamable HTTP)

It talks to the *running backend over HTTP* (GUARDVISION_API); it never opens SQLite directly.
SAFETY: no tool may approve/disapprove alerts or start/stop streams. Rule changes are proposals.
"""
import json
import os
import sys
from typing import Any, Callable, Optional

import httpx
from mcp.server.fastmcp import FastMCP

ALLOWED_TOOLS = {
    "list_alerts",
    "get_alert_with_triage",
    "search_sops",
    "update_loiter_rule",
    "draft_review_note",
}

mcp = FastMCP("guardvision")


def _default_request(method: str, path: str, **kwargs) -> httpx.Response:
    base = os.getenv("GUARDVISION_API", "http://localhost:8000")
    with httpx.Client(base_url=base, timeout=20.0) as client:
        return client.request(method, path, **kwargs)


# Overridable in tests (e.g. route through a Starlette TestClient).
_request_impl: Callable[..., Any] = _default_request


def _call(method: str, path: str, **kwargs) -> Any:
    resp = _request_impl(method, path, **kwargs)
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail", resp.text)
        except Exception:
            detail = resp.text
        raise ValueError(f"Backend error {resp.status_code}: {detail}")
    return resp.json()


# ---- resources ------------------------------------------------------------
@mcp.resource("guardvision://alerts/pending")
def pending_alerts() -> str:
    return json.dumps(_call("GET", "/api/alerts", params={"status": "PENDING"}))


@mcp.resource("guardvision://rules")
def rules() -> str:
    return json.dumps(_call("GET", "/api/rules"))


@mcp.resource("guardvision://stream/status")
def stream_status() -> str:
    return json.dumps(_call("GET", "/api/stream/status"))


@mcp.resource("guardvision://alert/{alert_id}")
def alert_resource(alert_id: int) -> str:
    items = _call("GET", "/api/alerts", params={"status": "ALL"})
    for item in items:
        if item["id"] == int(alert_id):
            return json.dumps(item)
    raise ValueError(f"Alert #{alert_id} not found")


# ---- tools ----------------------------------------------------------------
@mcp.tool()
def list_alerts(status: str = "PENDING", limit: int = 20, rule_type: str = "") -> list:
    """List alerts newest first. status is ALL, PENDING, APPROVED or DISAPPROVED (read only).
    rule_type optionally filters by one or more comma-separated rule types, e.g. WEAPON_DETECTED,THEFT_DETECTED."""
    params = {"status": status.upper()}
    if rule_type:
        params["rule_type"] = rule_type
    items = _call("GET", "/api/alerts", params=params)
    return items[: max(1, min(int(limit), 100))]


@mcp.tool()
def get_alert_with_triage(alert_id: int) -> dict:
    """Get one alert together with its AI triage if available (read only)."""
    items = _call("GET", "/api/alerts", params={"status": "ALL"})
    alert = next((a for a in items if a["id"] == int(alert_id)), None)
    if alert is None:
        raise ValueError(f"Alert #{alert_id} not found")
    try:
        triage: Optional[dict] = _call("GET", f"/api/ai/triage/{int(alert_id)}")
    except ValueError:
        triage = None
    return {"alert": alert, "triage": triage}


@mcp.tool()
def search_sops(query: str, rule_type: str = "RESTRICTED_ZONE_INTRUSION") -> list:
    """Search security SOP excerpts and similar past decisions (read only)."""
    return _call("GET", "/api/ai/rag/search", params={"q": query, "rule_type": rule_type})


@mcp.tool()
def update_loiter_rule(seconds: float, reason: str) -> dict:
    """PROPOSE a new loitering threshold (1..600 s). Does NOT apply it: a manager must approve."""
    return _call(
        "POST",
        "/api/governance/rule-changes",
        json={"field": "loiter_seconds", "new_value": seconds, "reason": reason, "requested_by": "mcp"},
    )


@mcp.tool()
def draft_review_note(alert_id: int, note: str) -> dict:
    """Save a DRAFT review note for an alert. Cannot approve or disapprove it."""
    return _call("POST", "/api/governance/drafts", json={"alert_id": alert_id, "note": note})


def main() -> None:
    if "--http" in sys.argv:
        mcp.run(transport="streamable-http")
    else:
        mcp.run()


if __name__ == "__main__":
    main()
