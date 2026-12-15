"""Command-line entrypoint for LATTICE-BRAIN (`braind`)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Optional

import typer

from braind.config import DEFAULT_CONFIG_PATH, DEFAULT_HOME, load_config
from braind.constants import CANONICAL_SQL_ENUMS
from braind.mcp_server.server import create_mcp_server
from braind.observability.http_server import create_telemetry_server
from braind.observability.snapshot_viz import export_current_snapshot
from braind.observability.tree_viz import export_reasoning_tree
from braind.runtime import BrainRuntime

app = typer.Typer(help="LATTICE-BRAIN standalone reasoning, Portals, BOSS-Lite & memory sidecar.")

AGENT_SKILL_SNIPPET = """# LATTICE-BRAIN Agent Discipline
1. Start every non-trivial task with `brain_context_pack(project_id, thread_id, query)` to load Working Set, Hard NML Walls, Open Obligations, and LFL Dead Ends.
2. Before editing or proposing multi-step solutions, call `plr_goal_compile` (walls first, minimal floor, cheapest kill-test).
3. Record competing paths and refuted dead ends via `plr_branch_step` — never silently retry an LFL dead end.
4. For cross-domain transfers, validate with `portal_check` and `portal_transport` (always revalidate in the target domain).
5. Submit real evidence via `plr_witness_submit` and close via `plr_goal_close`. Never claim solved without passing the 0.80 Publish Gate.
"""


@app.command()
def init(
    home: Optional[Path] = typer.Option(None, help="Directory for config, brain.db, and working-set files."),
    emit_skill: bool = typer.Option(False, "--emit-skill", help="Print the 1-page agent instruction snippet."),
) -> None:
    """Initialize `~/.lattice-brain/`, starter config.yaml, SQLite DB, and print MCP client wiring."""
    target_home = (home or DEFAULT_HOME).expanduser().resolve()
    target_home.mkdir(parents=True, exist_ok=True)
    cfg_path = target_home / "config.yaml"
    example_cfg = Path(__file__).resolve().parents[2] / "config.example.yaml"
    if not cfg_path.exists():
        if example_cfg.exists():
            shutil.copyfile(example_cfg, cfg_path)
        else:
            cfg_path.write_text(
                f"storage:\n  db_path: {target_home / 'brain.db'}\n  working_set_root: {target_home / 'working-set'}\n",
                encoding="utf-8",
            )
    cfg = load_config(cfg_path)
    cfg.storage.db_path = str(target_home / "brain.db")
    cfg.storage.working_set_root = str(target_home / "working-set")
    runtime = BrainRuntime(cfg)
    mcp_snippet = {
        "mcpServers": {
            "lattice-brain": {
                "command": "braind",
                "args": ["mcp"],
            }
        }
    }
    typer.echo(f"Initialized LATTICE-BRAIN at {target_home}")
    typer.echo(f"SQLite DB: {runtime.store.db_path}")
    typer.echo("\nMCP Client Config (T3 Code / Claude Code / Codex / OpenHarness):")
    typer.echo(json.dumps(mcp_snippet, indent=2))
    if emit_skill:
        typer.echo("\n" + AGENT_SKILL_SNIPPET)


@app.command()
def mcp(
    transport: str = typer.Option("stdio", help="MCP transport: 'stdio' or 'streamable-http'."),
    config: Optional[Path] = typer.Option(None, "--config", help="Path to config.yaml"),
) -> None:
    """Run the LATTICE-BRAIN MCP server (Mode A sidecar)."""
    runtime = BrainRuntime(load_config(config))
    server = create_mcp_server(runtime)
    server.run(transport=transport)  # type: ignore[arg-type]


@app.command()
def status(
    as_json: bool = typer.Option(False, "--json", help="Emit machine-readable JSON status."),
    config: Optional[Path] = typer.Option(None, "--config", help="Path to config.yaml"),
) -> None:
    """Show live counts of goals, obligations, NML walls, branches, portals, memories, and dream proposals."""
    runtime = BrainRuntime(load_config(config))
    summary = runtime.store.summary_counts()
    if as_json:
        typer.echo(json.dumps(summary, indent=2, sort_keys=True))
    else:
        typer.echo(f"LATTICE-BRAIN ({summary['schema_version']}) — {summary['db_path']}")
        for key in ("goals", "obligations", "branches", "active_nml_walls", "portals", "memory_items", "kg_edges", "dream_proposals", "mcl_decisions"):
            typer.echo(f"  {key}: {summary[key]}")
        typer.echo(f"  run_events_total: {summary['run_events_total']}")


@app.command()
def doctor(
    config: Optional[Path] = typer.Option(None, "--config", help="Path to config.yaml"),
) -> None:
    """Verify SQLite WAL integrity, canonical CHECK schema parity, and Working Set paths."""
    cfg = load_config(config)
    runtime = BrainRuntime(cfg)
    with runtime.store.readonly() as conn:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        fk_on = conn.execute("PRAGMA foreign_keys").fetchone()[0]
        migrations = [
            r["version"]
            for r in conn.execute("SELECT version FROM schema_migrations ORDER BY applied_at ASC").fetchall()
        ]
    report = {
        "ok": integrity == "ok" and str(journal_mode).lower() == "wal" and int(fk_on) == 1 and bool(migrations),
        "integrity_check": integrity,
        "journal_mode": journal_mode,
        "foreign_keys": bool(fk_on),
        "applied_migrations": migrations,
        "canonical_enum_columns_guarded": len(CANONICAL_SQL_ENUMS),
        "db_path": str(runtime.store.db_path),
        "working_set_root": str(runtime.working_set.root),
        "config_path": str(config or DEFAULT_CONFIG_PATH),
    }
    typer.echo(json.dumps(report, indent=2, sort_keys=True))
    if not report["ok"]:
        raise typer.Exit(code=1)


@app.command()
def dream(
    project_id: str = typer.Argument(..., help="Project ID to scan for proposal-only Idle Dreaming-Lite."),
    config: Optional[Path] = typer.Option(None, "--config", help="Path to config.yaml"),
) -> None:
    """Run read-only Idle Dreaming-Lite scan and queue reviewable proposals (never auto-mutates memory)."""
    runtime = BrainRuntime(load_config(config))
    res = runtime.dreaming.run_scan(project_id=project_id)
    typer.echo(json.dumps(res, indent=2, sort_keys=True))


@app.command("install-skills")
def install_skills(
    target: Optional[Path] = typer.Option(
        None,
        "--target",
        help="Destination skills directory (if omitted, installs to ~/.agents/skills, ~/.gemini/config/skills, and ~/.claude/skills).",
    ),
) -> None:
    """Install the interactive `/lattice-brain` workflow skill for T3 Code, Codex, Grok, Cursor, Antigravity, and Claude."""
    src_skill = Path(__file__).resolve().parents[2] / "skills" / "lattice-brain" / "SKILL.md"
    if not src_skill.exists():
        typer.echo(f"Bundled skill not found at {src_skill}", err=True)
        raise typer.Exit(code=1)
    if target is not None:
        dest_dirs = [target.expanduser().resolve()]
    else:
        home = Path.home()
        dest_dirs = [
            (home / ".agents" / "skills" / "lattice-brain").resolve(),
            (home / ".gemini" / "config" / "skills" / "lattice-brain").resolve(),
            (home / ".claude" / "skills" / "lattice-brain").resolve(),
        ]
    for dest_dir in dest_dirs:
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_file = dest_dir / "SKILL.md"
        shutil.copyfile(src_skill, dest_file)
        typer.echo(f"Installed /lattice-brain skill to {dest_file}")


@app.command("render-tree")
def render_tree(
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Project ID (defaults to latest active/paused goal if omitted)."),
    goal: Optional[str] = typer.Option(None, "--goal", "-g", help="Specific Goal ID to visualize."),
    view: str = typer.Option("tree", "--view", "-v", help="Visualization view: 'tree' (full scrubber), 'current' (live frontier HUD + memory), 'memory' (memory snapshot), 'takeover' (ingestion card), or 'status' (state update pulse)."),
    actor: str = typer.Option("", "--actor", help="Optional current actor/provider label for the takeover card."),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Output HTML path (defaults to ~/.lattice-brain/visuals/<project>_<goal>_<view>.html)."),
    as_json: bool = typer.Option(False, "--json", help="Emit structured JSON summary (including html_path)."),
    config: Optional[Path] = typer.Option(None, "--config", help="Path to config.yaml"),
) -> None:
    """Export interactive LATTICE-BRAIN visuals: Reasoning Tree (`tree`), Live Frontier HUD (`current`), Memory Snapshot (`memory`), or Takeover Card (`takeover`)."""
    runtime = BrainRuntime(load_config(config))
    mode = (view or "tree").strip().lower()
    try:
        if mode in ("current", "frontier", "memory", "takeover", "status", "update"):
            res = export_current_snapshot(
                runtime.store,
                working_set=runtime.working_set,
                mcl=runtime.mcl,
                project_id=project,
                goal_id=goal,
                initial_tab="frontier" if mode == "current" else mode,
                actor=actor,
                output_path=out,
                include_html=False,
            )
        elif mode == "tree":
            res = export_reasoning_tree(
                runtime.store,
                project_id=project,
                goal_id=goal,
                output_path=out,
                include_html=False,
            )
        else:
            raise ValueError(f"Unknown --view {view!r}; expected 'tree', 'current', 'memory', 'takeover', or 'status'")
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc

    if as_json:
        typer.echo(json.dumps(res, indent=2, sort_keys=True))
    else:
        s = res["summary"]
        if mode in ("current", "frontier", "memory", "takeover", "status", "update"):
            typer.echo(f"Rendered Live Cockpit ({res['view']}): {res['html_path']}")
            typer.echo(
                f"  project: {res['project_id']} | goal: {res['goal_id'] or 'none'} | open: {s['open_obligations']} "
                f"| walls: {s['hard_walls']} | working_set: {s['working_set_files']} | kg: {s['kg_active']} | memories: {s['active_memories']} | dreams: {s['dreams_pending']}"
            )
        else:
            typer.echo(f"Rendered Reasoning Tree-Grid: {res['html_path']}")
            typer.echo(
                f"  goal: {res['goal_id']} ({res['project_id']}) | discharged: {s['discharged']}/{s['total_obligations']} "
                f"| walls: {s['hard_walls']} | LFL: {s['lfl_dead_ends']} | portals: {s['portals']} | steps: {s['step_count']}"
            )


@app.command("serve-events")
def serve_events(
    host: str = typer.Option("127.0.0.1", help="Bind host (loopback default)."),
    port: int = typer.Option(7421, help="Bind port."),
    config: Optional[Path] = typer.Option(None, "--config", help="Path to config.yaml"),
) -> None:
    """Serve local HTTP `/health`, `/api/status`, `/api/events` (JSON & SSE), `/tree`, and `/api/tree`."""
    runtime = BrainRuntime(load_config(config))
    srv = create_telemetry_server(runtime, host=host, port=port)
    typer.echo(f"Serving LATTICE-BRAIN telemetry on http://{host}:{port} (/health, /api/status, /api/events, /tree, /api/tree)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.server_close()


if __name__ == "__main__":
    app()
