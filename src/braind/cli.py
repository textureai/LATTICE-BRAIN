"""Command-line entrypoint for LATTICE (`braind` / `lattice`)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Optional

import typer

from braind.config import DEFAULT_CONFIG_PATH, DEFAULT_HOME, load_config
from braind.constants import CANONICAL_SQL_ENUMS
from braind.host_setup import inspect_host_configs, resolve_braind_binary, setup_hosts as run_setup_hosts
from braind.mcp_server.server import create_mcp_server
from braind.observability.http_server import create_telemetry_server
from braind.observability.panel_viz import (
    export_audit_panel,
    export_diagnostics_panel,
    export_diff_guard_panel,
    export_dream_panel,
)
from braind.observability.snapshot_viz import export_current_snapshot, export_master_rules, export_todo_board
from braind.observability.tree_viz import export_reasoning_tree
from braind.portability import export_project_bundle, import_project_bundle, render_pr_audit_markdown
from braind.runtime import BrainRuntime
from braind.verifiers.diff_guard import check_diff_against_project, install_git_pre_commit_hook

app = typer.Typer(help="LATTICE standalone reasoning, Portals, BOSS-Lite & memory sidecar.")

AGENT_SKILL_SNIPPET = """# LATTICE Agent Discipline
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
    """Initialize `~/.lattice/`, starter config.yaml, SQLite DB, and print MCP client wiring."""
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
            "lattice": {
                "command": "braind",
                "args": ["mcp"],
            }
        }
    }
    typer.echo(f"Initialized LATTICE at {target_home}")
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
    """Run the LATTICE MCP server (Mode A sidecar)."""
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
        typer.echo(f"LATTICE ({summary['schema_version']}) — {summary['db_path']}")
        for key in ("goals", "obligations", "branches", "active_nml_walls", "portals", "memory_items", "kg_edges", "dream_proposals", "mcl_decisions"):
            typer.echo(f"  {key}: {summary[key]}")
        typer.echo(f"  run_events_total: {summary['run_events_total']}")


@app.command()
def doctor(
    panel: bool = typer.Option(False, "--panel", help="Export interactive Host & Engine Diagnostics HTML panel."),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Optional output path for the diagnostics HTML panel."),
    config: Optional[Path] = typer.Option(None, "--config", help="Path to config.yaml"),
) -> None:
    """Verify SQLite WAL integrity, canonical CHECK schema parity, embedding engine, and MCP host wiring."""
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
    braind_bin = resolve_braind_binary()
    emb_diag = runtime.memory.embedder.diagnostics()
    hosts = inspect_host_configs(expected_command=braind_bin)
    report: dict[str, object] = {
        "ok": integrity == "ok" and str(journal_mode).lower() == "wal" and int(fk_on) == 1 and bool(migrations),
        "integrity_check": integrity,
        "journal_mode": journal_mode,
        "foreign_keys": bool(fk_on),
        "applied_migrations": migrations,
        "canonical_enum_columns_guarded": len(CANONICAL_SQL_ENUMS),
        "db_path": str(runtime.store.db_path),
        "working_set_root": str(runtime.working_set.root),
        "config_path": str(config or DEFAULT_CONFIG_PATH),
        "embeddings": emb_diag,
        "hosts_wired": sum(1 for h in hosts if h["configured"]),
        "hosts_total": len(hosts),
    }
    if panel:
        diag = {
            "braind_bin": braind_bin,
            "hosts": hosts,
            "embeddings": emb_diag,
            "db": runtime.store.summary_counts(),
        }
        target = out or (DEFAULT_HOME / "visuals" / "diagnostics.html")
        report["html_path"] = str(export_diagnostics_panel(diag, target))
    typer.echo(json.dumps(report, indent=2, sort_keys=True))
    if not report["ok"]:
        raise typer.Exit(code=1)


