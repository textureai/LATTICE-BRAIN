"""Zero-dependency local HTTP + SSE telemetry server (`/health`, `/api/status`, `/api/events`)."""

from __future__ import annotations

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from braind.host_setup import inspect_host_configs, resolve_braind_binary
from braind.observability.panel_viz import (
    render_audit_panel_html,
    render_diagnostics_panel_html,
    render_dream_panel_html,
)
from braind.observability.snapshot_viz import (
    build_current_snapshot_data,
    render_current_snapshot_html,
    render_goal_kickoff_card_html,
    render_help_card_html,
    render_master_rules_html,
    render_takeover_card_html,
    render_todo_board_html,
    render_update_card_html,
)
from braind.observability.tree_viz import build_reasoning_tree_data, render_reasoning_tree_html
from braind.portability import export_project_bundle
from braind.runtime import BrainRuntime


def create_telemetry_server(
    runtime: BrainRuntime,
    *,
    host: str = "127.0.0.1",
    port: int = 7421,
) -> ThreadingHTTPServer:
    """Create a local `ThreadingHTTPServer` bound to loopback for status & `run_events` streaming."""

    class TelemetryHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, sort_keys=True).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, status_code: int, html: str) -> None:
            body = html.encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)

            if parsed.path == "/health":
                self._send_json(200, {"ok": True, "service": "braind", "db_path": str(runtime.store.db_path)})
                return

            if parsed.path == "/api/status":
                self._send_json(200, runtime.store.summary_counts())
                return

            if parsed.path == "/api/events":
                after_seq = int((qs.get("after_seq") or ["0"])[0])
                project_id = (qs.get("project_id") or [None])[0]
                thread_id = (qs.get("thread_id") or [None])[0]
                limit = int((qs.get("limit") or ["100"])[0])

                accept = self.headers.get("Accept", "")
                if "text/event-stream" in accept or (qs.get("stream") or ["0"])[0] == "1":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    max_ticks = int((qs.get("max_ticks") or ["1"])[0])
                    cur_seq = after_seq
                    for _ in range(max(1, min(max_ticks, 60))):
                        events = runtime.store.list_events(
                            project_id=project_id,
                            thread_id=thread_id,
                            after_seq=cur_seq,
                            limit=limit,
                        )
                        for evt in events:
                            cur_seq = evt["seq"]
                            frame = f"id: {evt['seq']}\nevent: {evt['event_type']}\ndata: {json.dumps(evt)}\n\n"
                            self.wfile.write(frame.encode("utf-8"))
                        self.wfile.flush()
                        if max_ticks > 1:
                            time.sleep(0.25)
                    return

                events = runtime.store.list_events(
                    project_id=project_id,
                    thread_id=thread_id,
                    after_seq=after_seq,
                    limit=limit,
                )
                self._send_json(200, {"events": events, "count": len(events)})
                return

            if parsed.path == "/help":
                self._send_html(200, render_help_card_html(runtime.store))
                return

            if parsed.path in ("/todo", "/api/todo"):
                project_id = (qs.get("project_id") or [None])[0]
                board = runtime.todos.list_todos(project_id=project_id, include_done=True)
                if parsed.path == "/api/todo":
                    self._send_json(200, board)
                else:
                    self._send_html(200, render_todo_board_html(board, interactive_api=True))
                return

            if parsed.path in ("/rules", "/api/rules"):
                project_id = (qs.get("project_id") or [None])[0]
                board = runtime.rules.list_rules(project_id=project_id, include_inactive=False)
                if parsed.path == "/api/rules":
                    self._send_json(200, board)
                else:
                    self._send_html(200, render_master_rules_html(board))
                return

            if parsed.path in ("/tree", "/api/tree", "/current", "/memory", "/api/memory", "/takeover", "/kickoff", "/goal", "/revise", "/status", "/update"):
                project_id = (qs.get("project_id") or [None])[0]
                goal_id = (qs.get("goal_id") or [None])[0]
                view = (qs.get("view") or [None])[0]
                actor = (qs.get("actor") or [""])[0]
                if parsed.path == "/current":
                    view = "current"
                elif parsed.path in ("/memory", "/api/memory"):
                    view = "memory"
                elif parsed.path == "/takeover":
                    view = "takeover"
                elif parsed.path in ("/kickoff", "/goal"):
                    view = "kickoff"
                elif parsed.path == "/revise":
                    view = "revise"
                elif parsed.path in ("/status", "/update"):
                    view = "status"
                mode = (view or "tree").strip().lower()
                try:
                    if mode in ("current", "frontier", "memory", "takeover", "kickoff", "goal", "revise", "status", "update"):
                        data = build_current_snapshot_data(
                            runtime.store,
                            working_set=runtime.working_set,
                            mcl=runtime.mcl,
                            project_id=project_id,
                            goal_id=goal_id,
                            require_goal=(mode not in ("memory", "takeover", "status", "update")),
                        )
                        if parsed.path in ("/api/tree", "/api/memory"):
                            self._send_json(200, data)
                        elif mode == "takeover":
                            self._send_html(200, render_takeover_card_html(data, actor=actor))
                        elif mode in ("kickoff", "goal"):
                            self._send_html(200, render_goal_kickoff_card_html(data, actor=actor, is_revision=False))
                        elif mode == "revise":
                            self._send_html(200, render_goal_kickoff_card_html(data, actor=actor, is_revision=True))
                        elif mode in ("status", "update"):
                            self._send_html(200, render_update_card_html(data))
                        else:
                            self._send_html(
                                200,
                                render_current_snapshot_html(
                                    data, initial_tab="memory" if mode == "memory" else "frontier"
                                ),
                            )
                        return
                    data = build_reasoning_tree_data(runtime.store, project_id=project_id, goal_id=goal_id)
                except ValueError as exc:
                    self._send_json(404, {"error": "goal_not_found", "detail": str(exc)})
                    return
                if parsed.path == "/api/tree":
                    self._send_json(200, data)
                else:
                    self._send_html(200, render_reasoning_tree_html(data))
                return

            if parsed.path == "/api/mcl":
                goal_id = (qs.get("goal_id") or [None])[0]
                if not goal_id:
                    self._send_json(400, {"error": "goal_id_required"})
                    return
                try:
                    steer = runtime.mcl.reflect_and_steer(goal_id, record_event=False)
                except ValueError as exc:
                    self._send_json(404, {"error": "goal_not_found", "detail": str(exc)})
                    return
                self._send_json(200, steer)
                return

            if parsed.path in ("/dream", "/panel/dream", "/api/dream"):
                project_id = (qs.get("project_id") or [None])[0]
                board = runtime.dreaming.get_dream_board(project_id=project_id)
                if parsed.path == "/api/dream":
                    self._send_json(200, board)
                else:
                    self._send_html(200, render_dream_panel_html(board, interactive_api=True))
                return

            if parsed.path in ("/panel/audit", "/api/export"):
                project_id = (qs.get("project_id") or [None])[0]
                goal_id = (qs.get("goal_id") or [None])[0]
                if not project_id:
                    self._send_json(400, {"error": "project_id_required"})
                    return
                bundle = export_project_bundle(
                    runtime.store,
                    project_id=project_id,
                    goal_id=goal_id,
                    record_event=False,
                )
                if parsed.path == "/api/export":
                    self._send_json(200, bundle)
                else:
                    self._send_html(200, render_audit_panel_html(bundle))
                return

            if parsed.path in ("/panel/diagnostics", "/api/diagnostics"):
                braind_bin = resolve_braind_binary()
                diag = {
                    "braind_bin": braind_bin,
                    "hosts": inspect_host_configs(expected_command=braind_bin),
                    "embeddings": runtime.memory.embedder.diagnostics(),
                    "db": runtime.store.summary_counts(),
                }
                if parsed.path == "/api/diagnostics":
                    self._send_json(200, diag)
                else:
                    self._send_html(200, render_diagnostics_panel_html(diag))
                return

            if parsed.path == "/api/todo":
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(max(0, min(length, 65536))).decode("utf-8", errors="replace")
                try:
                    body = json.loads(raw) if raw.strip() else {}
                    act = str(body.get("action") or "add").strip().lower()
                    pid = str(body.get("project_id") or "default")
                    if act == "add":
                        res = runtime.todos.add_todo(
                            project_id=pid,
                            title=str(body.get("title") or ""),
                            notes=str(body.get("notes") or ""),
                            priority=str(body.get("priority") or "normal"),
                            added_by=str(body.get("added_by") or "user"),
                            goal_id=body.get("goal_id"),
                            tags=body.get("tags"),
                        )
                    elif act == "update":
                        res = runtime.todos.update_todo(
                            str(body.get("todo_id") or ""),
                            project_id=pid,
                            title=body.get("title"),
                            notes=body.get("notes"),
                            status=body.get("status"),
                            priority=body.get("priority"),
                            tags=body.get("tags"),
                        )
                    elif act == "delete":
                        res = runtime.todos.delete_todo(str(body.get("todo_id") or ""), project_id=pid)
                    else:
                        raise ValueError(f"Unsupported /api/todo action: {act!r}")
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, res)
                return

            if parsed.path == "/api/rules":
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(max(0, min(length, 65536))).decode("utf-8", errors="replace")
                try:
                    body = json.loads(raw) if raw.strip() else {}
                    act = str(body.get("action") or "add").strip().lower()
                    pid = body.get("project_id")
                    if act == "add":
                        res = runtime.rules.add_rule(
                            statement=str(body.get("statement") or ""),
                            scope=str(body.get("scope") or "global"),
                            project_id=pid,
                            enforcement=str(body.get("enforcement") or "must"),
                            category=str(body.get("category") or "general"),
                            added_by=str(body.get("added_by") or "user"),
                        )
                    elif act in ("remove", "delete"):
                        res = runtime.rules.remove_rule(str(body.get("rule_id") or body.get("statement") or ""), project_id=pid)
                    elif act == "restore":
                        res = runtime.rules.restore_rule(str(body.get("rule_id") or body.get("statement") or ""), project_id=pid)
                    else:
                        raise ValueError(f"Unsupported /api/rules action: {act!r}")
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, res)
                return

            self._send_json(404, {"error": "not_found", "path": parsed.path})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/api/dream/review":
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(max(0, min(length, 65536))).decode("utf-8", errors="replace")
                try:
                    body = json.loads(raw) if raw.strip() else {}
                    pid = str(body.get("proposal_id") or "")
                    approve = bool(body.get("approve"))
                    actor = str(body.get("actor") or "http_operator")
                    if not pid:
                        raise ValueError("proposal_id is required")
                    res = runtime.dreaming.review_proposal(pid, approve=approve, actor=actor)
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, res)
                return
            if parsed.path == "/api/todo":
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(max(0, min(length, 65536))).decode("utf-8", errors="replace")
                try:
                    body = json.loads(raw) if raw.strip() else {}
                    act = str(body.get("action") or "add").strip().lower()
                    pid = str(body.get("project_id") or "default")
                    if act == "add":
                        res = runtime.todos.add_todo(
                            project_id=pid,
                            title=str(body.get("title") or ""),
                            notes=str(body.get("notes") or ""),
                            priority=str(body.get("priority") or "normal"),
                            added_by=str(body.get("added_by") or "user"),
                            goal_id=body.get("goal_id"),
                            tags=body.get("tags"),
                        )
                    elif act == "update":
                        res = runtime.todos.update_todo(
                            str(body.get("todo_id") or ""),
                            project_id=pid,
                            title=body.get("title"),
                            notes=body.get("notes"),
                            status=body.get("status"),
                            priority=body.get("priority"),
                            tags=body.get("tags"),
                        )
                    elif act == "delete":
                        res = runtime.todos.delete_todo(str(body.get("todo_id") or ""), project_id=pid)
                    else:
                        raise ValueError(f"Unsupported /api/todo action: {act!r}")
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, res)
                return

            if parsed.path == "/api/rules":
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(max(0, min(length, 65536))).decode("utf-8", errors="replace")
                try:
                    body = json.loads(raw) if raw.strip() else {}
                    act = str(body.get("action") or "add").strip().lower()
                    pid = body.get("project_id")
                    if act == "add":
                        res = runtime.rules.add_rule(
                            statement=str(body.get("statement") or ""),
                            scope=str(body.get("scope") or "global"),
                            project_id=pid,
                            enforcement=str(body.get("enforcement") or "must"),
                            category=str(body.get("category") or "general"),
                            added_by=str(body.get("added_by") or "user"),
                        )
                    elif act in ("remove", "delete"):
                        res = runtime.rules.remove_rule(str(body.get("rule_id") or body.get("statement") or ""), project_id=pid)
                    elif act == "restore":
                        res = runtime.rules.restore_rule(str(body.get("rule_id") or body.get("statement") or ""), project_id=pid)
                    else:
                        raise ValueError(f"Unsupported /api/rules action: {act!r}")
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, res)
                return

            self._send_json(404, {"error": "not_found", "path": parsed.path})

    return ThreadingHTTPServer((host, port), TelemetryHandler)
