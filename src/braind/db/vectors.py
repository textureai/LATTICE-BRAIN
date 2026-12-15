"""Offline semantic embeddings: local ONNX (`fastembed`), local Ollama, OpenAI, and deterministic `local_hash`."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import re
from typing import Any, Iterable

import httpx
import numpy as np

from braind.config import EmbeddingsConfig


_TOKEN_RE = re.compile(r"[a-z0-9_]+", re.I)


def local_hash_embedding(text: str, dim: int = 128) -> np.ndarray:
    """Deterministic, zero-dependency signed feature-hash embedding over unigrams, bigrams & char 3-grams.

    Produces unit-norm float32 vectors so hybrid FTS5 + cosine vector recall works
    100% offline with zero C-extension or external API requirements.
    """
    vec = np.zeros(dim, dtype=np.float32)
    tokens = [t.lower() for t in _TOKEN_RE.findall(text)]
    if not tokens:
        return vec

    features: list[tuple[str, float]] = []
    for i, tok in enumerate(tokens):
        features.append((f"w:{tok}", 1.5))
        if i + 1 < len(tokens):
            features.append((f"b:{tok}_{tokens[i + 1]}", 0.75))
        if len(tok) >= 3:
            padded = f"^{tok}$"
            for j in range(len(padded) - 2):
                features.append((f"c:{padded[j:j + 3]}", 0.5))

    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign * weight

    norm = float(np.linalg.norm(vec))
    if norm > 0.0:
        vec /= norm
    return vec


def is_fastembed_available() -> bool:
    """Return True if optional `fastembed` ONNX runtime package is installed."""
    return importlib.util.find_spec("fastembed") is not None


def probe_ollama_reachable(base_url: str, timeout_s: float = 0.6) -> bool:
    """Fast local probe to see whether an Ollama daemon is listening at `base_url`."""
    root = base_url.rstrip("/")
    if root.endswith("/v1"):
        root = root[:-3]
    try:
        resp = httpx.get(f"{root}/api/tags", timeout=timeout_s)
        return resp.status_code == 200
    except httpx.HTTPError:
        return False


class Embedder:
    """Pluggable embedding engine: `local_onnx` (fastembed), `ollama`, `openai`, `auto`, or `local_hash`."""

    def __init__(self, cfg: EmbeddingsConfig | None = None) -> None:
        self.cfg = cfg or EmbeddingsConfig()
        self._onnx_model: Any = None
        self._active_backend: str = self.cfg.provider
        self._fallback_reason: str | None = None
        if self.cfg.provider == "auto":
            self._resolve_auto_backend()

    def _resolve_auto_backend(self) -> None:
        if is_fastembed_available():
            self._active_backend = "local_onnx"
            self._fallback_reason = None
            return
        if probe_ollama_reachable(self.cfg.base_url):
            self._active_backend = "ollama"
            self._fallback_reason = "fastembed_not_installed;using_local_ollama"
            return
        self._active_backend = "local_hash"
        self._fallback_reason = "fastembed_not_installed_and_ollama_unreachable"

    def _get_onnx_model(self) -> Any:
        if self._onnx_model is not None:
            return self._onnx_model
        from fastembed import TextEmbedding  # type: ignore[import-not-found]

        self._onnx_model = TextEmbedding(model_name=self.cfg.onnx_model)
        return self._onnx_model

    @property
    def active_backend(self) -> str:
        return self._active_backend

    @property
    def model_id(self) -> str:
        backend = self._active_backend
        if backend == "local_hash":
            return f"local_hash:{self.cfg.dim}"
        if backend == "local_onnx":
            return f"local_onnx:{self.cfg.onnx_model}"
        return f"{backend}:{self.cfg.model}"

    def diagnostics(self) -> dict[str, Any]:
        """Return transparent embedding engine diagnostics (never hides fallbacks)."""
        return {
            "configured_provider": self.cfg.provider,
            "active_backend": self._active_backend,
            "model_id": self.model_id,
            "dim": self.cfg.dim,
            "onnx_available": is_fastembed_available(),
            "onnx_model": self.cfg.onnx_model,
            "ollama_base_url": self.cfg.base_url,
            "ollama_reachable": probe_ollama_reachable(self.cfg.base_url) if self.cfg.provider in ("auto", "ollama") else False,
            "fallback_reason": self._fallback_reason,
        }

    def _embed_http(self, text: str, *, backend: str) -> np.ndarray:
        url = f"{self.cfg.base_url.rstrip('/')}/embeddings"
        headers = {"Content-Type": "application/json"}
        if self.cfg.api_key_env:
            key = os.environ.get(self.cfg.api_key_env, "")
            if key:
                headers["Authorization"] = f"Bearer {key}"
        try:
            resp = httpx.post(
                url,
                json={"model": self.cfg.model, "input": text},
                headers=headers,
                timeout=15.0,
            )
            resp.raise_for_status()
            data = resp.json()["data"][0]["embedding"]
        except httpx.HTTPError:
            if backend != "ollama":
                raise
            # Fallback to native Ollama `/api/embeddings` endpoint
            root = self.cfg.base_url.rstrip("/")
            if root.endswith("/v1"):
                root = root[:-3]
            resp2 = httpx.post(
                f"{root}/api/embeddings",
                json={"model": self.cfg.model, "prompt": text},
                timeout=15.0,
            )
            resp2.raise_for_status()
            data = resp2.json()["embedding"]
        arr = np.asarray(data, dtype=np.float32)
        norm = float(np.linalg.norm(arr))
        return arr / norm if norm > 0.0 else arr

    def embed(self, text: str) -> np.ndarray:
        backend = self._active_backend
        if backend == "local_hash":
            return local_hash_embedding(text, dim=self.cfg.dim)

        if backend == "local_onnx":
            try:
                model = self._get_onnx_model()
                raw = next(iter(model.embed([text])))
                arr = np.asarray(raw, dtype=np.float32)
                norm = float(np.linalg.norm(arr))
                return arr / norm if norm > 0.0 else arr
            except (ImportError, RuntimeError, OSError, ValueError) as exc:
                self._active_backend = "local_hash"
                self._fallback_reason = f"local_onnx_failed:{type(exc).__name__}"
                return local_hash_embedding(text, dim=self.cfg.dim)

        if backend == "ollama" and self.cfg.provider == "auto":
            try:
                return self._embed_http(text, backend="ollama")
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                self._active_backend = "local_hash"
                self._fallback_reason = f"ollama_failed:{type(exc).__name__}"
                return local_hash_embedding(text, dim=self.cfg.dim)

        return self._embed_http(text, backend=backend)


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
