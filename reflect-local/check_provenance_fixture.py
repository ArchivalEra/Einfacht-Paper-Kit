#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Self-proving provenance fixture gate tracing headline numbers to source logs and docx."""

from __future__ import annotations

import ast
import json
import operator
import os
import re
import sys
import tempfile
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = Path(os.path.dirname(THIS_DIR))
sys.path.insert(0, str(REPO_ROOT / "zreflect"))
sys.path.insert(0, str(REPO_ROOT / "tools"))

from gate import finish, main_selftest_or, meta  # noqa: E402
from workspace import paper_dir  # noqa: E402

PAPER_ROOT = paper_dir(REPO_ROOT)
RULES = json.loads((Path(THIS_DIR) / "paper_rules.json").read_text(encoding="utf-8"))
DOCX_PATH = PAPER_ROOT / f"{RULES['stem']}.docx"
FACTS_PATH = REPO_ROOT / "FACTS.json"

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
ABS_PATH_RE = re.compile(r"/(?:home|mnt)/[A-Za-z0-9_.-]+|/\.t3/")
DEFAULT_FIXTURE = Path(THIS_DIR) / "provenance_fixture.json"

BIN_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}
UNARY_OPS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
SAFE_CALLS: dict[str, Callable[..., float]] = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
}


def _eval_binop(node: ast.BinOp, env: dict[str, float]) -> float:
    op = BIN_OPS.get(type(node.op))
    if op is None:
        raise ValueError(f"unsupported binary operator: {type(node.op).__name__}")
    return float(op(_eval_node(node.left, env), _eval_node(node.right, env)))


def _eval_call(node: ast.Call, env: dict[str, float]) -> float:
    if node.keywords or not isinstance(node.func, ast.Name):
        raise ValueError("only simple positional calls to whitelisted functions allowed")
    fn = SAFE_CALLS.get(node.func.id)
    if fn is None:
        raise ValueError(f"disallowed call target: {node.func.id}")
    args: list[float | int] = [_eval_node(a, env) for a in node.args]
    if node.func.id == "round" and len(args) == 2:
        ndigits = args[1]
        if not float(ndigits).is_integer():
            raise ValueError(f"round ndigits must be integer: {ndigits!r}")
        args[1] = int(ndigits)
    return float(fn(*args))


def _eval_constant(node: ast.Constant) -> float:
    if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
        raise TypeError(f"unsupported constant: {node.value!r}")
    return float(node.value)


def _eval_unary(node: ast.UnaryOp, env: dict[str, float]) -> float:
    op = UNARY_OPS.get(type(node.op))
    if op is None:
        raise ValueError(f"unsupported unary operator: {type(node.op).__name__}")
    return float(op(_eval_node(node.operand, env)))


def _eval_node(node: ast.AST, env: dict[str, float]) -> float:
    if isinstance(node, ast.Constant):
        return _eval_constant(node)
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise ValueError(f"unknown variable: {node.id}")
        return float(env[node.id])
    if isinstance(node, ast.UnaryOp):
        return _eval_unary(node, env)
    if isinstance(node, ast.BinOp):
        return _eval_binop(node, env)
    if isinstance(node, ast.Call):
        return _eval_call(node, env)
    raise ValueError(f"disallowed expression node: {type(node).__name__}")


def safe_eval(expr: str, env: dict[str, float]) -> float:
    """Safely evaluate a whitelisted arithmetic AST expression."""
    tree = ast.parse(expr, mode="eval")
    return _eval_node(tree.body, env)


def _default_docx_path(root: Path) -> Path:
    rules_path = root / "reflect-local" / "paper_rules.json"
    if not rules_path.is_file():
        return root / "missing.docx"
    rules = json.loads(rules_path.read_text(encoding="utf-8"))
    return root / f"{rules['stem']}.docx"


def load_docx_text(docx_path: Path) -> str:
    """Extract concatenated `w:t` text from `word/document.xml`."""
    if not docx_path.is_file():
        return ""
    with zipfile.ZipFile(docx_path) as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    return "".join(t.text or "" for t in root.iter(f"{W_NS}t"))


def load_facts_map(facts_path: Path) -> dict[str, object]:
    """Load `FACTS.json` as a flat `{key: value}` mapping."""
    if not facts_path.is_file():
        return {}
    raw = json.loads(facts_path.read_text(encoding="utf-8"))
    entries = raw.get("facts", raw) if isinstance(raw, dict) else {}
    return {
        k: (v.get("value") if isinstance(v, dict) else v)
        for k, v in entries.items()
    }


