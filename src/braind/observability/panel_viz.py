"""Zero-dependency interactive Cockpit HTML Panels for Dreaming, Diff Guard, PR Audit, and Diagnostics.

Matches the exact CSS custom-property design system of `snapshot_viz.py` so every panel renders
natively inside T3 Code (`html_preview`/`html_render`), Cursor, and standalone browsers with zero CDN deps.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from braind.portability import render_pr_audit_markdown


def _safe_json(obj: Any) -> str:
    """Escape `</` so embedded JSON payloads can never break out of `<script>` tags."""
    return json.dumps(obj, sort_keys=True).replace("</", "<\\/")


_BASE_CSS = """
  * { box-sizing: border-box; }
  html, body {
    margin: 0;
    padding: 0;
    font-family: var(--font-sans, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif);
    color: var(--foreground, #f4f4f5);
    background: transparent;
  }
  .shell {
    width: 100%;
    background: var(--card, #18181b);
    border: 1px solid var(--border, #27272a);
    border-top: 3px solid var(--accent, var(--primary, #3b82f6));
    border-radius: var(--radius, 10px);
    padding: 16px;
    display: flex;
    flex-direction: column;
    gap: 13px;
  }
  .hdr-top {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }
  .kicker {
    font-family: var(--font-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
    font-size: 10.5px;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--accent, var(--primary, #3b82f6));
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .dot {
    width: 7px;
    height: 7px;
    border-radius: 999px;
    background: var(--accent, var(--primary, #3b82f6));
    display: inline-block;
  }
  .title {
    margin: 2px 0 0 0;
    font-size: 16px;
    font-weight: 700;
    letter-spacing: -0.01em;
  }
  .subtitle {
    font-size: 12.5px;
    line-height: 1.45;
    color: var(--muted-foreground, #a1a1aa);
    margin: 3px 0 0 0;
  }
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
    align-items: center;
  }
  .pill {
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 10px;
    padding: 2px 8px;
    border-radius: 999px;
    border: 1px solid var(--border, #3f3f46);
    background: var(--secondary, #27272a);
    color: var(--foreground, #f4f4f5);
    white-space: nowrap;
  }
  .pill.ok { border-color: var(--success, #22c55e); color: var(--success, #22c55e); }
  .pill.warn { border-color: var(--warning, #f59e0b); color: var(--warning, #f59e0b); }
  .pill.err { border-color: var(--destructive, #ef4444); color: var(--destructive, #ef4444); }
  .pill.info { border-color: var(--info, #3b82f6); color: var(--info, #3b82f6); }
  .pill.portal { border-color: var(--chart-4, #a855f7); color: var(--chart-4, #a855f7); }
  .kpi-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
    gap: 8px;
  }
  .kpi {
    background: var(--secondary, #27272a);
    border: 1px solid var(--border, #3f3f46);
    border-radius: calc(var(--radius, 10px) - 3px);
    padding: 9px 11px;
  }
  .kpi-label {
    font-size: 10px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--muted-foreground, #a1a1aa);
  }
  .kpi-val {
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 18px;
    font-weight: 700;
    margin-top: 2px;
  }
  .tabs {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    border-bottom: 1px solid var(--border, #27272a);
    padding-bottom: 8px;
  }
  .tab {
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 11px;
    padding: 5px 10px;
    border-radius: 7px;
    border: 1px solid var(--border, #3f3f46);
    background: transparent;
    color: var(--muted-foreground, #a1a1aa);
    cursor: pointer;
  }
  .tab.active {
    background: var(--secondary, #27272a);
    color: var(--foreground, #f4f4f5);
    border-color: var(--accent, var(--primary, #3b82f6));
  }
  .list {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .card {
    background: var(--secondary, #27272a);
    border: 1px solid var(--border, #3f3f46);
    border-left: 3px solid var(--info, #3b82f6);
    border-radius: calc(var(--radius, 10px) - 3px);
    padding: 10px 12px;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .card.ok { border-left-color: var(--success, #22c55e); }
  .card.warn { border-left-color: var(--warning, #f59e0b); }
  .card.err { border-left-color: var(--destructive, #ef4444); }
  .card.portal { border-left-color: var(--chart-4, #a855f7); }
  .card-top {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
  }
  .card-title {
    font-size: 13px;
    font-weight: 600;
  }
  .meta {
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 11px;
    color: var(--muted-foreground, #a1a1aa);
  }
  .body-text {
    font-size: 12.5px;
    line-height: 1.45;
    color: var(--foreground, #e4e4e7);
  }
  .code-box {
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 11px;
    background: rgba(0, 0, 0, 0.28);
    border: 1px solid var(--border, #3f3f46);
    border-radius: 6px;
    padding: 8px 10px;
    overflow-x: auto;
    white-space: pre-wrap;
    word-break: break-word;
    color: var(--foreground, #f4f4f5);
  }
  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    align-items: center;
  }
  .btn {
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 11px;
    padding: 4px 10px;
    border-radius: 6px;
    border: 1px solid var(--border, #3f3f46);
    background: var(--card, #18181b);
    color: var(--foreground, #f4f4f5);
    cursor: pointer;
  }
  .btn.ok { border-color: var(--success, #22c55e); color: var(--success, #22c55e); }
  .btn.err { border-color: var(--destructive, #ef4444); color: var(--destructive, #ef4444); }
  .empty {
    text-align: center;
    padding: 20px 12px;
    color: var(--muted-foreground, #a1a1aa);
    font-size: 12.5px;
    border: 1px dashed var(--border, #3f3f46);
    border-radius: 8px;
  }
  .search {
    width: 100%;
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 11.5px;
    padding: 6px 10px;
    border-radius: 7px;
    border: 1px solid var(--border, #3f3f46);
    background: var(--secondary, #27272a);
    color: var(--foreground, #f4f4f5);
  }
  table.tbl {
    width: 100%;
    border-collapse: collapse;
    font-size: 12px;
  }
  table.tbl th, table.tbl td {
    text-align: left;
    padding: 7px 8px;
    border-bottom: 1px solid var(--border, #27272a);
  }
  table.tbl th {
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 10px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--muted-foreground, #a1a1aa);
  }
"""


def _wrap_html(title: str, accent: str, body_html: str, script_js: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>{title}</title>
<style>
  :root {{ --accent: {accent}; }}
{_BASE_CSS}
</style>
</head>
<body>
<div class="shell">
{body_html}
</div>
<script>
function esc(s) {{
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}}
{script_js}
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# 1. Idle Dreaming Review Panel
# ---------------------------------------------------------------------------

def render_dream_panel_html(
    board: dict[str, Any],
    *,
    last_action: dict[str, Any] | None = None,
    interactive_api: bool = False,
) -> str:
    """Render an interactive Idle Dreaming Review Cockpit panel matching `snapshot_viz.py`."""
    payload = {
        "board": board,
        "last_action": last_action,
        "interactive_api": interactive_api,
    }
    scope_label = board.get("project_id") or "all projects"
    body = f"""
  <div class="hdr-top">
    <div>
      <div class="kicker"><span class="dot"></span>LATTICE-BRAIN · IDLE DREAMING REVIEW</div>
      <div class="title">Dream Proposal Queue — {scope_label}</div>
      <div class="subtitle">Read-only evidence synthesis. Proposals NEVER auto-mutate canonical memory until explicitly approved.</div>
    </div>
    <div class="chips" id="hdr-chips"></div>
  </div>
  <div id="action-banner"></div>
  <div class="kpi-grid" id="kpis"></div>
  <div class="tabs" id="tabs"></div>
  <input class="search" id="q" placeholder="Filter proposals by title, project, kind, or proposal_id..." />
  <div class="list" id="cards"></div>
"""
    script = f"""
const DATA = {_safe_json(payload)};
let activeTab = "all";
let query = "";

function kindTone(kind) {{
  if (kind === "memory_candidate") return "ok";
  if (kind === "contradiction_boundary") return "err";
  if (kind === "portal_candidate") return "portal";
  return "info";
}}

function statusTone(st) {{
  if (st === "pending") return "warn";
  if (st === "approved") return "ok";
  if (st === "rejected") return "err";
  return "info";
}}

function payloadPreview(p) {{
  const pl = p.payload || {{}};
  if (pl.content_text) return pl.content_text;
  if (pl.statement) return pl.statement + (pl.excerpt ? " — " + pl.excerpt : "");
  if (pl.portal_id) return "Portal " + pl.portal_id + " (" + (pl.relation_kind || "") + ", n=" + (pl.n_independent || 0) + ", H=" + (pl.hardness || 0) + ")";
  return JSON.stringify(pl);
}}

async function reviewViaApi(pid, approve) {{
  const res = await fetch("/api/dream/review", {{
    method: "POST",
    headers: {{ "Content-Type": "application/json" }},
    body: JSON.stringify({{ proposal_id: pid, approve: approve }})
  }});
  const out = await res.json();
  if (res.ok) {{
    const found = (DATA.board.proposals || []).find(x => x.proposal_id === pid);
    if (found) {{
      found.status = out.status;
      DATA.board.by_status.pending = Math.max(0, (DATA.board.by_status.pending || 0) - 1);
      DATA.board.by_status[out.status] = (DATA.board.by_status[out.status] || 0) + 1;
    }}
    DATA.last_action = out;
    render();
  }} else {{
    alert("Review failed: " + (out.error || res.status));
  }}
}}

function copyCmd(txt, btn) {{
  if (navigator.clipboard) navigator.clipboard.writeText(txt);
  const orig = btn.textContent;
  btn.textContent = "Copied";
  setTimeout(() => {{ btn.textContent = orig; }}, 1200);
}}

function render() {{
  const b = DATA.board || {{}};
  const st = b.by_status || {{}};
  const kd = b.by_kind || {{}};
  document.getElementById("hdr-chips").innerHTML = [
    `<span class="pill ok">proposal-only</span>`,
    `<span class="pill warn">${{st.pending || 0}} pending</span>`,
    `<span class="pill info">${{b.total || 0}} total</span>`
  ].join("");

  const banner = document.getElementById("action-banner");
  if (DATA.last_action) {{
    const la = DATA.last_action;
    const msg = la.written_memory_id
      ? `Proposal ${{la.proposal_id}} ${{la.status}} → wrote canonical memory ${{la.written_memory_id}}`
      : (la.created_proposal_ids
          ? `Scan complete: ${{la.created_proposal_ids.length}} new proposal(s), ${{la.skipped_existing || 0}} already queued`
          : `Proposal ${{la.proposal_id}} marked ${{la.status}}`);
    banner.innerHTML = `<div class="card ok"><div class="body-text">${{esc(msg)}}</div></div>`;
  }} else {{
    banner.innerHTML = "";
  }}

  document.getElementById("kpis").innerHTML = [
    ["Pending Review", st.pending || 0, "warn"],
    ["Approved", st.approved || 0, "ok"],
    ["Rejected", st.rejected || 0, "err"],
    ["Memory Lessons", kd.memory_candidate || 0, "info"],
    ["Contradictions", kd.contradiction_boundary || 0, "err"],
    ["Portal Hints", kd.portal_candidate || 0, "portal"],
  ].map(([lbl, val, tone]) =>
    `<div class="kpi"><div class="kpi-label">${{esc(lbl)}}</div><div class="kpi-val">${{esc(val)}}</div></div>`
  ).join("");

  const tabDefs = [
    ["all", `All (${{b.total || 0}})`],
    ["pending", `Pending (${{st.pending || 0}})`],
    ["approved", `Approved (${{st.approved || 0}})`],
    ["rejected", `Rejected (${{st.rejected || 0}})`],
  ];
  document.getElementById("tabs").innerHTML = tabDefs.map(([id, lbl]) =>
    `<button class="tab ${{activeTab === id ? "active" : ""}}" onclick="activeTab='${{id}}';render();">${{esc(lbl)}}</button>`
  ).join("");

  const list = (b.proposals || []).filter(p => {{
    if (activeTab !== "all" && p.status !== activeTab) return false;
    if (!query) return true;
    const hay = (p.title + " " + p.project_id + " " + p.kind + " " + p.proposal_id + " " + payloadPreview(p)).toLowerCase();
    return hay.includes(query);
  }});

  if (!list.length) {{
    document.getElementById("cards").innerHTML = `<div class="empty">No dream proposals match this filter. Run <code>braind dream --project &lt;id&gt;</code> to scan verified goals, KG contradictions, and confirmed portals.</div>`;
    return;
  }}

  document.getElementById("cards").innerHTML = list.map(p => {{
    const kt = kindTone(p.kind);
    const stTone = statusTone(p.status);
    const refs = (p.evidence_refs || []).map(r => `<span class="pill">${{esc(r)}}</span>`).join("");
    const approveCmd = `braind dream --approve ${{p.proposal_id}}`;
    const rejectCmd = `braind dream --reject ${{p.proposal_id}}`;
    let actionHtml = "";
    if (p.status === "pending") {{
      if (DATA.interactive_api) {{
        actionHtml = `
          <div class="actions">
            <button class="btn ok" onclick="reviewViaApi('${{esc(p.proposal_id)}}', true)">Approve → Promote</button>
            <button class="btn err" onclick="reviewViaApi('${{esc(p.proposal_id)}}', false)">Reject</button>
          </div>`;
      }} else {{
        actionHtml = `
          <div class="actions">
            <button class="btn ok" onclick="copyCmd('${{esc(approveCmd)}}', this)">Copy Approve CLI</button>
            <button class="btn err" onclick="copyCmd('${{esc(rejectCmd)}}', this)">Copy Reject CLI</button>
            <span class="meta">${{esc(approveCmd)}}</span>
          </div>`;
      }}
    }}
    return `
      <div class="card ${{kt}}">
        <div class="card-top">
          <div class="card-title">${{esc(p.title)}}</div>
          <div class="chips">
            <span class="pill ${{kt}}">${{esc(p.kind)}}</span>
            <span class="pill ${{stTone}}">${{esc(p.status)}}</span>
            <span class="pill">${{esc(p.project_id)}}</span>
          </div>
        </div>
        <div class="body-text">${{esc(payloadPreview(p))}}</div>
        <div class="chips">
          <span class="meta">${{esc(p.proposal_id)}} · ${{esc((p.created_at || "").slice(0, 19))}}</span>
          ${{refs}}
        </div>
        ${{actionHtml}}
      </div>`;
  }}).join("");
}}

document.getElementById("q").addEventListener("input", (e) => {{
  query = (e.target.value || "").trim().toLowerCase();
  render();
}});
render();
"""
    return _wrap_html("LATTICE-BRAIN · Idle Dreaming Review", "#a855f7", body, script)


def export_dream_panel(
    board: dict[str, Any],
    output_path: str | Path,
    *,
    last_action: dict[str, Any] | None = None,
) -> Path:
    out = Path(output_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_dream_panel_html(board, last_action=last_action), encoding="utf-8")
    return out


# ---------------------------------------------------------------------------
# 2. Diff Guard & Multi-Language Claim-Truth Panel
# ---------------------------------------------------------------------------

def render_diff_guard_panel_html(report: dict[str, Any]) -> str:
    """Render an interactive Diff Guard & Claim-Truth enforcement report panel."""
    passed = bool(report.get("passed"))
    accent = "#22c55e" if passed else "#ef4444"
    status_label = "DIFF GUARD PASSED" if passed else "DIFF GUARD BLOCKED"
    proj = report.get("project_id", "unknown")
    body = f"""
  <div class="hdr-top">
    <div>
      <div class="kicker"><span class="dot"></span>LATTICE-BRAIN · DIFF GUARD &amp; CLAIM-TRUTH</div>
      <div class="title">{status_label} — {proj}</div>
      <div class="subtitle">Enforces active Hard NML exclusion walls and multi-language Claim-Truth checks (Python, TS/JS, Go, Rust) directly on code diffs.</div>
    </div>
    <div class="chips" id="hdr-chips"></div>
  </div>
  <div class="kpi-grid" id="kpis"></div>
  <div class="tabs" id="tabs"></div>
  <div class="list" id="content"></div>
"""
    script = f"""
const REP = {_safe_json(report)};
let activeTab = "all";

function render() {{
  const nml = REP.hard_nml_violations || [];
  const ct = REP.claim_truth_findings || [];
  const files = REP.files_scanned || [];
  document.getElementById("hdr-chips").innerHTML = [
    `<span class="pill ${{REP.passed ? "ok" : "err"}}">${{REP.passed ? "PASS" : "BLOCKED"}}</span>`,
    `<span class="pill info">mode: ${{esc(REP.mode || "diff")}}</span>`,
    `<span class="pill">${{REP.hard_walls_checked || 0}} hard walls</span>`
  ].join("");

  document.getElementById("kpis").innerHTML = [
    ["Status", REP.passed ? "PASS" : "FAIL"],
    ["Files Scanned", REP.files_scanned_count || files.length],
    ["Hard NML Walls Checked", REP.hard_walls_checked || 0],
    ["Hard NML Violations", nml.length],
    ["Claim-Truth Defects", ct.length],
  ].map(([l, v]) => `<div class="kpi"><div class="kpi-label">${{esc(l)}}</div><div class="kpi-val">${{esc(v)}}</div></div>`).join("");

  const tabs = [
    ["all", `All Findings (${{nml.length + ct.length}})`],
    ["nml", `Hard NML (${{nml.length}})`],
    ["ct", `Claim-Truth (${{ct.length}})`],
    ["files", `Scanned Files (${{files.length}})`],
  ];
  document.getElementById("tabs").innerHTML = tabs.map(([id, lbl]) =>
    `<button class="tab ${{activeTab === id ? "active" : ""}}" onclick="activeTab='${{id}}';render();">${{esc(lbl)}}</button>`
  ).join("");

  const container = document.getElementById("content");
  if (activeTab === "files") {{
    if (!files.length) {{
      container.innerHTML = `<div class="empty">No modified files in diff.</div>`;
      return;
    }}
    container.innerHTML = `<table class="tbl"><thead><tr><th>File</th><th>Added Lines</th><th>Hard NML</th><th>Claim-Truth</th></tr></thead><tbody>` +
      files.map(f => `<tr><td><code>${{esc(f.file)}}</code></td><td>${{f.added_lines}}</td><td><span class="pill ${{f.hard_nml_violations ? "err" : "ok"}}">${{f.hard_nml_violations}}</span></td><td><span class="pill ${{f.claim_truth_findings ? "err" : "ok"}}">${{f.claim_truth_findings}}</span></td></tr>`).join("") +
      `</tbody></table>`;
    return;
  }}

  const items = [];
  if (activeTab === "all" || activeTab === "nml") {{
    nml.forEach(v => items.push(`
      <div class="card err">
        <div class="card-top">
          <div class="card-title">Hard NML Wall Violated: ${{esc(v.wall_statement)}}</div>
          <div class="chips"><span class="pill err">${{esc(v.wall_id)}}</span><span class="pill">${{esc(v.file)}}:${{v.line}}</span></div>
        </div>
        <div class="meta">Matched tokens: ${{esc((v.matched_tokens || []).join(", "))}}</div>
        <div class="code-box">${{esc(v.snippet)}}</div>
      </div>`));
  }}
  if (activeTab === "all" || activeTab === "ct") {{
    ct.forEach(f => items.push(`
      <div class="card warn">
        <div class="card-top">
          <div class="card-title">${{esc(f.rule)}} — ${{esc(f.file)}}:${{f.line}}</div>
          <div class="chips"><span class="pill warn">${{esc(f.language || "code")}}</span><span class="pill">${{esc(f.function)}}</span></div>
        </div>
        <div class="body-text">${{esc(f.detail)}}</div>
      </div>`));
  }}

  container.innerHTML = items.length
    ? items.join("")
    : `<div class="empty">Zero Hard NML violations and zero Claim-Truth defects across ${{files.length}} scanned file(s).</div>`;
}}
render();
"""
    return _wrap_html("LATTICE-BRAIN · Diff Guard Report", accent, body, script)


def export_diff_guard_panel(report: dict[str, Any], output_path: str | Path) -> Path:
    out = Path(output_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_diff_guard_panel_html(report), encoding="utf-8")
    return out


# ---------------------------------------------------------------------------
# 3. Epistemic PR Audit & Portability Panel
# ---------------------------------------------------------------------------

def render_audit_panel_html(bundle: dict[str, Any]) -> str:
    """Render an interactive shareable PR Audit & Portable Bundle panel."""
    md = render_pr_audit_markdown(bundle)
    payload = {"bundle": bundle, "markdown": md}
    proj = bundle.get("project_id", "unknown")
    body = f"""
  <div class="hdr-top">
    <div>
      <div class="kicker"><span class="dot"></span>LATTICE-BRAIN · EPISTEMIC PR AUDIT</div>
      <div class="title">Portable Verification Ledger — {proj}</div>
      <div class="subtitle">Shareable proof audit of discharged obligations, unforgeable server-executed witnesses, Hard NML walls honored, and LFL dead ends avoided.</div>
    </div>
    <div class="chips" id="hdr-chips"></div>
  </div>
  <div class="kpi-grid" id="kpis"></div>
  <div class="tabs" id="tabs"></div>
  <div class="list" id="content"></div>
"""
    script = f"""
const DATA = {_safe_json(payload)};
let activeTab = "ledger";

function copyMd(btn) {{
  if (navigator.clipboard) navigator.clipboard.writeText(DATA.markdown || "");
  const orig = btn.textContent;
  btn.textContent = "Copied PR Markdown!";
  setTimeout(() => {{ btn.textContent = orig; }}, 1400);
}}

function render() {{
  const b = DATA.bundle || {{}};
  const d = b.data || {{}};
  const obls = d.obligations || [];
  const wits = d.witnesses || [];
  const walls = (d.nml_walls || []).filter(w => Number(w.active) === 1 && w.severity === "hard");
  const lfl = (d.branches || []).filter(x => x.manifold === "lfl");
  const portals = d.portals || [];
  const discharged = obls.filter(o => o.status === "discharged").length;
  let serverExec = 0;
  wits.forEach(w => {{
    try {{
      const pl = JSON.parse(w.payload_json || "{{}}");
      if (pl.provenance === "server_executed") serverExec += 1;
    }} catch (_e) {{}}
  }});

  document.getElementById("hdr-chips").innerHTML = [
    `<span class="pill info">sha256:${{esc((b.bundle_sha256 || "").slice(0, 12))}}</span>`,
    `<span class="pill ok">${{serverExec}} server-executed</span>`,
    `<span class="pill">${{esc(b.schema_version || "")}}</span>`
  ].join("");

  document.getElementById("kpis").innerHTML = [
    ["Obligations Discharged", `${{discharged}}/${{obls.length}}`],
    ["Total Witnesses", wits.length],
    ["Unforgeable Witnesses", serverExec],
    ["Hard NML Walls", walls.length],
    ["LFL Dead Ends Avoided", lfl.length],
    ["Portals", portals.length],
  ].map(([l, v]) => `<div class="kpi"><div class="kpi-label">${{esc(l)}}</div><div class="kpi-val">${{esc(v)}}</div></div>`).join("");

  const tabs = [
    ["ledger", `Obligations & Witnesses (${{obls.length}})`],
    ["guardrails", `Hard NML & LFL (${{walls.length + lfl.length}})`],
    ["markdown", "PR Markdown"],
  ];
  document.getElementById("tabs").innerHTML = tabs.map(([id, lbl]) =>
    `<button class="tab ${{activeTab === id ? "active" : ""}}" onclick="activeTab='${{id}}';render();">${{esc(lbl)}}</button>`
  ).join("");

  const container = document.getElementById("content");
  if (activeTab === "markdown") {{
    container.innerHTML = `
      <div class="actions"><button class="btn ok" onclick="copyMd(this)">Copy GitHub PR Markdown</button></div>
      <div class="code-box">${{esc(DATA.markdown || "")}}</div>`;
    return;
  }}

  if (activeTab === "guardrails") {{
    const cards = [];
    walls.forEach(w => cards.push(`
      <div class="card warn">
        <div class="card-top"><div class="card-title">HARD NML: ${{esc(w.statement)}}</div><span class="pill warn">${{esc(w.wall_id)}}</span></div>
        <div class="meta">Provenance: ${{esc(w.provenance)}}</div>
      </div>`));
    lfl.forEach(br => cards.push(`
      <div class="card err">
        <div class="card-top"><div class="card-title">LFL Dead End: ${{esc(br.hypothesis)}}</div><span class="pill err">${{esc(br.operator)}}</span></div>
        <div class="meta">${{esc(br.branch_id)}} · ${{esc(br.dead_end_reason || "pruned")}}</div>
      </div>`));
    container.innerHTML = cards.length ? cards.join("") : `<div class="empty">No active Hard NML walls or LFL dead ends in this export.</div>`;
    return;
  }}

  const oblCards = obls.map(o => {{
    const oWits = wits.filter(w => w.obligation_id === o.obligation_id);
    const tone = o.status === "discharged" ? "ok" : (o.status === "contradicted" ? "err" : "warn");
    const witHtml = oWits.map(w => {{
      let prov = "agent_reported";
      try {{ prov = JSON.parse(w.payload_json || "{{}}").provenance || prov; }} catch (_e) {{}}
      const pTone = prov === "server_executed" ? "ok" : "warn";
      const fp = w.code_fingerprint_json ? `<span class="pill info">fingerprinted</span>` : "";
      return `<div class="chips"><span class="pill ${{pTone}}">${{esc(prov)}}</span><span class="pill">${{esc(w.witness_kind)}}/${{esc(w.verdict)}}</span><span class="pill">${{esc(w.confidence_basis)}} (${{Number(w.confidence).toFixed(2)}})</span>${{fp}}</div>`;
    }}).join("");
    return `
      <div class="card ${{tone}}">
        <div class="card-top">
          <div class="card-title">${{esc(o.title)}}</div>
          <div class="chips"><span class="pill ${{tone}}">${{esc(o.status)}}</span><span class="pill">${{esc(o.proof_status)}}</span><span class="pill">${{Number(o.confidence).toFixed(2)}}</span></div>
        </div>
        <div class="meta">${{esc(o.obligation_id)}} · Kill: ${{esc(o.falsification_condition)}}</div>
        ${{witHtml || '<div class="meta">No witnesses submitted yet.</div>'}}
      </div>`;
  }});
  container.innerHTML = oblCards.length ? oblCards.join("") : `<div class="empty">No obligations found in this bundle.</div>`;
}}
render();
"""
    return _wrap_html("LATTICE-BRAIN · Epistemic PR Audit", "#3b82f6", body, script)


def export_audit_panel(bundle: dict[str, Any], output_path: str | Path) -> Path:
    out = Path(output_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_audit_panel_html(bundle), encoding="utf-8")
    return out


# ---------------------------------------------------------------------------
# 4. Host Setup & Semantic Embedding Diagnostics Panel
# ---------------------------------------------------------------------------

def render_diagnostics_panel_html(diag: dict[str, Any]) -> str:
    """Render an interactive Host Wiring, MCP Probe, SQLite & Semantic Embedding Diagnostics panel."""
    probe_ok = bool((diag.get("mcp_probe") or {}).get("ok", True))
    accent = "#22c55e" if probe_ok else "#f59e0b"
    body = """
  <div class="hdr-top">
    <div>
      <div class="kicker"><span class="dot"></span>LATTICE-BRAIN · HOST &amp; ENGINE DIAGNOSTICS</div>
      <div class="title">MCP Host Matrix, Embeddings &amp; Store Health</div>
      <div class="subtitle">Verified binary paths, live stdio MCP handshake, offline semantic embedding engine, and SQLite WAL invariants.</div>
    </div>
    <div class="chips" id="hdr-chips"></div>
  </div>
  <div class="kpi-grid" id="kpis"></div>
  <div class="list" id="sections"></div>
"""
    script = f"""
const D = {_safe_json(diag)};

function render() {{
  const hosts = D.hosts || [];
  const configured = hosts.filter(h => h.configured || h.status === "configured" || h.status === "would_configure").length;
  const emb = D.embeddings || {{}};
  const probe = D.mcp_probe || null;
  const db = D.db || {{}};

  const chips = [
    `<span class="pill info">schema ${{esc(db.schema_version || "1.3.0")}}</span>`,
    `<span class="pill ok">${{configured}}/${{hosts.length}} hosts wired</span>`,
    `<span class="pill portal">embed: ${{esc(emb.active_backend || "local_hash")}}</span>`,
  ];
  if (probe) {{
    chips.push(`<span class="pill ${{probe.ok ? "ok" : "err"}}">MCP ${{probe.ok ? ("LIVE · " + probe.tool_count + " tools") : "PROBE FAILED"}}</span>`);
  }}
  document.getElementById("hdr-chips").innerHTML = chips.join("");

  document.getElementById("kpis").innerHTML = [
    ["Wired Hosts", `${{configured}}/${{hosts.length}}`],
    ["MCP Tools", probe ? (probe.tool_count || 0) : "—"],
    ["Embedding Backend", emb.active_backend || "local_hash"],
    ["ONNX FastEmbed", emb.onnx_available ? "READY" : "optional"],
    ["Run Events", db.run_events_total != null ? db.run_events_total : "—"],
  ].map(([l, v]) => `<div class="kpi"><div class="kpi-label">${{esc(l)}}</div><div class="kpi-val">${{esc(v)}}</div></div>`).join("");

  const hostRows = hosts.map(h => {{
    const st = h.status || (h.configured ? "configured" : (h.detected ? "detected_unwired" : "not_installed"));
    const tone = (st === "configured" || st === "would_configure") ? "ok" : (st === "error" ? "err" : "warn");
    return `<tr>
      <td><strong>${{esc(h.display_name || h.host_id)}}</strong></td>
      <td><span class="pill ${{tone}}">${{esc(st)}}</span></td>
      <td><code>${{esc(h.config_path)}}</code></td>
      <td><code>${{esc(h.command || "—")}}</code></td>
    </tr>`;
  }}).join("");

  const embTone = emb.active_backend === "local_hash" ? "info" : "ok";
  const fbNote = emb.fallback_reason ? `<div class="meta">Fallback note: ${{esc(emb.fallback_reason)}}</div>` : "";
  document.getElementById("sections").innerHTML = `
    <div class="card ${{embTone}}">
      <div class="card-top">
        <div class="card-title">Semantic Embedding Engine: ${{esc(emb.model_id || "local_hash")}}</div>
        <div class="chips"><span class="pill ${{embTone}}">configured=${{esc(emb.configured_provider || "local_hash")}}</span><span class="pill">active=${{esc(emb.active_backend || "local_hash")}}</span></div>
      </div>
      <div class="body-text">Zero-server ONNX (<code>pip install fastembed</code>) and local Ollama (<code>${{esc(emb.ollama_base_url || "http://localhost:11434/v1")}}</code>) are supported with transparent fallback. Run <code>braind reindex-embeddings</code> after switching providers.</div>
      ${{fbNote}}
    </div>
    <div class="card info">
      <div class="card-top"><div class="card-title">Agent Host MCP Wiring</div><span class="pill">${{esc(D.braind_bin || "braind")}}</span></div>
      <table class="tbl">
        <thead><tr><th>Host</th><th>Status</th><th>Config Path</th><th>Binary</th></tr></thead>
        <tbody>${{hostRows}}</tbody>
      </table>
    </div>
  `;
}}
render();
"""
    return _wrap_html("LATTICE-BRAIN · Host & Engine Diagnostics", accent, body, script)


def export_diagnostics_panel(diag: dict[str, Any], output_path: str | Path) -> Path:
    out = Path(output_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_diagnostics_panel_html(diag), encoding="utf-8")
    return out
