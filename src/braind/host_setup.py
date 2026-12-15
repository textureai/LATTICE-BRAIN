"""One-command multi-host MCP onboarding (`braind setup-hosts`) with backups, validation & live stdio probe."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class HostSpec:
    host_id: str
    display_name: str
    config_relpath: str
    fmt: str  # "toml" or "json"
    server_key: str = "lattice"
    alias_keys: tuple[str, ...] = ("lattice", "lattice-brain", "lattice_brain")
    detect_dir_relpath: str = ""


HOST_SPECS: tuple[HostSpec, ...] = (
    HostSpec("codex", "Codex CLI / T3 Code", ".codex/config.toml", "toml", "lattice", ("lattice", "lattice-brain", "lattice_brain"), ".codex"),
    HostSpec("grok", "Grok CLI / T3 Code", ".grok/config.toml", "toml", "lattice", ("lattice", "lattice-brain", "lattice_brain"), ".grok"),
    HostSpec("cursor", "Cursor IDE", ".cursor/mcp.json", "json", "lattice", ("lattice", "lattice-brain", "lattice_brain"), ".cursor"),
    HostSpec("antigravity", "Gemini / Antigravity", ".gemini/config/mcp_config.json", "json", "lattice", ("lattice", "lattice-brain", "lattice_brain"), ".gemini"),
    HostSpec("gemini_cli", "Gemini CLI", ".gemini/settings.json", "json", "lattice", ("lattice", "lattice-brain", "lattice_brain"), ".gemini"),
    HostSpec("claude", "Claude Code", ".claude.json", "json", "lattice", ("lattice", "lattice-brain", "lattice_brain"), ".claude"),
)


def resolve_braind_binary(explicit: str | None = None) -> str:
    """Resolve an absolute executable path to `braind` (never relies on shell PATH in GUI hosts)."""
    if explicit:
        return str(Path(explicit).expanduser().resolve())
    found = shutil.which("braind")
    if found:
        return str(Path(found).resolve())
    sibling = Path(sys.executable).resolve().parent / "braind"
    if sibling.exists():
        return str(sibling)
    return "braind"


def _backup_file(path: Path) -> str | None:
    if not path.exists():
        return None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bak = path.with_name(f"{path.name}.{stamp}.bak")
    shutil.copy2(path, bak)
    return str(bak)


def _upsert_toml_mcp(text: str, *, server_key: str, command: str, alias_keys: tuple[str, ...] = ()) -> str:
    """Upsert `[mcp_servers.<server_key>]` cleanly without disturbing unrelated TOML sections."""
    keys_to_check = tuple(dict.fromkeys([server_key, *alias_keys]))
    escaped_cmd = command.replace("\\", "\\\\").replace('"', '\\"')

    for existing_key in keys_to_check:
        quoted = f'"{existing_key}"' if "-" in existing_key else existing_key
        for hdr_pat in (re.escape(existing_key), re.escape(f'"{existing_key}"')):
            pattern = re.compile(rf"(?ms)^\[mcp_servers\.{hdr_pat}\]\s*\n.*?(?=^\[|\Z)")
            if pattern.search(text):
                block = f'[mcp_servers.{quoted}]\ncommand = "{escaped_cmd}"\nargs = ["mcp"]\n'
                updated = pattern.sub(block + "\n", text, count=1)
                tomllib.loads(updated)
                return updated

    quoted_new = f'"{server_key}"' if "-" in server_key else server_key
    block = f'[mcp_servers.{quoted_new}]\ncommand = "{escaped_cmd}"\nargs = ["mcp"]\n'
    sep = "\n\n" if text.strip() else ""
    updated = text.rstrip() + sep + block
    tomllib.loads(updated)
    return updated


def _upsert_json_mcp(text: str, *, server_key: str, command: str, alias_keys: tuple[str, ...] = ()) -> str:
    """Upsert `mcpServers.<server_key>` in a JSON host config and validate syntax."""
    data: dict[str, Any] = json.loads(text) if text.strip() else {}
    if not isinstance(data, dict):
        raise ValueError("Host JSON config root must be an object")
    servers = data.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError("Host JSON config `mcpServers` must be an object")
    target_key = server_key
    for candidate in (server_key, *alias_keys):
        if candidate in servers:
            target_key = candidate
            break
    servers[target_key] = {"command": command, "args": ["mcp"]}
    rendered = json.dumps(data, indent=2) + "\n"
    json.loads(rendered)
    return rendered


def inspect_host_configs(
    *,
    home_dir: Path | None = None,
    expected_command: str | None = None,
) -> list[dict[str, Any]]:
    """Read-only audit of every known agent host config for `braind doctor` & Diagnostics Panel."""
    home = (home_dir or Path.home()).expanduser().resolve()
    out: list[dict[str, Any]] = []
    for spec in HOST_SPECS:
        cfg_path = home / spec.config_relpath
        detect_path = home / spec.detect_dir_relpath if spec.detect_dir_relpath else cfg_path.parent
        detected = cfg_path.exists() or detect_path.exists()
        configured = False
        command_found: str | None = None
        valid_syntax = True
        error_msg: str | None = None

        if cfg_path.exists():
            raw = cfg_path.read_text(encoding="utf-8", errors="replace")
            try:
                if spec.fmt == "toml":
                    parsed = tomllib.loads(raw) if raw.strip() else {}
                    table = parsed.get("mcp_servers") or {}
                else:
                    parsed = json.loads(raw) if raw.strip() else {}
                    table = parsed.get("mcpServers") or {}
                entry = None
                if isinstance(table, dict):
                    for k in (spec.server_key, *spec.alias_keys):
                        if isinstance(table.get(k), dict):
                            entry = table[k]
                            break
                if isinstance(entry, dict) and entry.get("command"):
                    configured = True
                    command_found = str(entry["command"])
            except (ValueError, tomllib.TOMLDecodeError) as exc:
                valid_syntax = False
                error_msg = str(exc)

        out.append(
            {
                "host_id": spec.host_id,
                "display_name": spec.display_name,
                "config_path": str(cfg_path),
                "format": spec.fmt,
                "detected": detected,
                "configured": configured,
                "command": command_found,
                "matches_expected_binary": bool(expected_command and command_found == expected_command),
                "valid_syntax": valid_syntax,
                "error": error_msg,
            }
        )
    return out


def probe_mcp_stdio(braind_bin: str, *, timeout_s: float = 8.0) -> dict[str, Any]:
    """Run a real live stdio MCP JSON-RPC `initialize` + `tools/list` handshake probe."""
    init_req = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "braind-setup-probe", "version": "1.0.0"},
            },
        }
    )
    inited_notif = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
    list_req = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    payload = f"{init_req}\n{inited_notif}\n{list_req}\n"

    cmd = [braind_bin, "mcp"] if Path(braind_bin).exists() or shutil.which(braind_bin) else [sys.executable, "-m", "braind.cli", "mcp"]
    try:
        proc = subprocess.run(
            cmd,
            input=payload,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "tool_count": 0, "error": f"{type(exc).__name__}: {exc}", "command": cmd}

    server_name = ""
    tool_count = 0
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if msg.get("id") == 1 and isinstance(msg.get("result"), dict):
            server_name = str((msg["result"].get("serverInfo") or {}).get("name", ""))
        if msg.get("id") == 2 and isinstance(msg.get("result"), dict):
            tools = msg["result"].get("tools") or []
            tool_count = len(tools)

    return {
        "ok": tool_count > 0,
        "server_name": server_name,
        "tool_count": tool_count,
        "command": cmd,
        "stderr_tail": proc.stderr[-300:] if proc.stderr else "",
    }


def setup_hosts(
    *,
    home_dir: Path | None = None,
    hosts: list[str] | None = None,
    braind_bin: str | None = None,
    dry_run: bool = False,
    run_probe: bool = True,
) -> dict[str, Any]:
    """Wire LATTICE MCP server into detected (or explicitly selected) agent hosts safely."""
    home = (home_dir or Path.home()).expanduser().resolve()
    resolved_bin = resolve_braind_binary(braind_bin)
    wanted = {h.strip().lower() for h in hosts} if hosts else None

    results: list[dict[str, Any]] = []
    for spec in HOST_SPECS:
        if wanted is not None and spec.host_id not in wanted:
            continue
        cfg_path = home / spec.config_relpath
        detect_path = home / spec.detect_dir_relpath if spec.detect_dir_relpath else cfg_path.parent
        detected = cfg_path.exists() or detect_path.exists()

        if wanted is None and not detected:
            results.append(
                {
                    "host_id": spec.host_id,
                    "display_name": spec.display_name,
                    "config_path": str(cfg_path),
                    "status": "skipped_not_detected",
                    "backup_path": None,
                }
            )
            continue

        existing = cfg_path.read_text(encoding="utf-8") if cfg_path.exists() else ""
        try:
            if spec.fmt == "toml":
                updated = _upsert_toml_mcp(existing, server_key=spec.server_key, command=resolved_bin, alias_keys=spec.alias_keys)
            else:
                updated = _upsert_json_mcp(existing, server_key=spec.server_key, command=resolved_bin, alias_keys=spec.alias_keys)
        except (ValueError, tomllib.TOMLDecodeError) as exc:
            results.append(
                {
                    "host_id": spec.host_id,
                    "display_name": spec.display_name,
                    "config_path": str(cfg_path),
                    "status": "error",
                    "error": str(exc),
                    "backup_path": None,
                }
            )
            continue

        backup_path: str | None = None
        if not dry_run:
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            backup_path = _backup_file(cfg_path)
            cfg_path.write_text(updated, encoding="utf-8")

        results.append(
            {
                "host_id": spec.host_id,
                "display_name": spec.display_name,
                "config_path": str(cfg_path),
                "status": "would_configure" if dry_run else "configured",
                "command": resolved_bin,
                "backup_path": backup_path,
            }
        )

    probe = probe_mcp_stdio(resolved_bin) if (run_probe and not dry_run) else None
    configured_count = sum(1 for r in results if r["status"] in ("configured", "would_configure"))
    return {
        "braind_bin": resolved_bin,
        "dry_run": dry_run,
        "configured_count": configured_count,
        "hosts": results,
        "mcp_probe": probe,
    }
