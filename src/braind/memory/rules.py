"""Standing Master Rules Registry — cross-goal directives injected into every context pack's Hard Floor."""

from __future__ import annotations

import re
from typing import Any

from braind.constants import RULE_ENFORCEMENTS, RULE_SCOPES
from braind.db.store import BrainStore, new_id, utcnow_iso

_ENF_ORDER = {"must": 0, "avoid": 1, "prefer": 2}
_SCOPE_ORDER = {"global": 0, "project": 1}
_NUM_REF_RE = re.compile(r"^#?(\d+)$")


class MasterRulesStore:
    """CRUD & numbered resolution over `master_rules` in `BrainStore`."""

    def __init__(self, store: BrainStore) -> None:
        self.store = store

    def add_rule(
        self,
        *,
        statement: str,
        scope: str = "global",
        project_id: str | None = None,
        enforcement: str = "must",
        category: str = "general",
        added_by: str = "user",
    ) -> dict[str, Any]:
        clean = " ".join((statement or "").split())
        if len(clean) < 3:
            raise ValueError("Rule statement must be at least 3 characters")

        sc = (scope or "global").strip().lower()
        if sc not in RULE_SCOPES:
            raise ValueError(f"Unknown rule scope {scope!r}; expected one of {RULE_SCOPES}")
        pid = (project_id or "").strip() or None
        if sc == "global":
            pid = None
        elif pid is None:
            raise ValueError("project_id is required when scope='project'")

        enf = (enforcement or "must").strip().lower()
        if enf not in RULE_ENFORCEMENTS:
            raise ValueError(f"Unknown enforcement {enforcement!r}; expected one of {RULE_ENFORCEMENTS}")
        cat = (category or "general").strip().lower() or "general"
        author = (added_by or "user").strip() or "user"
        now = utcnow_iso()

        with self.store.transaction() as conn:
            # Deduplicate identical active rule statement within the same scope/project
            existing = conn.execute(
                """
                SELECT * FROM master_rules
                WHERE active = 1 AND scope = ? AND (project_id IS ? OR (? IS NULL AND project_id IS NULL))
                  AND LOWER(statement) = LOWER(?)
                LIMIT 1
                """,
                (sc, pid, pid, clean),
            ).fetchone()
            if existing is not None:
                res = dict(existing)
                res["duplicate"] = True
                return res

            rid = new_id("rule")
            conn.execute(
                """
                INSERT INTO master_rules(
                    rule_id, scope, project_id, statement, enforcement,
                    category, added_by, active, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (rid, sc, pid, clean, enf, cat, author, now, now),
            )

        return {
            "rule_id": rid,
            "scope": sc,
            "project_id": pid,
            "statement": clean,
            "enforcement": enf,
            "category": cat,
            "added_by": author,
            "active": 1,
            "created_at": now,
            "updated_at": now,
            "duplicate": False,
        }

    def list_rules(
        self,
        *,
        project_id: str | None = None,
        include_inactive: bool = False,
    ) -> dict[str, Any]:
        with self.store.readonly() as conn:
            if project_id:
                if include_inactive:
                    rows = conn.execute(
                        "SELECT * FROM master_rules WHERE scope = 'global' OR project_id = ? ORDER BY created_at ASC",
                        (project_id,),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM master_rules WHERE active = 1 AND (scope = 'global' OR project_id = ?) ORDER BY created_at ASC",
                        (project_id,),
                    ).fetchall()
                removed_count = conn.execute(
                    "SELECT COUNT(*) AS c FROM master_rules WHERE active = 0 AND (scope = 'global' OR project_id = ?)",
                    (project_id,),
                ).fetchone()["c"]
            else:
                if include_inactive:
                    rows = conn.execute("SELECT * FROM master_rules ORDER BY created_at ASC").fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM master_rules WHERE active = 1 ORDER BY created_at ASC"
                    ).fetchall()
                removed_count = conn.execute(
                    "SELECT COUNT(*) AS c FROM master_rules WHERE active = 0"
                ).fetchone()["c"]

        items = [dict(r) for r in rows]
        items.sort(
            key=lambda r: (
                0 if r["active"] else 1,
                _SCOPE_ORDER.get(r["scope"], 9),
                _ENF_ORDER.get(r["enforcement"], 9),
                r["created_at"],
                r["rule_id"],
            )
        )
        for idx, item in enumerate(items, start=1):
            item["number"] = idx

        active_items = [r for r in items if r["active"]]
        counts = {
            "total_active": len(active_items),
            "global": sum(1 for r in active_items if r["scope"] == "global"),
            "project": sum(1 for r in active_items if r["scope"] == "project"),
            "must": sum(1 for r in active_items if r["enforcement"] == "must"),
            "avoid": sum(1 for r in active_items if r["enforcement"] == "avoid"),
            "prefer": sum(1 for r in active_items if r["enforcement"] == "prefer"),
            "removed": int(removed_count),
        }
        return {
            "project_id": project_id or "global",
            "counts": counts,
            "rules": items,
        }

    def resolve_rule_id(self, ref: str, *, project_id: str | None = None, include_inactive: bool = False) -> str:
        """Resolve a rule by exact `rule_id`, 1-based `#number` / `number`, or substring of `statement`."""
        needle = (ref or "").strip()
        if not needle:
            raise ValueError("rule_id, rule number (#1, #2...), or matching rule text is required")

        with self.store.readonly() as conn:
            exact = conn.execute("SELECT rule_id FROM master_rules WHERE rule_id = ?", (needle,)).fetchone()
            if exact is not None:
                return str(exact["rule_id"])

        board = self.list_rules(project_id=project_id, include_inactive=include_inactive)
        m = _NUM_REF_RE.match(needle)
        if m:
            num = int(m.group(1))
            for item in board["rules"]:
                if item["number"] == num:
                    return str(item["rule_id"])
            raise ValueError(f"No rule at index #{num}")

        low = needle.lower()
        for item in board["rules"]:
            if low in item["statement"].lower():
                return str(item["rule_id"])
        raise ValueError(f"No matching master rule found for {ref!r}")

    def remove_rule(self, ref: str, *, project_id: str | None = None, hard_delete: bool = False) -> dict[str, Any]:
        rid = self.resolve_rule_id(ref, project_id=project_id, include_inactive=False)
        now = utcnow_iso()
        with self.store.transaction() as conn:
            row = conn.execute("SELECT * FROM master_rules WHERE rule_id = ?", (rid,)).fetchone()
            if row is None:
                raise ValueError(f"Unknown rule_id: {rid}")
            if hard_delete:
                cur = conn.execute("DELETE FROM master_rules WHERE rule_id = ?", (rid,))
            else:
                cur = conn.execute(
                    "UPDATE master_rules SET active = 0, updated_at = ? WHERE rule_id = ?",
                    (now, rid),
                )
            if cur.rowcount != 1:
                raise ValueError(f"Failed to remove master rule: {rid}")
        return {
            "removed": True,
            "hard_deleted": bool(hard_delete),
            "rule_id": rid,
            "scope": row["scope"],
            "project_id": row["project_id"],
            "statement": row["statement"],
        }

    def restore_rule(self, ref: str, *, project_id: str | None = None) -> dict[str, Any]:
        rid = self.resolve_rule_id(ref, project_id=project_id, include_inactive=True)
        now = utcnow_iso()
        with self.store.transaction() as conn:
            row = conn.execute("SELECT * FROM master_rules WHERE rule_id = ?", (rid,)).fetchone()
            if row is None:
                raise ValueError(f"Unknown rule_id: {rid}")
            cur = conn.execute(
                "UPDATE master_rules SET active = 1, updated_at = ? WHERE rule_id = ?",
                (now, rid),
            )
            if cur.rowcount != 1:
                raise ValueError(f"Failed to restore master rule: {rid}")
        return {
            "restored": True,
            "rule_id": rid,
            "scope": row["scope"],
            "project_id": row["project_id"],
            "statement": row["statement"],
        }
