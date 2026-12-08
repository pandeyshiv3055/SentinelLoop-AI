"""Chunk + index SOP markdown files and reviewed-alert history. Idempotent."""
import glob
import logging
import os
import re
from datetime import datetime, timezone
from typing import Dict, List, Tuple

from backend.ai.governance.policy import redact
from backend.ai.rag.store import get_collection, get_embedder
from backend.config import get_settings

logger = logging.getLogger("guardvision.rag")

MAX_WORDS = 600
OVERLAP_WORDS = 75
_HEADING = re.compile(r"^##\s+(\S+)\s+(.*)$", re.M)


def parse_front_matter(text: str) -> Tuple[Dict[str, str], str]:
    meta: Dict[str, str] = {}
    body = text
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            for line in parts[1].strip().splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip()
            body = parts[2]
    return meta, body


def _split_words(text: str) -> List[str]:
    words = text.split()
    if len(words) <= MAX_WORDS:
        return [text.strip()]
    pieces, start = [], 0
    while start < len(words):
        pieces.append(" ".join(words[start : start + MAX_WORDS]))
        if start + MAX_WORDS >= len(words):
            break
        start += MAX_WORDS - OVERLAP_WORDS
    return pieces


def chunk_document(text: str) -> List[dict]:
    """Return chunks: {id, doc_id, section, title, text, rule_types, version}."""
    meta, body = parse_front_matter(text)
    doc_id = meta.get("doc_id", "UNKNOWN")
    rule_types = "," + ",".join(r.strip() for r in meta.get("rule_types", "").split(",") if r.strip()) + ","
    matches = list(_HEADING.finditer(body))
    chunks: List[dict] = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        section, title = m.group(1), m.group(2).strip()
        content = body[m.end() : end].strip()
        for part_no, piece in enumerate(_split_words(f"{title}. {content}")):
            chunks.append(
                {
                    "id": f"{doc_id}#{section}" + (f"~{part_no + 1}" if part_no else ""),
                    "doc_id": doc_id,
                    "section": section,
                    "title": title,
                    "text": piece,
                    "rule_types": rule_types,
                    "version": meta.get("version", "1"),
                }
            )
    return chunks


def ingest_sops(sop_dir: str = None) -> int:
    """Index all SOP markdown files; returns number of chunks upserted (idempotent by chunk id)."""
    sop_dir = sop_dir or get_settings().SOP_DIR
    chunks: List[dict] = []
    for path in sorted(glob.glob(os.path.join(sop_dir, "*.md"))):
        with open(path, "r", encoding="utf-8") as fh:
            chunks.extend(chunk_document(fh.read()))
    if not chunks:
        return 0
    col = get_collection("sops")
    emb = get_embedder()
    col.upsert(
        ids=[c["id"] for c in chunks],
        embeddings=emb.embed([c["text"] for c in chunks]),
        documents=[c["text"] for c in chunks],
        metadatas=[
            {
                "doc_id": c["doc_id"],
                "section": c["section"],
                "title": c["title"],
                "rule_types": c["rule_types"],
                "version": c["version"],
            }
            for c in chunks
        ],
    )
    logger.info("Ingested %d SOP chunks", len(chunks))
    return len(chunks)


def ensure_ingested() -> None:
    try:
        if get_collection("sops").count() == 0:
            ingest_sops()
    except Exception as exc:
        logger.warning("SOP auto-ingest failed: %s", exc)


def add_review_history(alert: dict, result: dict, decision: dict) -> None:
    """Post-review hook: remember manager decisions so future triage can retrieve them."""
    dec = (decision or {}).get("decision")
    if not dec:
        return
    note, _ = redact((decision or {}).get("note") or "")
    text = (
        f"{alert.get('rule_type')} on {alert.get('camera_source')} -> {dec}: {note or 'no note'} "
        f"(summary: {redact(alert.get('summary') or '')[0]})"
    )
    col = get_collection("history")
    col.upsert(
        ids=[f"alert-{alert['id']}"],
        embeddings=get_embedder().embed([text]),
        documents=[text],
        metadatas=[
            {
                "doc_id": "history",
                "section": f"alert-{alert['id']}",
                "status": dec,
                "rule_type": str(alert.get("rule_type")),
                "camera_source": str(alert.get("camera_source")),
                "alert_id": int(alert["id"]),
                "reviewed_at": datetime.now(timezone.utc).isoformat(),
            }
        ],
    )


def reindex() -> int:
    return ingest_sops()


if __name__ == "__main__":  # python -m backend.ai.rag.ingest
    logging.basicConfig(level=logging.INFO)
    print(f"Indexed {ingest_sops()} chunks")
