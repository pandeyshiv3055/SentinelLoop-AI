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
from backend.ai.vision import build_vision_messages, format_evidence, prepare_image_b64, prepare_temporal_grid
from backend.config import get_settings
from backend.database import SessionLocal
from backend.models import AiTriage, Alert

logger = logging.getLogger("guardvision.graph")

KEYFRAME_WAIT_SEC = 3.6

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


def _load_alert_metadata(alert_id) -> Optional[dict]:
    db = SessionLocal()
    try:
        row = db.query(Alert).filter(Alert.id == int(alert_id)).first()
        if row is None or not row.meta_json:
            return None
        return json.loads(row.meta_json)
    except Exception:
        return None
    finally:
        db.close()


def _save_ai_input_preview(alert_id: Any, b64: Optional[str]) -> Optional[str]:
    if not alert_id or not b64:
        return None
    try:
        import base64
        import os

        rel = f"clips/alert_{int(alert_id)}_ai_input.jpg"
        out_path = os.path.join("storage", rel)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "wb") as fh:
            fh.write(base64.b64decode(b64))
        return f"/storage/{rel}"
    except Exception:
        return None


async def load_image(state: TriageState) -> dict:
    """Temporal 5-keyframe grid when live keyframes exist, otherwise the single alert snapshot.

    Both paths are face-blurred per frame and FAIL CLOSED (image_b64=None) if blurring cannot run.
    The wait for post-trigger frames is an awaited thread wait: it never blocks the CV thread or event loop.
    """
    alert = state["alert"]
    update: Dict[str, Any] = {}
    if "metadata" not in alert and alert.get("id") is not None:
        meta = await asyncio.to_thread(_load_alert_metadata, alert["id"])
        if meta:
            update["alert"] = {**alert, "metadata": meta}
    try:
        settings = get_settings()
        from backend import clip_recorder

        frames = await clip_recorder.wait_for_keyframes(int(alert.get("id", 0)), timeout=KEYFRAME_WAIT_SEC)
        if len(frames) >= 2:
            b64 = await asyncio.to_thread(prepare_temporal_grid, frames, settings.FACE_BLUR_ENABLED)
            # Fail closed: a blur failure on ANY frame yields None and we do NOT fall back to an image.
            if b64:
                await asyncio.to_thread(_save_ai_input_preview, alert.get("id"), b64)
            return {**update, "image_b64": b64, "temporal": b64 is not None, "vision_frames": len(frames) if b64 else 0}
        url = alert.get("thumbnail_url", "")
        b64 = await asyncio.to_thread(prepare_image_b64, url, settings.FACE_BLUR_ENABLED)
        if b64:
            await asyncio.to_thread(_save_ai_input_preview, alert.get("id"), b64)
        return {**update, "image_b64": b64, "temporal": False, "vision_frames": 1 if b64 else 0}
    except Exception as exc:
        logger.warning("load_image failed: %s", exc)
        return {**update, "image_b64": None, "temporal": False, "vision_frames": 0}


async def vision_verify(state: TriageState) -> dict:
    b64 = state.get("image_b64")
    if not b64:
        return {"vision": None}
    alert = state["alert"]
    messages = build_vision_messages(alert, b64, temporal=bool(state.get("temporal")))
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
        evidence=sanitize_for_prompt(format_evidence(alert), 400),
        vision=sanitize_for_prompt(json.dumps(vision) if vision else "none", 900),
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
        scene_description=(vision or {}).get("scene_summary") or (vision or {}).get("scene_description", ""),
        behavioral_intent=(vision or {}).get("behavioral_intent"),
        temporal_progression=(vision or {}).get("temporal_progression", "") or "",
        primary_subject_description=(vision or {}).get("primary_subject_description", "") or "",
        corroborates_rule=(vision or {}).get("corroborates_rule"),
        vision_confidence=(vision or {}).get("confidence") if vision else None,
        vision_frames=int(state.get("vision_frames") or 0) if vision else 0,
        model_used=model,
        prompt_version=f"{prompts.PROMPT_VERSION_VISION}+{prompts.PROMPT_VERSION_TRIAGE}",
        degraded=degraded,
    )
    return {"result": result.model_dump(), "degraded": degraded, "prompt_text": prompt}


async def governance_gate(state: TriageState) -> dict:
    result = TriageResult(**state["result"])
    vision = VisionFinding(**state["vision"]) if state.get("vision") else None
    result, overrides = enforce(result, state["alert"], vision)
    alert = state.get("alert") or {}
    _, input_redactions = redact(
        f"{alert.get('camera_source', '')} {alert.get('summary', '')} {alert.get('metadata_json', '')}"
    )
    settings = get_settings()
    if isinstance(result.governance, dict):
        import os

        pre = result.governance.setdefault("pre_prompt", {})
        pre["input_pii_redacted"] = input_redactions
        pre["face_blur_enabled"] = bool(settings.FACE_BLUR_ENABLED)
        pre["vision_frames_blurred"] = int(result.vision_frames or 0) if settings.FACE_BLUR_ENABLED else 0
        aid = alert.get("id")
        if aid is not None and os.path.isfile(os.path.join("storage", "clips", f"alert_{int(aid)}_ai_input.jpg")):
            pre["ai_input_preview_url"] = f"/storage/clips/alert_{int(aid)}_ai_input.jpg"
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
