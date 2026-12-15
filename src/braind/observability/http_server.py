"""Zero-dependency local HTTP + SSE telemetry server (`/health`, `/api/status`, `/api/events`)."""

from __future__ import annotations

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from braind.observability.snapshot_viz import (
    build_current_snapshot_data,
    render_current_snapshot_html,
    render_takeover_card_html,
    render_update_card_html,
)
from braind.observability.tree_viz import build_reasoning_tree_data, render_reasoning_tree_html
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

            if parsed.path in ("/tree", "/api/tree", "/current", "/memory", "/api/memory", "/takeover", "/status", "/update"):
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
                elif parsed.path in ("/status", "/update"):
                    view = "status"
                mode = (view or "tree").strip().lower()
                try:
                    if mode in ("current", "frontier", "memory", "takeover", "status", "update"):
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

            self._send_json(404, {"error": "not_found", "path": parsed.path})

    return ThreadingHTTPServer((host, port), TelemetryHandler)
