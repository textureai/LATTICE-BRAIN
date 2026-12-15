"""Scoped Memory, Working Set Markdown, §7 Rules & 30-day Forget/Restore/Purge tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from braind.memory.store import MemoryError
from braind.memory.working_set import check_forbidden_memory_phrases, memory_application_instruction
from braind.runtime import BrainRuntime


def test_strict_scope_validation_never_silently_downgrades(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")

    with pytest.raises(MemoryError) as e_proj:
        rt.memory.remember(scope="project", title="No project id", content_text="should fail")
    assert e_proj.value.code == "PROJECT_REQUIRED"

    with pytest.raises(MemoryError) as e_user:
        rt.memory.remember(scope="user", title="No user id", content_text="should fail")
    assert e_user.value.code == "USER_ID_REQUIRED"

    with pytest.raises(MemoryError) as e_thread:
        rt.memory.remember(scope="thread", title="No thread id", content_text="should fail")
    assert e_thread.value.code == "THREAD_REQUIRED"


def test_working_set_and_section7_natural_use_rules(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    w = rt.working_set.write_entry(
        scope="project",
        scope_id="app1",
        filename="DECISIONS.md",
        entry="Use SQLite WAL mode for concurrent sidecar access",
    )
    assert w["chars"] > 0
    body = rt.working_set.read_file("project", "DECISIONS.md", scope_id="app1")
    assert "SQLite WAL mode" in body

    assert "Based on your memories" in memory_application_instruction()
    assert check_forbidden_memory_phrases("Based on your memories, you prefer SQLite.") == ["Based on your memories"]
    assert check_forbidden_memory_phrases("Using SQLite WAL mode for local persistence.") == []


def test_hybrid_recall_bookmarks_and_30_day_forget_restore_purge(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")

    m_proj = rt.memory.remember(
        scope="project",
        project_id="p1",
        title="SQLite WAL decision",
        content_text="Enable PRAGMA journal_mode=WAL and busy_timeout=5000 for multi-agent concurrency",
        item_type="decision",
    )
    m_bm = rt.memory.remember(
        scope="global",
        title="Hard safety rule",
        content_text="Never run git reset --hard in a shared working tree",
        item_type="bookmark",
        is_bookmark=True,
    )
    assert m_bm["preservation_level"] == "MAXIMUM"

    hit = rt.memory.recall(query="SQLite WAL concurrency", project_id="p1")
    assert any(i["memory_id"] == m_proj["memory_id"] for i in hit["items"])

    # Forget -> immediately invisible to recall
    t0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    f = rt.memory.forget(m_proj["memory_id"], reason="outdated", now_dt=t0)
    assert f["state"] == "deleted_pending"

    after_forget = rt.memory.recall(query="SQLite WAL concurrency", project_id="p1")
    assert all(i["memory_id"] != m_proj["memory_id"] for i in after_forget["items"])

    # Restore within 30 days -> visible again
    r = rt.memory.restore(m_proj["memory_id"], now_dt=t0 + timedelta(days=5))
    assert r["state"] == "active"
    after_restore = rt.memory.recall(query="SQLite WAL concurrency", project_id="p1")
    assert any(i["memory_id"] == m_proj["memory_id"] for i in after_restore["items"])

    # Forget again and purge after 31 days -> permanently purged + audit log has all 3 events
    rt.memory.forget(m_proj["memory_id"], reason="final_delete", now_dt=t0 + timedelta(days=6))
    purged = rt.memory.purge_expired(now_dt=t0 + timedelta(days=40))
    assert m_proj["memory_id"] in purged["purged_ids"]

    audit_rows = rt.memory.list_deletion_audit(memory_id=m_proj["memory_id"])
    assert [row["event_type"] for row in audit_rows] == ["forget", "restore", "forget", "purge"]
