"""LangGraph nodes for alert triage. Every node catches its own errors and degrades."""
import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

from langgraph.types import interrupt

from backend.ai import prompts
from backend.ai.gateway import get_gateway
from backend.ai.governance import audit
from backend.ai.governance.policy import enforce, redact, sanitize_for_prompt
from backend.ai.graph.state import TriageState
from backend.ai.schemas import LLMTriageOutput, SopCitation, TriageResult, VisionFinding
from backend.ai.vision import prepare_image_b64
from backend.config import get_settings
from backend.database import SessionLocal
from backend.models import AiTriage

logger = logging.getLogger("guardvision.graph")

Notifier = Callable[[dict], Awaitable[None]]
_notifier: Optional[Notifier] = None


def set_notifier(fn: Optional[Notifier]) -> None:
    global _notifier
    _notifier = fn


def _severity_fallback(alert: dict) -> Dict[str, Any]:
    sev = alert.get("severity", "MEDIUM")
    return {
        "risk_level": "HIGH" if sev == "HIGH" else "MEDIUM",
        "risk_score": 0.8 if sev == "HIGH" else 0.5,
        "recommendation": "NEEDS_REVIEW",
        "rationale": "AI unavailable; severity-based default.",
        "drafted_manager_note": (alert.get("summary") or "")[:500],
        "cited_sections": [],
    }


async def load_image(state: TriageState) -> dict:
    try:
        settings = get_settings()
        url = state["alert"].get("thumbnail_url", "")
        b64 = await asyncio.to_thread(prepare_image_b64, url, settings.FACE_BLUR_ENABLED)
        return {"image_b64": b64}
    except Exception as exc:
        logger.warning("load_image failed: %s", exc)
        return {"image_b64": None}


async def vision_verify(state: TriageState) -> dict:
    b64 = state.get("image_b64")
    if not b64:
        return {"vision": None}
    alert = state["alert"]
    text = prompts.VISION_PROMPT.format(
        rule_type=alert.get("rule_type", ""),
        summary=sanitize_for_prompt(alert.get("summary", "")),
    )
    messages = [
        {"role": "system", "content": prompts.SYSTEM_GUARD},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": text},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
            ],
        },
    ]
    res = await get_gateway().complete("vision", messages, VisionFinding, alert_id=alert.get("id"))
    if res.parsed is None:
        return {"vision": None, "degraded": True}
    return {"vision": res.parsed, "vision_model": res.model_used}


async def retrieve_policy(state: TriageState) -> dict:
    try:
        from backend.ai.rag.retriever import retrieve  # Phase 3
    except ImportError:
        return {"policy_chunks": []}
    try:
        chunks = await asyncio.to_thread(retrieve, state["alert"])
        return {"policy_chunks": [c.model_dump() if hasattr(c, "model_dump") else dict(c) for c in chunks]}
    except Exception as exc:
        logger.warning("retrieve_policy failed: %s", exc)
        return {"policy_chunks": []}


async def risk_score(state: TriageState) -> dict:
    alert = state["alert"]
    chunks = state.get("policy_chunks") or []
    policy_txt = "\n".join(
        f"[{c['doc_id']}#{c.get('section', '')}] {sanitize_for_prompt(c.get('snippet', ''), 400)}" for c in chunks
    ) or "(none)"
    vision = state.get("vision")
    prompt = prompts.TRIAGE_PROMPT.format(
        alert_id=alert.get("id"),
        rule_type=alert.get("rule_type"),
        severity=alert.get("severity"),
        camera=sanitize_for_prompt(str(alert.get("camera_source", "")), 80),
        created_at=alert.get("created_at"),
        confidence=alert.get("confidence"),
        summary=sanitize_for_prompt(alert.get("summary", "")),
        vision=sanitize_for_prompt(json.dumps(vision) if vision else "none", 600),
        policy=policy_txt,
    )
    messages = [
        {"role": "system", "content": prompts.SYSTEM_GUARD},
        {"role": "user", "content": prompt},
    ]
    res = await get_gateway().complete("text", messages, LLMTriageOutput, alert_id=alert.get("id"))
    degraded = bool(state.get("degraded"))
    if res.parsed is None:
        out = _severity_fallback(alert)
        degraded = True
        model = ""
    else:
        out = res.parsed
        model = res.model_used

    valid_ids = {f"{c['doc_id']}#{c.get('section', '')}": c for c in chunks}
    citations: List[dict] = []
    for ref in out.get("cited_sections", []):
        if ref in valid_ids:  # drop hallucinated citations
            c = valid_ids[ref]
            citations.append(SopCitation(**{k: c.get(k, "" if k != "score" else 0.0) for k in ("doc_id", "section", "snippet", "score")}).model_dump())

    result = TriageResult(
        alert_id=int(alert["id"]),
        risk_level=out["risk_level"],
        risk_score=out["risk_score"],
        recommendation=out["recommendation"],
        rationale=(out.get("rationale") or "")[:400],
        drafted_manager_note=out.get("drafted_manager_note", ""),
        sop_citations=[SopCitation(**c) for c in citations],
        scene_description=(vision or {}).get("scene_description", ""),
        model_used=model,
        prompt_version=f"{prompts.PROMPT_VERSION_VISION}+{prompts.PROMPT_VERSION_TRIAGE}",
        degraded=degraded,
    )
    return {"result": result.model_dump(), "degraded": degraded, "prompt_text": prompt}


