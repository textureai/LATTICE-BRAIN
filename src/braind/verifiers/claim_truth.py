"""Claim-Truth AST verifier & fail-closed deterministic check runner.

Ported cleanly from `AI-LAB/lib/claim_truth_lint.py` and `verification_contract`:
1. `VACUOUS_SUCCESS_ON_EXCEPTION` — `except` handler returning truthy/success constant.
2. `WRITE_CLAIM_WITHOUT_ROWCOUNT` — guarded SQL UPDATE/DELETE whose rowcount is never checked
   in a function returning unconditional success.
3. Fail-closed tri-state `SignedVerdict`: errors/timeouts/empty inputs ALWAYS return
   `unverifiable` (never `verified`).
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import subprocess
from dataclasses import dataclass, field
from typing import Any

from braind.constants import VERDICTS

_GUARDED_WRITE_RE = re.compile(
    r"\b(UPDATE|DELETE)\b[\s\S]*?\bWHERE\b[\s\S]*?(?:"
    r"\b(?:status|state|lease|version|expires|revoked_at|deleted_at|active|"
    r"epoch|fence_token|tokens|balance|quota|count|lock|owner|generation|revision|seq)\b"
    r"|\bAND\b"
    r"|>=|<=|!=|<>|>|<"
    r"|\bIS\s+(?:NOT\s+)?NULL\b"
    r")",
    re.I,
)


@dataclass(frozen=True)
class ClaimTruthFinding:
    rule: str
    line: int
    function: str
    detail: str


@dataclass(frozen=True)
class SignedVerdict:
    verifier_id: str
    verdict: str
    confidence: float
    confidence_basis: str
    input_sha256: str
    reasons: list[str] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.verdict not in VERDICTS:
            raise ValueError(f"Invalid verdict: {self.verdict!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "verifier_id": self.verifier_id,
            "verdict": self.verdict,
            "confidence": self.confidence,
            "confidence_basis": self.confidence_basis,
            "input_sha256": self.input_sha256,
            "reasons": list(self.reasons),
            "evidence": dict(self.evidence),
        }


def _returns_truthy_success(node: ast.Return) -> bool:
    v = node.value
    if isinstance(v, ast.Constant) and v.value is True:
        return True
    if isinstance(v, ast.Dict):
        for k, val in zip(v.keys, v.values):
            if (
                isinstance(k, ast.Constant)
                and str(k.value).lower() in ("ok", "success", "passed", "verified", "revoked", "deleted")
                and isinstance(val, ast.Constant)
                and val.value is True
            ):
                return True
    return False


def _has_rowcount_check(func_node: ast.AST, *, write_line: int, sql_has_returning: bool) -> bool:
    for n in ast.walk(func_node):
        lineno = getattr(n, "lineno", 0)
        if lineno < write_line:
            continue
        if isinstance(n, ast.Attribute):
            if n.attr == "rowcount":
                return True
            if sql_has_returning and n.attr in ("fetchone", "fetchall"):
                return True
    return False


def lint_python_source(source: str) -> list[ClaimTruthFinding]:
    """Inspect Python source AST for vacuous-success and unchecked-guarded-write defects."""
    tree = ast.parse(source)
    findings: list[ClaimTruthFinding] = []

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        fn_name = node.name

        # Rule 1: VACUOUS_SUCCESS_ON_EXCEPTION
        for sub in ast.walk(node):
            if isinstance(sub, ast.ExceptHandler):
                for stmt in sub.body:
                    if isinstance(stmt, ast.Return) and _returns_truthy_success(stmt):
                        findings.append(
                            ClaimTruthFinding(
                                rule="VACUOUS_SUCCESS_ON_EXCEPTION",
                                line=stmt.lineno,
                                function=fn_name,
                                detail="except handler returns truthy success constant",
                            )
                        )

        # Rule 2: WRITE_CLAIM_WITHOUT_ROWCOUNT
        guarded_writes: list[tuple[int, bool]] = []
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                if _GUARDED_WRITE_RE.search(sub.value):
                    guarded_writes.append((sub.lineno, "RETURNING" in sub.value.upper()))
        unchecked_write_line = next(
            (
                w_line
                for w_line, has_ret in guarded_writes
                if not _has_rowcount_check(node, write_line=w_line, sql_has_returning=has_ret)
            ),
            None,
        )
        if unchecked_write_line is not None:
            for sub in ast.walk(node):
                if isinstance(sub, ast.Return) and _returns_truthy_success(sub):
                    findings.append(
                        ClaimTruthFinding(
                            rule="WRITE_CLAIM_WITHOUT_ROWCOUNT",
                            line=unchecked_write_line,
                            function=fn_name,
                            detail="guarded UPDATE/DELETE returns truthy success without inspecting rowcount/RETURNING",
                        )
                    )
                    break

    return findings


def verify_python_code(source: str) -> SignedVerdict:
    """Run Claim-Truth AST verification; fails closed as `unverifiable` on empty/unparseable input."""
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    if not source.strip():
        return SignedVerdict(
            verifier_id="claim_truth_lint",
            verdict="unverifiable",
            confidence=0.0,
            confidence_basis="deterministic_compute",
            input_sha256=digest,
            reasons=["empty_source_input"],
        )
    try:
        findings = lint_python_source(source)
    except SyntaxError as exc:
        return SignedVerdict(
            verifier_id="claim_truth_lint",
            verdict="unverifiable",
            confidence=0.0,
            confidence_basis="deterministic_compute",
            input_sha256=digest,
            reasons=[f"syntax_error:{exc.msg}"],
        )

    if findings:
        return SignedVerdict(
            verifier_id="claim_truth_lint",
            verdict="falsified",
            confidence=1.0,
            confidence_basis="deterministic_compute",
            input_sha256=digest,
            reasons=[f"{f.rule}@{f.function}:{f.line}" for f in findings],
            evidence={
                "findings": [
                    {"rule": f.rule, "line": f.line, "function": f.function, "detail": f.detail}
                    for f in findings
                ]
            },
        )

    return SignedVerdict(
        verifier_id="claim_truth_lint",
        verdict="verified",
        confidence=1.0,
        confidence_basis="deterministic_compute",
        input_sha256=digest,
        reasons=["zero_claim_truth_defects"],
        evidence={"finding_count": 0, "source_chars": len(source)},
    )


def run_deterministic_command(
    argv: list[str],
    *,
    cwd: str | None = None,
    timeout_s: float = 30.0,
) -> SignedVerdict:
    """Execute a deterministic check command (no shell=True) and emit a fail-closed SignedVerdict."""
    digest = hashlib.sha256(json.dumps({"argv": argv, "cwd": cwd}, sort_keys=True).encode("utf-8")).hexdigest()
    if not argv:
        return SignedVerdict(
            verifier_id="deterministic_command",
            verdict="unverifiable",
            confidence=0.0,
            confidence_basis="deterministic_compute",
            input_sha256=digest,
            reasons=["empty_command"],
        )
    try:
        proc = subprocess.run(
            argv,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return SignedVerdict(
            verifier_id="deterministic_command",
            verdict="unverifiable",
            confidence=0.0,
            confidence_basis="deterministic_compute",
            input_sha256=digest,
            reasons=[f"execution_unavailable:{type(exc).__name__}"],
            evidence={"error": str(exc)},
        )

    verdict = "verified" if proc.returncode == 0 else "falsified"
    return SignedVerdict(
        verifier_id="deterministic_command",
        verdict=verdict,
        confidence=1.0,
        confidence_basis="deterministic_compute",
        input_sha256=digest,
        reasons=[f"exit_code={proc.returncode}"],
        evidence={
            "returncode": proc.returncode,
            "stdout_tail": proc.stdout[-1000:],
            "stderr_tail": proc.stderr[-1000:],
        },
    )