def _resolve_rel(root: Path, rel: str) -> Path | None:
    if not rel or os.path.isabs(rel) or ABS_PATH_RE.search(rel):
        return None
    resolved_root = root.resolve()
    target = (resolved_root / rel).resolve()
    if resolved_root not in target.parents:
        return None
    return target


def extract_log_value(log_text: str, pattern: str) -> tuple[str | None, str | None]:
    """Extract regex group 1 from `log_text` using `re.MULTILINE`."""
    match = re.search(pattern, log_text, re.MULTILINE)
    if not match or match.lastindex is None:
        return None, f"regex did not capture group 1: {pattern}"
    return match.group(1).strip(), None


def check_freshness(script_path: Path, log_path: Path) -> str | None:
    """Verify source script and non-empty log exist and log is not older than script."""
    if not script_path.is_file():
        return f"missing source_script: {script_path.name}"
    if not log_path.is_file():
        return f"missing source_log: {log_path.name}"
    if log_path.stat().st_size == 0:
        return f"empty source_log: {log_path.name}"
    if log_path.stat().st_mtime < script_path.stat().st_mtime:
        return f"stale source_log {log_path.name} older than {script_path.name}"
    return None


def _extract_formula_vars(
    var_specs: dict[str, str], log_text: str
) -> tuple[dict[str, float], list[str]]:
    env: dict[str, float] = {}
    errs: list[str] = []
    for name, pat in var_specs.items():
        raw, err = extract_log_value(log_text, pat)
        if err or raw is None:
            errs.append(f"formula var {name}: {err}")
            continue
        try:
            env[name] = float(raw)
        except ValueError:
            errs.append(f"formula var {name} not numeric: {raw!r}")
    return env, errs


def evaluate_formula(
    val_str: str | None, spec: dict[str, Any] | None, log_text: str
) -> tuple[str | None, str, str | None]:
    """Run independent algebraic `formula_check` and return `(derived_val, status, error)`."""
    if spec is None:
        return val_str, "skip", None
    env, errs = _extract_formula_vars(spec.get("vars", {}), log_text)
    if errs:
        return val_str, "fail", "; ".join(errs)
    if val_str is not None:
        env["val"] = float(val_str)
    try:
        calc = safe_eval(str(spec["expr"]), env)
    except (SyntaxError, ValueError, TypeError, ZeroDivisionError) as exc:
        return val_str, "fail", f"formula error: {exc}"
    tol = float(spec.get("tol", 0.02))
    if val_str is None:
        fmt = str(spec.get("fmt", ".2f"))
        return format(calc, fmt), "ok", None
    diff = abs(calc - float(val_str))
    if diff > tol:
        return val_str, "fail", f"formula mismatch: calc={calc:.6g} val={val_str} tol={tol}"
    return val_str, "ok", None


def check_facts(
    val_str: str | None, facts_key: str | None, facts: dict[str, object], tol: float
) -> tuple[str, str | None]:
    """Verify extracted value matches `FACTS.json[facts_key]`."""
    if not facts_key:
        return "skip", None
    if val_str is None:
        return "fail", f"FACTS.json[{facts_key}]: no extracted value"
    if facts_key not in facts:
        return "fail", f"FACTS.json missing key: {facts_key}"
    recorded = str(facts[facts_key]).strip()
    if recorded == val_str:
        return "ok", None
    try:
        if abs(float(recorded) - float(val_str)) <= max(tol, 1e-9):
            return "ok", None
    except ValueError:
        pass
    return "fail", f"FACTS.json[{facts_key}] drift: recorded={recorded!r} got={val_str!r}"


def check_doc_substrs(substrs: list[str], doc_text: str) -> tuple[str, str | None]:
    """Verify every exact required substring appears in extracted `.docx` text."""
    if not substrs:
        return "skip", None
    missing = [s for s in substrs if s not in doc_text]
    if missing:
        return "fail", f"missing docx substr(s): {missing!r}"
    return "ok", None


def _check_claim_paths(
    claim: dict[str, Any], root: Path, check_mtime: bool
) -> tuple[Path | None, Path | None, list[str]]:
    cid = str(claim.get("id", "<missing>"))
    sp = _resolve_rel(root, str(claim.get("source_script", "")))
    lp = _resolve_rel(root, str(claim.get("source_log", "")))
    if sp is None or lp is None:
        return None, None, [f"{cid}: invalid or escaping source path"]
    if check_mtime:
        err = check_freshness(sp, lp)
        if err:
            return sp, lp, [f"{cid}: {err}"]
    elif not lp.is_file():
        return sp, lp, [f"{cid}: missing source_log: {lp.name}"]
    return sp, lp, []