async def governance_gate(state: TriageState) -> dict:
    result = TriageResult(**state["result"])
    vision = VisionFinding(**state["vision"]) if state.get("vision") else None
    result, overrides = enforce(result, state["alert"], vision)
    return {"result": result.model_dump(), "overrides": overrides}


def _persist_sync(alert_id: int, result: dict) -> None:
    db = SessionLocal()
    try:
        row = db.query(AiTriage).filter(AiTriage.alert_id == alert_id).first()
        payload = json.dumps(result)
        if row is None:
            row = AiTriage(alert_id=alert_id, result_json=payload, risk_level=result["risk_level"],
                           recommendation=result["recommendation"], model_used=result["model_used"],
                           degraded=bool(result["degraded"]))
            db.add(row)
        else:
            row.result_json = payload
            row.risk_level = result["risk_level"]
            row.recommendation = result["recommendation"]
            row.model_used = result["model_used"]
            row.degraded = bool(result["degraded"])
            row.created_at = datetime.now(timezone.utc)
        db.commit()
    finally:
        db.close()


async def persist_and_notify(state: TriageState) -> dict:
    result = state["result"]
    alert_id = int(result["alert_id"])
    await asyncio.to_thread(_persist_sync, alert_id, result)
    await asyncio.to_thread(
        audit.log, "AI_TRIAGE", alert_id, result["model_used"], result["prompt_version"],
        state.get("prompt_text", ""), result,
    )
    for note in state.get("overrides") or []:
        await asyncio.to_thread(audit.log, "GUARDRAIL_OVERRIDE", alert_id, None, None, None, {"note": note})
    if _notifier is not None:
        try:
            await _notifier(
                {"type": "AI_TRIAGE_READY", "event": "AI_TRIAGE_READY", "alert_id": alert_id, "triage": result}
            )
        except Exception as exc:
            logger.warning("notify failed: %s", exc)
    return {}


async def await_review(state: TriageState) -> dict:
    decision = interrupt({"alert_id": state["result"]["alert_id"], "status": "awaiting_manager_review"})
    return {"human_decision": decision}


async def post_review(state: TriageState) -> dict:
    decision = state.get("human_decision") or {}
    result = state["result"]
    alert_id = int(result["alert_id"])
    dec = decision.get("decision", "")
    safe_note, _redactions = redact(decision.get("note") or "")
    await asyncio.to_thread(
        audit.log, "HUMAN_REVIEW", alert_id, result["model_used"], result["prompt_version"], None,
        {"ai_recommendation": result["recommendation"], "note": safe_note},
        dec, decision.get("reviewer", "manager"),
        audit.agreement(result["recommendation"], dec) if dec else None,
    )
    # Hooks implemented by later phases (RAG history, workflow playbooks).
    for modname, fname in (
        ("backend.ai.rag.ingest", "add_review_history"),
        ("backend.ai.workflows.engine", "run_for_review"),
    ):
        try:
            mod = __import__(modname, fromlist=[fname])
            fn = getattr(mod, fname, None)
            if fn is not None:
                await asyncio.to_thread(fn, state["alert"], result, decision)
        except ImportError:
            continue
        except Exception as exc:
            logger.warning("post_review hook %s failed: %s", modname, exc)
    return {}
