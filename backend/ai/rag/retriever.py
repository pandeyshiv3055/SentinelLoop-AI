"""Retrieve SOP excerpts + similar past decisions for an alert, with citations."""
from datetime import datetime
from typing import List

from backend.ai.rag.ingest import ensure_ingested
from backend.ai.rag.store import get_collection, get_embedder
from backend.ai.schemas import SopCitation
from backend.observability import span

MAX_DISTANCE = 0.9  # cosine distance; anything farther is dropped
HISTORY_K = 2


def _hour_of(alert: dict) -> str:
    raw = alert.get("created_at")
    try:
        return f"hour {datetime.fromisoformat(str(raw).replace('Z', '+00:00')).hour}"
    except Exception:
        return ""


def build_query(alert: dict) -> str:
    rule = str(alert.get("rule_type", "")).replace("_", " ").lower()
    return f"{rule} {alert.get('summary', '')} {_hour_of(alert)}".strip()


def retrieve(alert: dict, k: int = 4) -> List[SopCitation]:
    """Return up to k SOP citations (+ up to 2 history citations). Empty list is valid."""
    with span("rag.retrieve", k=k, **{"alert.id": alert.get("id")}) as sp:
        out = _retrieve(alert, k)
        sp.set_attribute("rag.results", len(out))
        sp.set_attribute("rag.top_score", float(out[0].score) if out else 0.0)
        return out


def _retrieve(alert: dict, k: int) -> List[SopCitation]:
    ensure_ingested()
    emb = get_embedder()
    qvec = emb.embed([build_query(alert)])
    rule = str(alert.get("rule_type", ""))
    out: List[SopCitation] = []

    sops = get_collection("sops")
    if sops.count() > 0:
        res = sops.query(query_embeddings=qvec, n_results=min(max(k * 4, 8), sops.count()))
        seen = set()
        for meta, doc, dist in zip(res["metadatas"][0], res["documents"][0], res["distances"][0]):
            if f",{rule}," not in meta.get("rule_types", ""):
                continue
            key = (meta["doc_id"], meta["section"])
            if key in seen or dist > MAX_DISTANCE:
                continue
            seen.add(key)
            out.append(
                SopCitation(doc_id=meta["doc_id"], section=meta["section"], snippet=doc[:400], score=round(1 - dist, 4))
            )
            if len(out) >= k:
                break

    hist = get_collection("history")
    if hist.count() > 0:
        res = hist.query(
            query_embeddings=qvec,
            n_results=min(HISTORY_K, hist.count()),
            where={"rule_type": rule},
        )
        for meta, doc, dist in zip(res["metadatas"][0], res["documents"][0], res["distances"][0]):
            if dist <= MAX_DISTANCE:
                out.append(
                    SopCitation(doc_id="history", section=meta["section"], snippet=doc[:400], score=round(1 - dist, 4))
                )
    return out