def _fail_row(cid: str, section: str, errs: list[str]) -> tuple[dict[str, str], list[str]]:
    row = {
        "id": cid,
        "section": section,
        "val": "-",
        "formula": "fail",
        "facts": "skip",
        "docx": "skip",
        "status": "FAIL",
    }
    return row, errs


def evaluate_claim(
    claim: dict[str, Any],
    root: Path,
    doc_text: str,
    facts: dict[str, object],
    check_mtime: bool = True,
) -> tuple[dict[str, str], list[str]]:
    """Trace a single claim across script, log, formula, facts, and docx."""
    cid = str(claim.get("id", "<missing>"))
    section = str(claim.get("section", "-"))
    _, lp, errs = _check_claim_paths(claim, root, check_mtime)
    if errs or lp is None:
        return _fail_row(cid, section, errs)
    log_text = lp.read_text(encoding="utf-8")
    val_str: str | None = None
    if claim.get("log_regex"):
        val_str, err = extract_log_value(log_text, str(claim["log_regex"]))
        if err:
            return _fail_row(cid, section, [f"{cid}: {err}"])
    elif not claim.get("formula_check"):
        return _fail_row(cid, section, [f"{cid}: requires log_regex or formula_check"])
    val_str, f_st, f_err = evaluate_formula(val_str, claim.get("formula_check"), log_text)
    if f_err:
        errs.append(f"{cid}: {f_err}")
    tol = float((claim.get("formula_check") or {}).get("tol", 1e-9)) if not claim.get("log_regex") else 1e-9
    k_st, k_err = check_facts(val_str, claim.get("facts_key"), facts, tol)
    if k_err:
        errs.append(f"{cid}: {k_err}")
    d_st, d_err = check_doc_substrs(list(claim.get("doc_substrs", [])), doc_text)
    if d_err:
        errs.append(f"{cid}: {d_err}")
    row = {
        "id": cid,
        "section": section,
        "val": "-" if val_str is None else val_str,
        "formula": f_st,
        "facts": k_st,
        "docx": d_st,
        "status": "PASS" if not errs else "FAIL",
    }
    return row, errs


def _validate_fixture_header(fixture: dict[str, Any]) -> list[str]:
    if not isinstance(fixture, dict) or fixture.get("schema") != 1:
        return ["provenance fixture schema must equal 1"]
    claims = fixture.get("claims")
    if not isinstance(claims, list) or not claims:
        return ["provenance fixture must contain a non-empty claims list"]
    seen: set[str] = set()
    issues: list[str] = []
    for item in claims:
        cid = str(item.get("id", "")).strip()
        if not cid:
            issues.append("claim missing id")
        elif cid in seen:
            issues.append(f"duplicate claim id: {cid}")
        seen.add(cid)
    return issues


def verify_fixture(
    fixture: dict[str, Any],
    repo_root: Path | None = None,
    doc_text: str | None = None,
    facts: dict[str, object] | None = None,
    check_mtime: bool = True,
) -> tuple[list[dict[str, str]], list[str]]:
    """Verify all claims in a loaded provenance fixture and return `(rows, issues)`."""
    issues = _validate_fixture_header(fixture)
    if issues:
        return [], issues
    root = PAPER_ROOT if repo_root is None else repo_root
    resolved_doc = (
        load_docx_text(DOCX_PATH if repo_root is None else _default_docx_path(root))
        if doc_text is None
        else doc_text
    )
    resolved_facts = (
        load_facts_map(FACTS_PATH if repo_root is None else root / "FACTS.json")
        if facts is None
        else facts
    )
    rows: list[dict[str, str]] = []
    for claim in fixture["claims"]:
        row, errs = evaluate_claim(claim, root, resolved_doc, resolved_facts, check_mtime)
        rows.append(row)
        issues.extend(errs)
    return rows, issues


def load_and_verify(
    fixture_path: Path | None = None,
    docx_path: Path | None = None,
    check_mtime: bool = True,
) -> tuple[list[dict[str, str]], list[str]]:
    """Load `provenance_fixture.json` and run verification against repository files."""
    path = DEFAULT_FIXTURE if fixture_path is None else fixture_path
    if not path.is_file():
        return [], [f"missing fixture: {path.name}"]
    raw_text = path.read_text(encoding="utf-8")
    if ABS_PATH_RE.search(raw_text):
        return [], [f"{path.name}: contains hardcoded local absolute path"]
    fixture = json.loads(raw_text)
    doc_text = load_docx_text(DOCX_PATH if docx_path is None else docx_path)
    return verify_fixture(
        fixture,
        PAPER_ROOT,
        doc_text=doc_text,
        facts=load_facts_map(FACTS_PATH),
        check_mtime=check_mtime,
    )


