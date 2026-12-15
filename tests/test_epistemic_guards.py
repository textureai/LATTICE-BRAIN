"""Tests for #1 (unforgeable verify_command + multi-language Claim-Truth), #2 (staleness), and #3 (diff guard + hook + panel)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from braind.config import BrainConfig, StorageConfig
from braind.observability.panel_viz import export_diff_guard_panel, render_diff_guard_panel_html
from braind.plr.models import EvidenceRequirement, GoalCompileInput, NMLWallInput, ObligationInput, SatisfactionSpec
from braind.runtime import BrainRuntime
from braind.verifiers.claim_truth import verify_code
from braind.verifiers.diff_guard import check_diff_against_project, install_git_pre_commit_hook


def _make_runtime(tmp_path: Path) -> BrainRuntime:
    cfg = BrainConfig(
        storage=StorageConfig(
            db_path=str(tmp_path / "brain.db"),
            working_set_root=str(tmp_path / "ws"),
        )
    )
    return BrainRuntime(cfg)


def _init_git_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=str(repo_dir), check=True, capture_output=True)


# ---------------------------------------------------------------------------
# #1 Multi-language Claim-Truth tests
# ---------------------------------------------------------------------------

def test_multilanguage_claim_truth_typescript_go_rust() -> None:
    bad_ts = """
    export async function saveLease(db: any) {
      try {
        await db.query("UPDATE leases SET owner = $1 WHERE status = 'free'", ["w1"]);
      } catch (err) {
        return { ok: true };
      }
      it.skip("should verify lease fencing", () => {});
    }
    """
    v_ts = verify_code(bad_ts, filename="lease.ts")
    assert v_ts.verdict == "falsified"
    rules_ts = {f["rule"] for f in v_ts.evidence["findings"]}
    assert "VACUOUS_SUCCESS_ON_CATCH" in rules_ts
    assert "SKIPPED_TEST_IN_SUITE" in rules_ts
    assert "WRITE_CLAIM_WITHOUT_ROWCOUNT" in rules_ts

    clean_ts = """
    export async function saveLease(db: any) {
      const res = await db.query("UPDATE leases SET owner = $1 WHERE status = 'free' RETURNING id", ["w1"]);
      return res.rowCount === 1;
    }
    """
    assert verify_code(clean_ts, filename="lease.ts").verdict == "verified"

    bad_go = """
    package main
    func release(db DB) error {
        _, _ = db.Exec("UPDATE jobs SET status='done' WHERE status='running'")
        if err != nil {
            return nil
        }
        return nil
    }
    """
    v_go = verify_code(bad_go, filename="jobs.go")
    assert v_go.verdict == "falsified"
    rules_go = {f["rule"] for f in v_go.evidence["findings"]}
    assert "IGNORED_ERROR_RETURN" in rules_go
    assert "VACUOUS_SUCCESS_ON_ERROR" in rules_go
    assert "WRITE_CLAIM_WITHOUT_ROWCOUNT" in rules_go

    clean_go = """
    package main
    func release(db DB) (int64, error) {
        res, err := db.Exec("UPDATE jobs SET status='done' WHERE status='running'")
        if err != nil { return 0, err }
        return res.RowsAffected()
    }
    """
    assert verify_code(clean_go, filename="jobs.go").verdict == "verified"

    bad_rs = """
    #[ignore]
    #[test]
    fn test_something() {
        let _ = match run() { Ok(v) => Ok(v), Err(_) => Ok(()) };
    }
    """
    v_rs = verify_code(bad_rs, filename="lib.rs")
    assert v_rs.verdict == "falsified"
    rules_rs = {f["rule"] for f in v_rs.evidence["findings"]}
    assert "SILENT_ERR_SWALLOW" in rules_rs
    assert "IGNORED_TEST_ATTRIBUTE" in rules_rs

    # Fail-closed on empty & unsupported languages
    assert verify_code("   ", filename="app.ts").verdict == "unverifiable"
    assert verify_code("fn main() {}", language="cobol").verdict == "unverifiable"


# ---------------------------------------------------------------------------
# #1 Unforgeable verify_command + #2 Code-change staleness tracking
# ---------------------------------------------------------------------------

def test_unforgeable_verify_command_and_code_staleness(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path)
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    src = repo / "calc.py"
    src.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    subprocess.run(["git", "add", "calc.py"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=str(repo), check=True, capture_output=True)

    compiled = rt.plr.compile_goal(
        GoalCompileInput(
            project_id="calc-proj",
            thread_id="t1",
            title="Verify calc.add",
            goal_text="Prove calc.add works deterministically",
            binding_constraint="engineering_representation",
            minimal_floor="calc.add(2, 3) == 5",
            cheapest_kill_test="python3 -c 'import calc; assert calc.add(2,3)==5'",
            obligations=[
                ObligationInput(
                    ref="o1",
                    kind="leaf",
                    title="Unit check calc.add",
                    satisfaction=SatisfactionSpec(description="Deterministic verification command passes with exit 0", evidence=EvidenceRequirement(witness_kind="deterministic_test")),
                    falsification_condition="calc.add returns wrong sum",
                )
            ],
        )
    )
    gid = compiled["goal_id"]
    oid = compiled["obligations"]["o1"]

    # 1. Server-executed passing command mints unforgeable witness + git/file fingerprint
    res = rt.plr.verify_command(
        goal_id=gid,
        obligation_id=oid,
        argv=[sys.executable, "-c", "import calc; assert calc.add(2, 3) == 5; print('PASS')"],
        cwd=str(repo),
        watch_paths=["calc.py"],
    )
    assert res["verdict"] == "verified"
    assert res["provenance"] == "server_executed"
    assert res["obligation_status"] == "discharged"
    assert res["code_fingerprint"]["git_head"]
    assert "calc.py" in res["code_fingerprint"]["watched_files"]

    # 2. Before code changes, staleness check reports zero downgrades
    fresh = rt.plr.check_code_staleness(gid)
    assert fresh["downgraded_obligations"] == []

    # 3. Mutate watched file underneath the discharged obligation
    src.write_text("def add(a, b):\n    return a - b  # regression!\n", encoding="utf-8")

    # 4. Closing goal automatically detects staleness, downgrades obligation, and blocks verified_conclusion!
    closure = rt.plr.close_goal(gid, next_intervention="Re-run calc test", next_observable_result="exit 0")
    assert closure["outcome"] == "honest_incomplete_checkpoint"
    assert len(closure["stale_obligations_downgraded"]) == 1
    assert closure["stale_obligations_downgraded"][0]["obligation_id"] == oid
    assert any("file_modified:calc.py" in r for r in closure["stale_obligations_downgraded"][0]["reasons"])

    # Verify witness_stale_code_changed event was recorded
    events = rt.store.list_events(goal_id=gid)
    assert any(e["event_type"] == "witness_stale_code_changed" for e in events)

    # 5. Failing verify_command marks obligation contradicted
    bad = rt.plr.verify_command(
        goal_id=gid,
        obligation_id=oid,
        argv=[sys.executable, "-c", "import calc; assert calc.add(2, 3) == 5"],
        cwd=str(repo),
        watch_paths=["calc.py"],
    )
    assert bad["verdict"] == "falsified"
    assert bad["obligation_status"] == "contradicted"

    # 6. Fix code, perform explicit obligation-local repair, and re-verify -> closes cleanly as verified_conclusion!
    src.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    rt.plr.repair_obligation(goal_id=gid, obligation_id=oid, reason="fixed calc.add regression")
    fixed = rt.plr.verify_command(
        goal_id=gid,
        obligation_id=oid,
        argv=[sys.executable, "-c", "import calc; assert calc.add(2, 3) == 5"],
        cwd=str(repo),
        watch_paths=["calc.py"],
    )
    assert fixed["verdict"] == "verified"
    assert fixed["obligation_status"] == "discharged"

    # Context pack also finds zero stale obligations now
    pack = rt.build_context_pack(project_id="calc-proj", thread_id="t1", query="calc")
    assert pack["stale_obligations_downgraded"] == []

    final_close = rt.plr.close_goal(gid, scope_statement="add works", what_breaks_it="non-numeric input")
    assert final_close["outcome"] == "verified_conclusion"


def test_verify_command_missing_binary_fails_closed(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path)
    compiled = rt.plr.compile_goal(
        GoalCompileInput(
            project_id="fail-closed",
            thread_id="t1",
            title="Fail closed cmd",
            goal_text="Missing binary must never return verified",
            binding_constraint="engineering_representation",
            minimal_floor="unverifiable",
            cheapest_kill_test="nonexistent",
            obligations=[
                ObligationInput(
                    ref="o1",
                    kind="leaf",
                    title="Run missing binary",
                    satisfaction=SatisfactionSpec(description="Deterministic verification command passes with exit 0", evidence=EvidenceRequirement(witness_kind="deterministic_test")),
                    falsification_condition="binary absent",
                )
            ],
        )
    )
    res = rt.plr.verify_command(
        goal_id=compiled["goal_id"],
        obligation_id=compiled["obligations"]["o1"],
        argv=["__definitely_missing_binary_xyz__"],
    )
    assert res["verdict"] == "unverifiable"
    assert res["effective_confidence"] == 0.0
    assert res["obligation_status"] != "discharged"


# ---------------------------------------------------------------------------
# #3 Diff Guard (Hard NML + Claim-Truth) + Git Hook + HTML Panel
# ---------------------------------------------------------------------------

def test_diff_guard_enforces_hard_nml_and_claim_truth_and_hook(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path)
    rt.plr.add_nml_wall(
        project_id="guard-proj",
        thread_id="t1",
        wall=NMLWallInput(
            severity="hard",
            statement="Never use eval() or shell=True in production code",
            match_tokens=["shell=True"],
            provenance="security_policy",
        ),
    )

    repo = tmp_path / "guard_repo"
    _init_git_repo(repo)
    app_py = repo / "runner.py"
    app_py.write_text("import subprocess\n\ndef run(cmd):\n    return subprocess.run(cmd, check=True)\n", encoding="utf-8")
    subprocess.run(["git", "add", "runner.py"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "clean base"], cwd=str(repo), check=True, capture_output=True)

    # Clean repo diff passes
    clean_rep = check_diff_against_project(rt.store, project_id="guard-proj", repo_path=repo)
    assert clean_rep["passed"] is True

    # Introduce BOTH a Hard NML wall violation (shell=True) AND a Claim-Truth defect (vacuous except return True)
    app_py.write_text(
        "import subprocess\n\n"
        "def run(cmd):\n"
        "    try:\n"
        "        return subprocess.run(cmd, shell=True)\n"
        "    except Exception:\n"
        "        return True\n",
        encoding="utf-8",
    )
    bad_rep = check_diff_against_project(rt.store, project_id="guard-proj", repo_path=repo)
    assert bad_rep["passed"] is False
    assert len(bad_rep["hard_nml_violations"]) == 1
    assert bad_rep["hard_nml_violations"][0]["file"] == "runner.py"
    assert len(bad_rep["claim_truth_findings"]) == 1
    assert bad_rep["claim_truth_findings"][0]["rule"] == "VACUOUS_SUCCESS_ON_EXCEPTION"

    # Panel renders cleanly and writes to disk
    html = render_diff_guard_panel_html(bad_rep)
    assert "DIFF GUARD BLOCKED" in html
    assert "VACUOUS_SUCCESS_ON_EXCEPTION" in html
    out_panel = export_diff_guard_panel(bad_rep, tmp_path / "diff_panel.html")
    assert out_panel.exists()

    # Install pre-commit hook + idempotent update + refusal on unmanaged hook
    h1 = install_git_pre_commit_hook(repo, project_id="guard-proj")
    assert h1["action"] == "created"
    h2 = install_git_pre_commit_hook(repo, project_id="guard-proj")
    assert h2["action"] == "updated"

    hook_file = Path(h1["hook_path"])
    hook_file.write_text("#!/bin/sh\necho custom\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Existing unmanaged pre-commit hook"):
        install_git_pre_commit_hook(repo, project_id="guard-proj", force=False)
    h3 = install_git_pre_commit_hook(repo, project_id="guard-proj", force=True)
    assert h3["action"] == "replaced"
    assert Path(h3["backup_path"]).exists()