@app.command()
def dream(
    project_id: Optional[str] = typer.Argument(None, help="Project ID to scan or filter proposals."),
    review: bool = typer.Option(False, "--review", help="List Dreaming proposals without running a new scan."),
    approve: Optional[str] = typer.Option(None, "--approve", help="Approve a pending proposal_id (promotes memory_candidate to canonical memory)."),
    reject: Optional[str] = typer.Option(None, "--reject", help="Reject a pending proposal_id."),
    panel: bool = typer.Option(True, "--panel/--no-panel", help="Export interactive Idle Dreaming Review HTML panel."),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Output path for the Dreaming Review HTML panel."),
    config: Optional[Path] = typer.Option(None, "--config", help="Path to config.yaml"),
) -> None:
    """Idle Dreaming-Lite scan & review cockpit (proposal-only; exports interactive HTML panel)."""
    runtime = BrainRuntime(load_config(config))
    last_action: dict[str, object] | None = None
    try:
        if approve:
            last_action = runtime.dreaming.review_proposal(approve, approve=True, actor="cli_operator")
        elif reject:
            last_action = runtime.dreaming.review_proposal(reject, approve=False, actor="cli_operator")
        elif not review and project_id:
            last_action = runtime.dreaming.run_scan(project_id=project_id)
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc

    board = runtime.dreaming.get_dream_board(project_id=project_id)
    payload: dict[str, object] = {"action_result": last_action, "board": board}
    if panel:
        slug = project_id or "all"
        target = out or (DEFAULT_HOME / "visuals" / f"{slug}_dream_review.html")
        payload["html_path"] = str(export_dream_panel(board, target, last_action=last_action))
    typer.echo(json.dumps(payload, indent=2, sort_keys=True))


@app.command("verify-cmd")
def verify_cmd(
    goal_id: str = typer.Argument(..., help="Goal ID owning the obligation."),
    obligation_id: str = typer.Argument(..., help="Obligation ID to verify."),
    command: list[str] = typer.Argument(..., help="Verification command argv (pass after `--`)."),
    cwd: Optional[Path] = typer.Option(None, "--cwd", help="Working directory / git repo root for command & code fingerprinting."),
    watch: Optional[list[str]] = typer.Option(None, "--watch", "-w", help="Watched file paths to bind SHA-256 staleness fingerprints."),
    timeout: float = typer.Option(60.0, "--timeout", help="Command timeout in seconds."),
    config: Optional[Path] = typer.Option(None, "--config", help="Path to config.yaml"),
) -> None:
    """Execute a verification command inside `braind` and mint an unforgeable `server_executed` witness."""
    runtime = BrainRuntime(load_config(config))
    res = runtime.plr.verify_command(
        goal_id=goal_id,
        obligation_id=obligation_id,
        argv=list(command),
        cwd=str(cwd.expanduser().resolve()) if cwd else None,
        watch_paths=list(watch) if watch else None,
        timeout_s=timeout,
    )
    typer.echo(json.dumps(res, indent=2, sort_keys=True))
    if res.get("verdict") != "verified":
        raise typer.Exit(code=1)


@app.command("check-diff")
def check_diff(
    project: str = typer.Option(..., "--project", "-p", help="Project ID whose active Hard NML walls should be enforced."),
    repo: Path = typer.Option(Path("."), "--repo", "-r", help="Git repository path."),
    staged: bool = typer.Option(False, "--staged", help="Inspect staged git diff (`git diff --cached`)."),
    base: Optional[str] = typer.Option(None, "--base", help="Optional git base ref to diff against (e.g. HEAD~1 or main)."),
    goal: Optional[str] = typer.Option(None, "--goal", "-g", help="Optional goal ID filter for walls."),
    claim_truth: bool = typer.Option(True, "--claim-truth/--no-claim-truth", help="Also run multi-language Claim-Truth checks on modified files."),
    panel: bool = typer.Option(True, "--panel/--no-panel", help="Export interactive Diff Guard HTML panel."),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Output path for the Diff Guard HTML panel."),
    config: Optional[Path] = typer.Option(None, "--config", help="Path to config.yaml"),
) -> None:
    """Scan git diff against active Hard NML walls + multi-language Claim-Truth checks (exits non-zero on violation)."""
    runtime = BrainRuntime(load_config(config))
    report = check_diff_against_project(
        runtime.store,
        project_id=project,
        repo_path=repo,
        staged=staged,
        base_ref=base,
        goal_id=goal,
        run_claim_truth=claim_truth,
    )
    if panel:
        target = out or (DEFAULT_HOME / "visuals" / f"{project}_diff_guard.html")
        report["html_path"] = str(export_diff_guard_panel(report, target))
    typer.echo(json.dumps(report, indent=2, sort_keys=True))
    if not report["passed"]:
        raise typer.Exit(code=1)


