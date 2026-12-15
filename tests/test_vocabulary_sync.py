"""Conformance test: every SQLite CHECK constraint matches `braind.constants` verbatim."""

from __future__ import annotations

import re
import sqlite3

import pytest

from braind.constants import CANONICAL_SQL_ENUMS
from braind.db.schema import build_ddl_statements
from braind.db.store import BrainStore


def _extract_check_values(ddl: str, column: str) -> tuple[str, ...] | None:
    pattern = re.compile(
        rf"CHECK\s*\(\s*(?:{re.escape(column)}\s+IS\s+NULL\s+OR\s+)?{re.escape(column)}\s+IN\s*\(([^)]+)\)\s*\)",
        re.I,
    )
    m = pattern.search(ddl)
    if not m:
        return None
    raw_items = re.findall(r"'([^']+)'", m.group(1))
    return tuple(raw_items)


def test_every_canonical_enum_has_exact_sqlite_check():
    ddl_by_table: dict[str, str] = {}
    for stmt in build_ddl_statements():
        m = re.search(r"CREATE TABLE IF NOT EXISTS\s+(\w+)", stmt, re.I)
        if m:
            ddl_by_table[m.group(1)] = stmt

    for table_col, expected in CANONICAL_SQL_ENUMS.items():
        table, col = table_col.split(".")
        assert table in ddl_by_table, f"Missing table DDL for {table}"
        found = _extract_check_values(ddl_by_table[table], col)
        assert found == expected, f"CHECK drift on {table_col}: found={found} != expected={expected}"


def test_sqlite_rejects_unlisted_enum_values(tmp_path):
    store = BrainStore(tmp_path / "brain.db")
    with pytest.raises(sqlite3.IntegrityError):
        with store.transaction() as conn:
            conn.execute(
                """
                INSERT INTO goals(
                    goal_id, project_id, thread_id, title, goal_text,
                    binding_constraint, minimal_floor, cheapest_kill_test,
                    publish_threshold, status, revision, created_at, updated_at
                ) VALUES ('g1', 'p1', 't1', 'T', 'G', 'not_a_real_class', 'f', 'k', 0.8, 'active', 1, 'now', 'now')
                """
            )
