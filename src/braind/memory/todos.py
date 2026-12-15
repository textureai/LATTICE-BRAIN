"""Persistent project-scoped To-Do List shared between the user and all agents/models."""

from __future__ import annotations

import json
from typing import Any

from braind.constants import TODO_PRIORITIES, TODO_STATUSES
from braind.db.store import BrainStore, new_id, utcnow_iso

_PRIORITY_ORDER = {"urgent": 0, "high": 1, "normal": 2, "low": 3}
_STATUS_ORDER = {"in_progress": 0, "open": 1, "done": 2, "cancelled": 3}


class TodoStore:
    """CRUD & summary board over `project_todos` in `BrainStore`."""

    def __init__(self, store: BrainStore) -> None:
        self.store = store

    def add_todo(
        self,
        *,
        project_id: str,
        title: str,
        notes: str = "",
        priority: str = "normal",
        added_by: str = "user",
        goal_id: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        clean_title = " ".join((title or "").split())
        if len(clean_title) < 2:
            raise ValueError("To-do title must be at least 2 characters")
        prio = (priority or "normal").strip().lower()
        if prio not in TODO_PRIORITIES:
            raise ValueError(f"Unknown priority {priority!r}; expected one of {TODO_PRIORITIES}")
        author = (added_by or "user").strip() or "user"
        clean_tags = [str(t).strip() for t in (tags or []) if str(t).strip()]
        now = utcnow_iso()
        tid = new_id("todo")

        with self.store.transaction() as conn:
            # Verify optional goal_id exists so FK never fails unexpectedly
            resolved_goal = goal_id
            if resolved_goal:
                exists = conn.execute("SELECT 1 FROM goals WHERE goal_id = ?", (resolved_goal,)).fetchone()
                if exists is None:
                    resolved_goal = None
            conn.execute(
                """
                INSERT INTO project_todos(
                    todo_id, project_id, goal_id, title, notes,
                    status, priority, added_by, tags_json,
                    created_at, updated_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?, NULL)
                """,
                (
                    tid,
                    project_id,
                    resolved_goal,
                    clean_title,
                    (notes or "").strip(),
                    prio,
                    author,
                    json.dumps(clean_tags),
                    now,
                    now,
                ),
            )

        return {
            "todo_id": tid,
            "project_id": project_id,
            "goal_id": resolved_goal,
            "title": clean_title,
            "notes": (notes or "").strip(),
            "status": "open",
            "priority": prio,
            "added_by": author,
            "tags": clean_tags,
            "created_at": now,
            "updated_at": now,
            "completed_at": None,
        }

    def resolve_todo_id(self, *, project_id: str | None, ref: str) -> str:
        """Resolve an exact `todo_id` OR a case-insensitive substring match against title."""
        needle = (ref or "").strip()
        if not needle:
            raise ValueError("todo_id or matching item text is required")
        with self.store.readonly() as conn:
            exact = conn.execute("SELECT todo_id FROM project_todos WHERE todo_id = ?", (needle,)).fetchone()
            if exact is not None:
                return str(exact["todo_id"])
            clauses = ["LOWER(title) LIKE ?"]
            params: list[Any] = [f"%{needle.lower()}%"]
            if project_id:
                clauses.append("project_id = ?")
                params.append(project_id)
            rows = conn.execute(
                f"SELECT todo_id, status FROM project_todos WHERE {' AND '.join(clauses)} ORDER BY CASE status WHEN 'in_progress' THEN 0 WHEN 'open' THEN 1 ELSE 2 END, updated_at DESC LIMIT 5",
                params,
            ).fetchall()
            if not rows:
                raise ValueError(f"No matching to-do found for {ref!r}")
            return str(rows[0]["todo_id"])

    def update_todo(
        self,
        todo_id: str,
        *,
        project_id: str | None = None,
        title: str | None = None,
        notes: str | None = None,
        status: str | None = None,
        priority: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        resolved_id = self.resolve_todo_id(project_id=project_id, ref=todo_id)
        if status is not None and status not in TODO_STATUSES:
            raise ValueError(f"Unknown status {status!r}; expected one of {TODO_STATUSES}")
        if priority is not None and priority not in TODO_PRIORITIES:
            raise ValueError(f"Unknown priority {priority!r}; expected one of {TODO_PRIORITIES}")

        now = utcnow_iso()
        with self.store.transaction() as conn:
            row = conn.execute("SELECT * FROM project_todos WHERE todo_id = ?", (resolved_id,)).fetchone()
            if row is None:
                raise ValueError(f"Unknown todo_id: {resolved_id}")
            cur = dict(row)
            next_title = " ".join(title.split()) if title is not None else cur["title"]
            if len(next_title) < 2:
                raise ValueError("To-do title must be at least 2 characters")
            next_notes = notes.strip() if notes is not None else cur["notes"]
            next_status = status if status is not None else cur["status"]
            next_priority = priority if priority is not None else cur["priority"]
            next_tags = json.dumps([str(t).strip() for t in tags if str(t).strip()]) if tags is not None else cur["tags_json"]
            next_completed = (
                now
                if next_status == "done" and cur["status"] != "done"
                else (None if next_status in ("open", "in_progress") else cur["completed_at"])
            )
            conn.execute(
                """
                UPDATE project_todos
                SET title = ?, notes = ?, status = ?, priority = ?, tags_json = ?,
                    updated_at = ?, completed_at = ?
                WHERE todo_id = ?
                """,
                (next_title, next_notes, next_status, next_priority, next_tags, now, next_completed, resolved_id),
            )
            updated = dict(conn.execute("SELECT * FROM project_todos WHERE todo_id = ?", (resolved_id,)).fetchone())

        updated["tags"] = json.loads(updated.pop("tags_json", "[]"))
        return updated

    def delete_todo(self, todo_id: str, *, project_id: str | None = None) -> dict[str, Any]:
        resolved_id = self.resolve_todo_id(project_id=project_id, ref=todo_id)
        with self.store.transaction() as conn:
            row = conn.execute("SELECT todo_id, project_id, title FROM project_todos WHERE todo_id = ?", (resolved_id,)).fetchone()
            if row is None:
                raise ValueError(f"Unknown todo_id: {resolved_id}")
            cur = conn.execute("DELETE FROM project_todos WHERE todo_id = ?", (resolved_id,))
            if cur.rowcount != 1:
                raise ValueError(f"Failed to delete todo_id: {resolved_id}")
        return {"deleted": True, "todo_id": resolved_id, "project_id": row["project_id"], "title": row["title"]}

    def list_todos(
        self,
        *,
        project_id: str | None = None,
        status: str | None = None,
        include_done: bool = True,
        limit: int = 100,
    ) -> dict[str, Any]:
        clauses: list[str] = []
        params: list[Any] = []
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        if status:
            if status not in TODO_STATUSES:
                raise ValueError(f"Unknown status {status!r}; expected one of {TODO_STATUSES}")
            clauses.append("status = ?")
            params.append(status)
        elif not include_done:
            clauses.append("status IN ('open', 'in_progress')")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(limit, 500)))

        with self.store.readonly() as conn:
            rows = conn.execute(
                f"SELECT * FROM project_todos {where} ORDER BY created_at DESC LIMIT ?",
                params,
            ).fetchall()

        items: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            try:
                d["tags"] = json.loads(d.pop("tags_json", "[]"))
            except (ValueError, TypeError):
                d["tags"] = []
            items.append(d)

        items.sort(
            key=lambda x: (
                _STATUS_ORDER.get(x["status"], 9),
                _PRIORITY_ORDER.get(x["priority"], 9),
                x["created_at"],
            )
        )

        counts = {
            "open": sum(1 for x in items if x["status"] == "open"),
            "in_progress": sum(1 for x in items if x["status"] == "in_progress"),
            "done": sum(1 for x in items if x["status"] == "done"),
            "cancelled": sum(1 for x in items if x["status"] == "cancelled"),
            "total": len(items),
            "user_added": sum(1 for x in items if str(x["added_by"]).lower() == "user"),
            "agent_added": sum(1 for x in items if str(x["added_by"]).lower() != "user"),
        }
        return {
            "project_id": project_id or "all",
            "counts": counts,
            "items": items,
        }