@app.command("install-hook")
def install_hook(
    project: str = typer.Option(..., "--project", "-p", help="Project ID for the pre-commit Hard NML diff guard."),
    repo: Path = typer.Option(Path("."), "--repo", "-r", help="Git repository path."),
    force: bool = typer.Option(False, "--force", help="Overwrite an existing unmanaged pre-commit hook (creates a .bak backup)."),
) -> None:
    """Install a git pre-commit hook enforcing `braind check-diff --staged`."""
    try:
        res = install_git_pre_commit_hook(repo, project_id=project, force=force)
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps(res, indent=2, sort_keys=True))


@app.command("setup-hosts")
def setup_hosts_cmd(
    hosts: Optional[list[str]] = typer.Option(None, "--host", help="Specific host(s) to configure (codex, grok, cursor, antigravity, gemini_cli, claude). Defaults to auto-detected hosts."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview changes without modifying host configs."),
    probe: bool = typer.Option(True, "--probe/--no-probe", help="Run a live stdio MCP initialize + tools/list handshake probe."),
    skills: bool = typer.Option(True, "--skills/--no-skills", help="Also install `/lattice` skills to all host skill folders."),
    panel: bool = typer.Option(True, "--panel/--no-panel", help="Export interactive Host & Engine Diagnostics HTML panel."),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Output path for Diagnostics HTML panel."),
    config: Optional[Path] = typer.Option(None, "--config", help="Path to config.yaml"),
) -> None:
    """One-command host onboarding: backup & wire MCP configs, validate syntax, probe stdio MCP, and install skills."""
    res = run_setup_hosts(hosts=hosts, dry_run=dry_run, run_probe=probe)
    if skills and not dry_run:
        src_skill = Path(__file__).resolve().parents[2] / "skills" / "lattice" / "SKILL.md"
        installed_skills: list[str] = []
        if src_skill.exists():
            home = Path.home()
            dest_dirs = [
                home / ".agents" / "skills" / "lattice",
                home / ".gemini" / "config" / "skills" / "lattice",
                home / ".claude" / "skills" / "lattice",
            ]
            t3_antigravity_root = home / ".t3" / "userdata" / "providers" / "antigravity"
            if t3_antigravity_root.exists():
                for cfg_skills in t3_antigravity_root.glob("*/config/skills"):
                    dest_dirs.append(cfg_skills / "lattice")
            unique_dirs = list(dict.fromkeys(d.resolve() for d in dest_dirs))
            for dest_dir in unique_dirs:
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest_file = dest_dir / "SKILL.md"
                shutil.copyfile(src_skill, dest_file)
                installed_skills.append(str(dest_file))
        res["installed_skills"] = installed_skills
    if panel:
        runtime = BrainRuntime(load_config(config))
        diag = {
            "braind_bin": res["braind_bin"],
            "hosts": res["hosts"],
            "embeddings": runtime.memory.embedder.diagnostics(),
            "db": runtime.store.summary_counts(),
            "mcp_probe": res.get("mcp_probe"),
        }
        target = out or (DEFAULT_HOME / "visuals" / "diagnostics.html")
        res["html_path"] = str(export_diagnostics_panel(diag, target))
    typer.echo(json.dumps(res, indent=2, sort_keys=True))


@app.command("reindex-embeddings")
def reindex_embeddings(
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Optional project ID filter (default: all active memories)."),
    config: Optional[Path] = typer.Option(None, "--config", help="Path to config.yaml"),
) -> None:
    """Re-embed all active memories using the configured offline semantic embedding engine (`local_onnx`/`ollama`/`local_hash`)."""
    runtime = BrainRuntime(load_config(config))
    res = runtime.memory.reindex_embeddings(project_id=project)
    typer.echo(json.dumps(res, indent=2, sort_keys=True))


@app.command("export")
def export_cmd(
    project: str = typer.Option(..., "--project", "-p", help="Project ID to export."),
    goal: Optional[str] = typer.Option(None, "--goal", "-g", help="Optional single Goal ID to export."),
    fmt: str = typer.Option("markdown", "--format", "-f", help="Output format: 'markdown' (PR audit), 'json' (portable bundle), or 'html' (audit panel)."),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Write export output to a file path."),
    panel: bool = typer.Option(True, "--panel/--no-panel", help="Also export the interactive Epistemic PR Audit HTML panel."),
    config: Optional[Path] = typer.Option(None, "--config", help="Path to config.yaml"),
) -> None:
    """Export a portable JSON bundle, GitHub PR Audit Markdown summary, and interactive PR Audit HTML panel."""
    runtime = BrainRuntime(load_config(config))
    bundle = export_project_bundle(runtime.store, project_id=project, goal_id=goal)
    mode = (fmt or "markdown").strip().lower()

    panel_path: Optional[Path] = None
    if panel or mode == "html":
        p_target = (out if (mode == "html" and out) else (DEFAULT_HOME / "visuals" / f"{project}_pr_audit.html"))
        panel_path = export_audit_panel(bundle, p_target)

    if mode == "json":
        rendered = json.dumps(bundle, indent=2, sort_keys=True)
        if out:
            out.expanduser().resolve().write_text(rendered, encoding="utf-8")
            typer.echo(json.dumps({"written": str(out.expanduser().resolve()), "bundle_sha256": bundle["bundle_sha256"], "html_path": str(panel_path) if panel_path else None}, indent=2))
        else:
            typer.echo(rendered)
    elif mode == "html":
        typer.echo(json.dumps({"html_path": str(panel_path), "bundle_sha256": bundle["bundle_sha256"], "counts": bundle["counts"]}, indent=2))
    else:
        md = render_pr_audit_markdown(bundle)
        if out:
            out.expanduser().resolve().write_text(md, encoding="utf-8")
            typer.echo(json.dumps({"written": str(out.expanduser().resolve()), "bundle_sha256": bundle["bundle_sha256"], "html_path": str(panel_path) if panel_path else None}, indent=2))
        else:
            typer.echo(md)
            if panel_path:
                typer.echo(f"\nAudit Panel: {panel_path}", err=True)


@app.command("import")
def import_cmd(
    bundle_file: Path = typer.Argument(..., help="Path to portable JSON bundle exported by `braind export --format json`."),
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Optional target project_id override."),
    config: Optional[Path] = typer.Option(None, "--config", help="Path to config.yaml"),
) -> None:
    """Idempotently import a portable LATTICE JSON bundle into the local SQLite store."""
    runtime = BrainRuntime(load_config(config))
    try:
        bundle = json.loads(bundle_file.expanduser().resolve().read_text(encoding="utf-8"))
        res = import_project_bundle(runtime.store, runtime.memory, bundle, target_project_id=project)
    except (OSError, ValueError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps(res, indent=2, sort_keys=True))


@app.command("install-skills")
def install_skills(
    target: Optional[Path] = typer.Option(
        None,
        "--target",
        help="Destination skills directory (if omitted, installs to ~/.agents/skills, ~/.gemini/config/skills, and ~/.claude/skills).",
    ),
) -> None:
    """Install the interactive `/lattice` workflow skill for T3 Code, Codex, Grok, Cursor, Antigravity, and Claude."""
    src_skill = Path(__file__).resolve().parents[2] / "skills" / "lattice" / "SKILL.md"
    if not src_skill.exists():
        typer.echo(f"Bundled skill not found at {src_skill}", err=True)
        raise typer.Exit(code=1)
    if target is not None:
        dest_dirs = [target.expanduser().resolve()]
    else:
        home = Path.home()
        dest_dirs = [
            (home / ".agents" / "skills" / "lattice").resolve(),
            (home / ".gemini" / "config" / "skills" / "lattice").resolve(),
            (home / ".claude" / "skills" / "lattice").resolve(),
        ]
        t3_antigravity_root = home / ".t3" / "userdata" / "providers" / "antigravity"
        if t3_antigravity_root.exists():
            for cfg_skills in t3_antigravity_root.glob("*/config/skills"):
                dest_dirs.append((cfg_skills / "lattice").resolve())
        dest_dirs = list(dict.fromkeys(dest_dirs))
    for dest_dir in dest_dirs:
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_file = dest_dir / "SKILL.md"
        shutil.copyfile(src_skill, dest_file)
        typer.echo(f"Installed /lattice skill to {dest_file}")


@app.command("todo")
def todo(
    item: Optional[str] = typer.Argument(None, help="Optional to-do item text to add. Omit to show the project's To-Do list."),
    project: str = typer.Option(..., "--project", "-p", help="Project ID owning the To-Do list."),
    priority: str = typer.Option("normal", "--priority", help="Priority when adding: low, normal, high, urgent."),
    notes: str = typer.Option("", "--notes", help="Optional notes for a new to-do item."),
    by: str = typer.Option("user", "--by", help="Author label (e.g. 'user', 'antigravity', 'claude', 'codex')."),
    done: Optional[str] = typer.Option(None, "--done", help="Mark a to-do item done (by todo_id or matching title text)."),
    start: Optional[str] = typer.Option(None, "--start", help="Mark a to-do item in_progress (by todo_id or matching title text)."),
    delete: Optional[str] = typer.Option(None, "--delete", help="Delete a to-do item (by todo_id or matching title text)."),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Optional HTML board output path."),
    as_json: bool = typer.Option(False, "--json", help="Emit machine-readable JSON output."),
    config: Optional[Path] = typer.Option(None, "--config", help="Path to config.yaml"),
) -> None:
    """Show or update a project's shared To-Do List (`braind todo -p <project> [item]`)."""
    runtime = BrainRuntime(load_config(config))
    last_action: dict[str, object] | None = None
    try:
        if done:
            upd = runtime.todos.update_todo(done, project_id=project, status="done")
            last_action = {"action": "done", "item": upd, "message": f"Completed: {upd['title']}"}
        elif start:
            upd = runtime.todos.update_todo(start, project_id=project, status="in_progress")
            last_action = {"action": "start", "item": upd, "message": f"Started: {upd['title']}"}
        elif delete:
            rem = runtime.todos.delete_todo(delete, project_id=project)
            last_action = {"action": "delete", "item": rem, "message": f"Removed: {rem['title']}"}
        elif item:
            added = runtime.todos.add_todo(
                project_id=project,
                title=item,
                notes=notes,
                priority=priority,
                added_by=by,
            )
            last_action = {"action": "add", "item": added, "message": f"Added ({added['priority']}, by {added['added_by']}): {added['title']}"}
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc

    res = export_todo_board(runtime.store, project_id=project, last_action=last_action, output_path=out, include_html=False)
    if as_json:
        typer.echo(json.dumps(res, indent=2, sort_keys=True))
    else:
        c = res["counts"]
        if last_action:
            typer.echo(str(last_action["message"]))
        typer.echo(f"Rendered To-Do Board ({project}): {res['html_path']}")
        typer.echo(f"  open: {c['open']} | in_progress: {c['in_progress']} | done: {c['done']} | total: {c['total']}")


@app.command("rules")
def rules(
    statement: Optional[str] = typer.Argument(None, help="Optional new master rule statement to add. Omit to show active rules."),
    scope: str = typer.Option("global", "--scope", help="Rule scope: 'global' (all projects) or 'project'."),
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Project ID (optional for viewing global+project; required when --scope project)."),
    enforcement: str = typer.Option("must", "--enforcement", "-e", help="Rule enforcement: 'must', 'avoid', or 'prefer'."),
    category: str = typer.Option("general", "--category", help="Optional category tag (e.g. code, verification, style, safety)."),
    remove: Optional[str] = typer.Option(None, "--remove", help="Remove a rule by rule_id, #number, or matching phrase."),
    restore: Optional[str] = typer.Option(None, "--restore", help="Restore a previously removed rule."),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Optional HTML card output path."),
    as_json: bool = typer.Option(False, "--json", help="Emit machine-readable JSON output."),
    config: Optional[Path] = typer.Option(None, "--config", help="Path to config.yaml"),
) -> None:
    """Show, add, or remove standing Master Rules enforced on every goal (`braind rules [new rule]`)."""
    runtime = BrainRuntime(load_config(config))
    last_action: dict[str, object] | None = None
    try:
        if remove:
            rem = runtime.rules.remove_rule(remove, project_id=project)
            last_action = {"action": "remove", "rule": rem, "message": f"Removed rule ({rem['rule_id']}): {rem['statement']}"}
        elif restore:
            rest = runtime.rules.restore_rule(restore, project_id=project)
            last_action = {"action": "restore", "rule": rest, "message": f"Restored rule ({rest['rule_id']}): {rest['statement']}"}
        elif statement:
            added = runtime.rules.add_rule(
                statement=statement,
                scope=scope,
                project_id=project,
                enforcement=enforcement,
                category=category,
                added_by="user",
            )
            last_action = {
                "action": "add",
                "rule": added,
                "message": f"Added {added['enforcement'].upper()} rule ({added['scope']}): {added['statement']}",
            }
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc

    res = export_master_rules(runtime.store, project_id=project, last_action=last_action, output_path=out, include_html=False)
    if as_json:
        typer.echo(json.dumps(res, indent=2, sort_keys=True))
    else:
        c = res["counts"]
        if last_action:
            typer.echo(str(last_action["message"]))
        typer.echo(f"Rendered Master Rules Card: {res['html_path']}")
        typer.echo(f"  active: {c['total_active']} (global: {c['global']}, project: {c['project']} | must: {c['must']}, avoid: {c['avoid']}, prefer: {c['prefer']})")


@app.command("render-tree")
def render_tree(
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Project ID (defaults to latest active/paused goal if omitted)."),
    goal: Optional[str] = typer.Option(None, "--goal", "-g", help="Specific Goal ID to visualize."),
    view: str = typer.Option("tree", "--view", "-v", help="Visualization view: 'tree', 'current', 'memory', 'takeover', 'kickoff', 'revise', 'todo', 'rules', 'status', 'help', 'dream', 'audit', or 'diagnostics'."),
    actor: str = typer.Option("", "--actor", help="Optional current actor/provider label for the takeover card."),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Output HTML path (defaults to ~/.lattice/visuals/<project>_<goal>_<view>.html)."),
    as_json: bool = typer.Option(False, "--json", help="Emit structured JSON summary (including html_path)."),
    config: Optional[Path] = typer.Option(None, "--config", help="Path to config.yaml"),
) -> None:
    """Export interactive LATTICE visuals: tree, current, memory, takeover, status, kickoff, revise, todo, rules, help, dream, audit, or diagnostics."""
    runtime = BrainRuntime(load_config(config))
    mode = (view or "tree").strip().lower()
    try:
        if mode == "dream":
            board = runtime.dreaming.get_dream_board(project_id=project)
            target = out or (DEFAULT_HOME / "visuals" / f"{project or 'all'}_dream_review.html")
            html_file = export_dream_panel(board, target)
            res = {"view": "dream", "project_id": project, "html_path": str(html_file), "summary": board["by_status"]}
        elif mode == "audit":
            if not project:
                raise ValueError("--view audit requires --project <project_id>")
            bundle = export_project_bundle(runtime.store, project_id=project, goal_id=goal, record_event=False)
            target = out or (DEFAULT_HOME / "visuals" / f"{project}_pr_audit.html")
            html_file = export_audit_panel(bundle, target)
            res = {"view": "audit", "project_id": project, "html_path": str(html_file), "summary": bundle["counts"]}
        elif mode == "diagnostics":
            braind_bin = resolve_braind_binary()
            diag = {
                "braind_bin": braind_bin,
                "hosts": inspect_host_configs(expected_command=braind_bin),
                "embeddings": runtime.memory.embedder.diagnostics(),
                "db": runtime.store.summary_counts(),
            }
            target = out or (DEFAULT_HOME / "visuals" / "diagnostics.html")
            html_file = export_diagnostics_panel(diag, target)
            res = {"view": "diagnostics", "html_path": str(html_file), "summary": {"hosts": len(diag["hosts"]), "backend": diag["embeddings"]["active_backend"]}}
        elif mode in ("current", "frontier", "memory", "takeover", "kickoff", "goal", "revise", "todo", "rules", "status", "update", "help"):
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
            raise ValueError(
                f"Unknown --view {view!r}; expected 'tree', 'current', 'memory', 'takeover', 'kickoff', 'revise', 'todo', 'rules', 'status', 'help', 'dream', 'audit', or 'diagnostics'"
            )
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc

    if as_json:
        typer.echo(json.dumps(res, indent=2, sort_keys=True))
    else:
        s = res.get("summary") or res.get("counts") or {}
        if mode in ("help", "dream", "audit", "diagnostics", "todo", "rules"):
            typer.echo(f"Rendered {mode.title()} Panel: {res['html_path']}")
        elif mode in ("current", "frontier", "memory", "takeover", "kickoff", "goal", "revise", "status", "update"):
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
    typer.echo(f"Serving LATTICE telemetry on http://{host}:{port} (/health, /api/status, /api/events, /tree, /api/tree)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.server_close()


if __name__ == "__main__":
    app()
