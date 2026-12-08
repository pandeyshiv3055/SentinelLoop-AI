"""Vector store wrapper (ChromaDB) + embedder abstraction."""
import hashlib
import logging
import math
import re
import threading
from typing import Dict, List

from backend.config import get_settings

logger = logging.getLogger("guardvision.rag")

_TOKEN = re.compile(r"[a-z0-9]+")
_lock = threading.Lock()
_clients: Dict[str, object] = {}
_embedders: Dict[str, object] = {}


class HashEmbedder:
    """Deterministic bag-of-words hashing embedder. No downloads; used in tests and as fallback."""

    name = "hash384"
    dim = 384

    def embed(self, texts: List[str]) -> List[List[float]]:
        out = []
        for text in texts:
            vec = [0.0] * self.dim
            for tok in _TOKEN.findall((text or "").lower()):
                h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
                idx = h % self.dim
                sign = 1.0 if (h >> 20) & 1 else -1.0
                vec[idx] += sign
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append([v / norm for v in vec])
        return out


class LocalEmbedder:
    """sentence-transformers all-MiniLM-L6-v2 (downloads once, then offline)."""

    name = "minilm"
    dim = 384

    def __init__(self):
        from sentence_transformers import SentenceTransformer

        self._model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")

    def embed(self, texts: List[str]) -> List[List[float]]:
        return [list(map(float, v)) for v in self._model.encode(texts, normalize_embeddings=True)]


def get_embedder():
    want = get_settings().EMBEDDER.lower()
    with _lock:
        if want in _embedders:
            return _embedders[want]
        emb = None
        if want == "local":
            try:
                emb = LocalEmbedder()
            except Exception as exc:
                logger.warning("Local embedder unavailable (%s); falling back to hash embedder", exc)
        if emb is None:
            emb = HashEmbedder()
        _embedders[want] = emb
        return emb


def _client():
    import chromadb

    path = get_settings().CHROMA_DIR
    with _lock:
        if path not in _clients:
            _clients[path] = chromadb.PersistentClient(path=path)
        return _clients[path]


def get_collection(kind: str):
    """kind: 'sops' | 'history'. Collection name includes the embedder so vectors never mix."""
    emb = get_embedder()
    return _client().get_or_create_collection(
        name=f"{kind}_{emb.name}", metadata={"hnsw:space": "cosine"}, embedding_function=None
    )


def reset_caches() -> None:
    """Drop cached clients/embedders (tests)."""
    with _lock:
        _clients.clear()
        _embedders.clear()