def run(_argv: list[str]) -> int:
    rows, issues = load_and_verify()
    ok = sum(1 for r in rows if r["status"] == "PASS")
    return finish(
        "check_provenance_fixture",
        issues,
        f"provenance ok ({ok}/{len(rows)} claims traced script->log->formula->FACTS->docx)",
    )


def _raises_expr_error(fn: Callable[[], object]) -> bool:
    try:
        fn()
    except (ValueError, TypeError):
        return True
    return False


def _make_sample_env(tmp: Path, stale: bool = False) -> tuple[Path, dict[str, Any]]:
    sp = tmp / "scripts" / "s.m"
    lp = tmp / "data" / "out.txt"
    sp.parent.mkdir(parents=True, exist_ok=True)
    lp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text("disp(1);\n", encoding="utf-8")
    lp.write_text("base=100.0\nval=12.5\nsav=12.5\n", encoding="utf-8")
    if stale:
        os.utime(sp, (2000, 2000))
        os.utime(lp, (1000, 1000))
    else:
        os.utime(sp, (1000, 1000))
        os.utime(lp, (2000, 2000))
    fixture = {
        "schema": 1,
        "claims": [
            {
                "id": "c1",
                "section": "Ch4",
                "source_script": "scripts/s.m",
                "source_log": "data/out.txt",
                "log_regex": "val=([\\d.]+)",
                "facts_key": "k1",
                "formula_check": {
                    "expr": "sav / base * 100",
                    "vars": {"sav": "sav=([\\d.]+)", "base": "base=([\\d.]+)"},
                    "tol": 0.01,
                },
                "doc_substrs": ["12.5%"],
            }
        ],
    }
    return tmp, fixture


def _case_fixture(mode: str) -> bool:
    with tempfile.TemporaryDirectory() as td:
        root, fix = _make_sample_env(Path(td), stale=(mode == "stale"))
        facts: dict[str, object] = {"k1": "12.5"}
        doc = "result is 12.5%"
        if mode == "bad_regex":
            fix["claims"][0]["log_regex"] = "missing=([\\d.]+)"
        elif mode == "facts_drift":
            facts["k1"] = "99.9"
        elif mode == "formula_broken":
            fix["claims"][0]["formula_check"]["expr"] = "sav + 1"
        elif mode == "missing_doc":
            doc = "result is 0.0%"
        elif mode == "dup_id":
            fix["claims"].append(dict(fix["claims"][0]))
        elif mode == "path_escape":
            fix["claims"][0]["source_script"] = "../escape.m"
        elif mode == "bad_schema":
            fix["schema"] = 2
        _, issues = verify_fixture(fix, root, doc_text=doc, facts=facts)
        return (len(issues) == 0) if mode == "ok" else (len(issues) >= 1)


def _cases() -> list[tuple[str, object]]:
    """Return unit and negative regression cases for `--selftest`."""
    return [
        ("safe_eval.arith", lambda: safe_eval("(10 - 2) * 3 / 4", {}) == 6.0),
        (
            "safe_eval.calls",
            lambda: abs(safe_eval("abs(-3.5) + max(1, 2) + min(4, 5) + round(1.26, 1)", {}) - 10.8) < 1e-9,
        ),
        (
            "★ safe_eval.reject_import",
            lambda: _raises_expr_error(lambda: safe_eval("__import__('os').system('x')", {})),
        ),
        (
            "★ safe_eval.reject_attr",
            lambda: _raises_expr_error(lambda: safe_eval("(1).real", {})),
        ),
        (
            "★ safe_eval.reject_bool",
            lambda: _raises_expr_error(lambda: safe_eval("True", {})),
        ),
        ("fixture.ok", lambda: _case_fixture("ok")),
        ("★ fixture.bad_regex", lambda: _case_fixture("bad_regex")),
        ("★ fixture.facts_drift", lambda: _case_fixture("facts_drift")),
        ("★ fixture.formula_broken", lambda: _case_fixture("formula_broken")),
        ("★ fixture.stale_log", lambda: _case_fixture("stale")),
        ("★ fixture.missing_doc_substr", lambda: _case_fixture("missing_doc")),
        ("★ fixture.dup_id", lambda: _case_fixture("dup_id")),
        ("★ fixture.path_escape", lambda: _case_fixture("path_escape")),
        ("★ fixture.bad_schema", lambda: _case_fixture("bad_schema")),
    ]


GATE = meta(
    "Provenance fixture & doc-test gate",
    "verify every headline number traces from script -> log -> formula -> FACTS -> docx",
    runs_at="commit",
)

if __name__ == "__main__":
    sys.exit(main_selftest_or(sys.argv[1:], "check_provenance_fixture", _cases, run))
