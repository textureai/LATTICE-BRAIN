"""Deterministic local embeddings + optional OpenAI/Ollama embedding API + numpy cosine search."""

from __future__ import annotations

import hashlib
import os
import re
from typing import Iterable

import httpx
import numpy as np

from braind.config import EmbeddingsConfig


_TOKEN_RE = re.compile(r"[a-z0-9_]+", re.I)


def local_hash_embedding(text: str, dim: int = 128) -> np.ndarray:
    """Deterministic, zero-dependency signed feature-hash embedding over unigrams + char 3-grams.

    Produces unit-norm float32 vectors so hybrid FTS5 + cosine vector recall works
    100% offline with zero C-extension or external API requirements.
    """
    vec = np.zeros(dim, dtype=np.float32)
    tokens = [t.lower() for t in _TOKEN_RE.findall(text)]
    if not tokens:
        return vec

    features: list[tuple[str, float]] = []
    for tok in tokens:
        features.append((f"w:{tok}", 1.5))
        if len(tok) >= 3:
            padded = f"^{tok}$"
            for i in range(len(padded) - 2):
                features.append((f"c:{padded[i:i + 3]}", 0.5))

    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign * weight

    norm = float(np.linalg.norm(vec))
    if norm > 0.0:
        vec /= norm
    return vec


class Embedder:
    """Pluggable embedding engine: offline `local_hash` or OpenAI-compatible `/embeddings`."""

    def __init__(self, cfg: EmbeddingsConfig | None = None) -> None:
        self.cfg = cfg or EmbeddingsConfig()

    @property
    def model_id(self) -> str:
        if self.cfg.provider == "local_hash":
            return f"local_hash:{self.cfg.dim}"
        return f"{self.cfg.provider}:{self.cfg.model}"

    def embed(self, text: str) -> np.ndarray:
        if self.cfg.provider == "local_hash":
            return local_hash_embedding(text, dim=self.cfg.dim)

        url = f"{self.cfg.base_url.rstrip('/')}/embeddings"
        headers = {"Content-Type": "application/json"}
        if self.cfg.api_key_env:
            key = os.environ.get(self.cfg.api_key_env, "")
            if key:
                headers["Authorization"] = f"Bearer {key}"
        resp = httpx.post(
            url,
            json={"model": self.cfg.model, "input": text},
            headers=headers,
            timeout=15.0,
        )
        resp.raise_for_status()
        data = resp.json()["data"][0]["embedding"]
        arr = np.asarray(data, dtype=np.float32)
        norm = float(np.linalg.norm(arr))
        return arr / norm if norm > 0.0 else arr


def vector_to_blob(vec: np.ndarray) -> bytes:
    return np.asarray(vec, dtype=np.float32).tobytes()


def blob_to_vector(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32)


def cosine_top_k(
    query_vec: np.ndarray,
    candidates: Iterable[tuple[str, bytes]],
    *,
    top_k: int = 10,
    min_score: float = 0.05,
) -> list[tuple[str, float]]:
    """Return top-k `(memory_id, cosine_similarity)` pairs in descending score order."""
    q = np.asarray(query_vec, dtype=np.float32)
    q_norm = float(np.linalg.norm(q))
    if q_norm == 0.0:
        return []
    q = q / q_norm

    scored: list[tuple[str, float]] = []
    for item_id, blob in candidates:
        v = blob_to_vector(blob)
        if v.shape != q.shape:
            continue
        v_norm = float(np.linalg.norm(v))
        if v_norm == 0.0:
            continue
        sim = float(np.dot(q, v) / v_norm)
        if sim >= min_score:
            scored.append((item_id, sim))

    scored.sort(key=lambda pair: (-pair[1], pair[0]))
    return scored[:top_k]
