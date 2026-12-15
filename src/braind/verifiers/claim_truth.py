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
        evidence={"finding_count": 0, "source_chars": len(source), "language": "python"},
    )


_EXT_LANGUAGE_MAP: dict[str, str] = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".go": "go",
    ".rs": "rust",
}


def detect_code_language(filename: str = "", explicit: str = "auto") -> str:
    lang = (explicit or "auto").strip().lower()
    if lang and lang != "auto":
        aliases = {"py": "python", "ts": "typescript", "tsx": "typescript", "js": "javascript", "jsx": "javascript", "rs": "rust"}
        return aliases.get(lang, lang)
    lower = filename.lower()
    for ext, mapped in _EXT_LANGUAGE_MAP.items():
        if lower.endswith(ext):
            return mapped
    return "python"


_TS_EMPTY_CATCH_RE = re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*(?://[^\n]*)?\s*\}", re.MULTILINE)
_TS_VACUOUS_CATCH_RE = re.compile(
    r"\bcatch\s*(?:\([^)]*\))?\s*\{[^{}]{0,260}?\breturn\s+(?:true|\{\s*(?:ok|success)\s*:\s*true\b)",
    re.MULTILINE | re.DOTALL,
)
_TS_SKIPPED_TEST_RE = re.compile(r"\b(?:it|test|describe)\.skip\s*\(|\bx(?:it|test|describe)\s*\(")
_TS_GUARDED_SQL_RE = re.compile(r"""(?:UPDATE|DELETE)\s+.{0,160}?\bWHERE\b.{0,120}?\b(?:status|state|lease|version|owner)\b""", re.IGNORECASE)
_TS_ROWCOUNT_CHECK_RE = re.compile(r"\b(?:changes|rowCount|affectedRows|rowsAffected|RETURNING)\b")

_GO_VACUOUS_ERR_RE = re.compile(
    r"if\s+err\s*!=\s*nil\s*\{\s*(?://[^\n]*\n\s*)?return\s+(?:true|nil)\s*\}",
    re.MULTILINE,
)
_GO_IGNORED_WRITE_ERR_RE = re.compile(r"_\s*,\s*_\s*=\s*[\w.]+\.(?:Exec|ExecContext|Write|Save|Delete)\s*\(")
_GO_GUARDED_SQL_RE = re.compile(r"""\.Exec(?:Context)?\([^)]*(?:UPDATE|DELETE)[^)]*\bWHERE\b[^)]*(?:status|state|lease|version|owner)""", re.IGNORECASE)
_GO_ROWS_AFFECTED_RE = re.compile(r"\bRowsAffected\s*\(")

_RS_SILENT_ERR_RE = re.compile(r"Err\s*\(\s*_\s*\)\s*=>\s*(?:Ok\s*\(\s*\(\s*\)\s*\)|true|\{\s*\})")
_RS_IGNORED_TEST_RE = re.compile(r"#\s*\[\s*ignore(?:\s*=\s*\"[^\"]*\")?\s*\]")


def _line_of_offset(source: str, offset: int) -> int:
    return source.count("\n", 0, offset) + 1


def lint_js_ts_source(source: str) -> list[ClaimTruthFinding]:
    """Static Claim-Truth checks for TypeScript / JavaScript."""
    findings: list[ClaimTruthFinding] = []
    for m in _TS_EMPTY_CATCH_RE.finditer(source):
        findings.append(
            ClaimTruthFinding(
                rule="EMPTY_CATCH_BLOCK",
                line=_line_of_offset(source, m.start()),
                function="<js/ts>",
                detail="empty catch block silently swallows exceptions",
            )
        )
    for m in _TS_VACUOUS_CATCH_RE.finditer(source):
        findings.append(
            ClaimTruthFinding(
                rule="VACUOUS_SUCCESS_ON_CATCH",
                line=_line_of_offset(source, m.start()),
                function="<js/ts>",
                detail="catch block returns truthy success after an exception",
            )
        )
    for m in _TS_SKIPPED_TEST_RE.finditer(source):
        findings.append(
            ClaimTruthFinding(
                rule="SKIPPED_TEST_IN_SUITE",
                line=_line_of_offset(source, m.start()),
                function="<js/ts>",
                detail="skipped test (.skip / xit / xtest) weakens deterministic verification",
            )
        )
    if _TS_GUARDED_SQL_RE.search(source) and not _TS_ROWCOUNT_CHECK_RE.search(source):
        m = _TS_GUARDED_SQL_RE.search(source)
        assert m is not None
        findings.append(
            ClaimTruthFinding(
                rule="WRITE_CLAIM_WITHOUT_ROWCOUNT",
                line=_line_of_offset(source, m.start()),
                function="<js/ts>",
                detail="guarded SQL UPDATE/DELETE without inspecting changes/rowCount/affectedRows/RETURNING",
            )
        )
    return findings


def lint_go_source(source: str) -> list[ClaimTruthFinding]:
    """Static Claim-Truth checks for Go."""
    findings: list[ClaimTruthFinding] = []
    for m in _GO_VACUOUS_ERR_RE.finditer(source):
        findings.append(
            ClaimTruthFinding(
                rule="VACUOUS_SUCCESS_ON_ERROR",
                line=_line_of_offset(source, m.start()),
                function="<go>",
                detail="non-nil error branch returns nil/true without propagating or recording failure",
            )
        )
    for m in _GO_IGNORED_WRITE_ERR_RE.finditer(source):
        findings.append(
            ClaimTruthFinding(
                rule="IGNORED_ERROR_RETURN",
                line=_line_of_offset(source, m.start()),
                function="<go>",
                detail="write/exec call discards both result and error via `_, _ =`",
            )
        )
    if _GO_GUARDED_SQL_RE.search(source) and not _GO_ROWS_AFFECTED_RE.search(source):
        m = _GO_GUARDED_SQL_RE.search(source)
        assert m is not None
        findings.append(
            ClaimTruthFinding(
                rule="WRITE_CLAIM_WITHOUT_ROWCOUNT",
                line=_line_of_offset(source, m.start()),
                function="<go>",
                detail="guarded SQL Exec UPDATE/DELETE without calling RowsAffected()",
            )
        )
    return findings


def lint_rust_source(source: str) -> list[ClaimTruthFinding]:
    """Static Claim-Truth checks for Rust."""
    findings: list[ClaimTruthFinding] = []
    for m in _RS_SILENT_ERR_RE.finditer(source):
        findings.append(
            ClaimTruthFinding(
                rule="SILENT_ERR_SWALLOW",
                line=_line_of_offset(source, m.start()),
                function="<rust>",
                detail="Err(_) arm silently returns Ok(())/true/{} instead of handling failure",
            )
        )
    for m in _RS_IGNORED_TEST_RE.finditer(source):
        findings.append(
            ClaimTruthFinding(
                rule="IGNORED_TEST_ATTRIBUTE",
                line=_line_of_offset(source, m.start()),
                function="<rust>",
                detail="#[ignore] disables test verification",
            )
        )
    return findings


def verify_code(source: str, *, language: str = "auto", filename: str = "") -> SignedVerdict:
    """Multi-language Claim-Truth verification (Python AST + TS/JS, Go, Rust static checks)."""
    lang = detect_code_language(filename=filename, explicit=language)
    if lang == "python":
        return verify_python_code(source)

    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    if not source.strip():
        return SignedVerdict(
            verifier_id="claim_truth_lint",
            verdict="unverifiable",
            confidence=0.0,
            confidence_basis="deterministic_compute",
            input_sha256=digest,
            reasons=["empty_source_input"],
            evidence={"language": lang},
        )

    if lang in ("typescript", "javascript"):
        findings = lint_js_ts_source(source)
    elif lang == "go":
        findings = lint_go_source(source)
    elif lang == "rust":
        findings = lint_rust_source(source)
    else:
        return SignedVerdict(
            verifier_id="claim_truth_lint",
            verdict="unverifiable",
            confidence=0.0,
            confidence_basis="deterministic_compute",
            input_sha256=digest,
            reasons=[f"unsupported_language:{lang}"],
            evidence={"language": lang},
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
                "language": lang,
                "filename": filename,
                "findings": [
                    {"rule": f.rule, "line": f.line, "function": f.function, "detail": f.detail}
                    for f in findings
                ],
            },
        )

    return SignedVerdict(
        verifier_id="claim_truth_lint",
        verdict="verified",
        confidence=1.0,
        confidence_basis="deterministic_compute",
        input_sha256=digest,
        reasons=["zero_claim_truth_defects"],
        evidence={"finding_count": 0, "source_chars": len(source), "language": lang, "filename": filename},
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
