"""Tests for #5 (One-command host setup + live stdio MCP probe) and #6 (Offline semantic embeddings + reindex + Diagnostics Panel)."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from unittest.mock import patch

import httpx
import numpy as np

from braind.config import BrainConfig, EmbeddingsConfig, StorageConfig
from braind.db.vectors import Embedder, local_hash_embedding
from braind.host_setup import inspect_host_configs, probe_mcp_stdio, resolve_braind_binary, setup_hosts
from braind.observability.panel_viz import export_diagnostics_panel, render_diagnostics_panel_html
from braind.runtime import BrainRuntime


def test_setup_hosts_backups_validation_and_dry_run(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    (fake_home / ".codex").mkdir(parents=True)
    (fake_home / ".cursor").mkdir(parents=True)

    codex_cfg = fake_home / ".codex" / "config.toml"
    codex_cfg.write_text('model = "o3"\n\n[mcp_servers.other]\ncommand = "/bin/echo"\nargs = ["hi"]\n', encoding="utf-8")

    cursor_cfg = fake_home / ".cursor" / "mcp.json"
    cursor_cfg.write_text(json.dumps({"mcpServers": {"existing": {"command": "node", "args": ["a.js"]}}}), encoding="utf-8")

    # 1. Dry run leaves configs untouched
    dry = setup_hosts(home_dir=fake_home, braind_bin="/usr/local/bin/braind", dry_run=True, run_probe=False)
    assert dry["configured_count"] == 2
    assert "lattice-brain" not in codex_cfg.read_text(encoding="utf-8")
    assert "lattice-brain" not in cursor_cfg.read_text(encoding="utf-8")

    # 2. Real setup creates timestamped backups, preserves existing servers, and writes valid TOML/JSON
    res = setup_hosts(home_dir=fake_home, braind_bin="/usr/local/bin/braind", dry_run=False, run_probe=False)
    assert res["configured_count"] == 2
    codex_parsed = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))
    assert codex_parsed["model"] == "o3"
    assert codex_parsed["mcp_servers"]["other"]["command"] == "/bin/echo"
    assert codex_parsed["mcp_servers"]["lattice-brain"]["command"] == "/usr/local/bin/braind"
    assert codex_parsed["mcp_servers"]["lattice-brain"]["args"] == ["mcp"]

    cursor_parsed = json.loads(cursor_cfg.read_text(encoding="utf-8"))
    assert cursor_parsed["mcpServers"]["existing"]["command"] == "node"
    assert cursor_parsed["mcpServers"]["lattice-brain"]["command"] == "/usr/local/bin/braind"

    # Backups exist
    assert list((fake_home / ".codex").glob("config.toml.*.bak"))
    assert list((fake_home / ".cursor").glob("mcp.json.*.bak"))

    # 3. inspect_host_configs verifies valid syntax + expected binary
    insp = inspect_host_configs(home_dir=fake_home, expected_command="/usr/local/bin/braind")
    by_id = {h["host_id"]: h for h in insp}
    assert by_id["codex"]["configured"] is True
    assert by_id["codex"]["matches_expected_binary"] is True
    assert by_id["cursor"]["configured"] is True
    assert by_id["grok"]["detected"] is False


def test_live_mcp_stdio_handshake_probe() -> None:
    bin_path = resolve_braind_binary()
    probe = probe_mcp_stdio(bin_path, timeout_s=12.0)
    assert probe["ok"] is True
    assert probe["tool_count"] >= 29
    assert probe["server_name"] == "lattice-brain"


def test_offline_embeddings_auto_fallback_ollama_and_reindex(tmp_path: Path) -> None:
    # 1. Enhanced local_hash includes bigrams & unit-normalized float32
    v1 = local_hash_embedding("deterministic witness verification", dim=128)
    assert v1.shape == (128,)
    assert abs(float(np.linalg.norm(v1)) - 1.0) < 1e-4

    # 2. `auto` mode transparently records fallback_reason when fastembed & ollama unavailable
    with patch("braind.db.vectors.is_fastembed_available", return_value=False), patch(
        "braind.db.vectors.probe_ollama_reachable", return_value=False
    ):
        emb = Embedder(EmbeddingsConfig(provider="auto", dim=64))
        diag = emb.diagnostics()
        assert diag["active_backend"] == "local_hash"
        assert diag["fallback_reason"] is not None
        vec = emb.embed("hello world")
        assert vec.shape == (64,)

    # 3. `ollama` provider falls back cleanly to native `/api/embeddings` if `/v1/embeddings` returns 404
    fake_req = httpx.Request("POST", "http://localhost:11434/v1/embeddings")
    resp_404 = httpx.Response(404, request=fake_req)
    resp_ok = httpx.Response(200, json={"embedding": [3.0, 4.0, 0.0, 0.0]}, request=fake_req)
    with patch("braind.db.vectors.httpx.post", side_effect=[resp_404, resp_ok]):
        ol = Embedder(EmbeddingsConfig(provider="ollama", model="nomic-embed-text"))
        ovec = ol.embed("semantic query")
        assert ovec.shape == (4,)
        assert abs(float(ovec[0]) - 0.6) < 1e-5
        assert abs(float(ovec[1]) - 0.8) < 1e-5

    # 4. Reindex embeddings updates all active memories cleanly
    rt = BrainRuntime(
        BrainConfig(
            storage=StorageConfig(
                db_path=str(tmp_path / "emb.db"),
                working_set_root=str(tmp_path / "ws"),
            ),
            embeddings=EmbeddingsConfig(provider="local_hash", dim=128),
        )
    )
    rt.memory.remember(
        scope="project",
        project_id="emb-proj",
        item_type="fact",
        title="SQLite WAL",
        content_text="WAL mode allows concurrent readers.",
        source_ref="spec",
    )
    # Switch embedder dim and reindex
    rt.memory.embedder = Embedder(EmbeddingsConfig(provider="local_hash", dim=64))
    reidx = rt.memory.reindex_embeddings(project_id="emb-proj")
    assert reidx["reindexed_count"] == 1
    assert reidx["model_id"] == "local_hash:64"

    # 5. Diagnostics HTML panel renders & exports cleanly
    diag_payload = {
        "braind_bin": "/usr/local/bin/braind",
        "hosts": inspect_host_configs(home_dir=tmp_path, expected_command="/usr/local/bin/braind"),
        "embeddings": rt.memory.embedder.diagnostics(),
        "db": rt.store.summary_counts(),
        "mcp_probe": {"ok": True, "tool_count": 29},
    }
    html = render_diagnostics_panel_html(diag_payload)
    assert "HOST &amp; ENGINE DIAGNOSTICS" in html
    assert "local_hash:64" in html
    out = export_diagnostics_panel(diag_payload, tmp_path / "diag.html")
    assert out.exists()
