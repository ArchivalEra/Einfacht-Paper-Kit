#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Live-doc path gate: backticked repo paths in live docs must exist or be git-ignored."""

from __future__ import annotations

import os
import re
import subprocess
import sys

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(THIS_DIR)
sys.path.insert(0, os.path.join(REPO_ROOT, "zreflect"))

import knobs  # noqa: E402
from gate import main_selftest_or, meta  # noqa: E402

DEFAULT_DOCS = ("STATE.md", "AGENTS.md", "PRINCIPLES.md", "README.md")
ROOTS = (
    "papers",
    "shared_raw",
    "tools",
    "zreflect",
    "reflect-local",
    "questions",
    ".agents",
    "LICENSES",
)
ROOT_FILES = frozenset(
    {
        "AGENTS.md",
        "STATE.md",
        "PRINCIPLES.md",
        "README.md",
        "HISTORY.md",
        "FACTS.json",
        "ANCHORS.json",
        "knobs.json",
        "invariants.json",
        "licenses.json",
        "ruff.toml",
    }
)
EXTS = (".py", ".m", ".md", ".json", ".toml", ".sh", ".conf", ".txt", ".csv", ".yml", ".yaml")
PLACEHOLDER = ("<", ">", "*", "…", "{{", "[[", "${")
RE_BACKTICK = re.compile(r"`([^`\n]+)`")


def looks_like_path(tok: str) -> bool:
    """Return True if backticked token is a concrete repo-relative file path."""
    if not tok or " " in tok or any(p in tok for p in PLACEHOLDER):
        return False
    if tok.startswith(("/", "./", "../")) or tok.endswith("/"):
        return False
    if tok in ROOT_FILES:
        return True
    if "/" not in tok or not tok.endswith(EXTS):
        return False
    return tok.split("/", 1)[0] in ROOTS


def extract_paths(text: str) -> list[tuple[int, str]]:
    """Extract (lineno, path) candidates from backticked spans."""
    out: list[tuple[int, str]] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        for raw_tok in RE_BACKTICK.findall(line):
            tok = raw_tok.strip()
            if looks_like_path(tok):
                out.append((lineno, tok))
    return out


def _git_is_ignored(tok: str, repo: str) -> bool:
    proc = subprocess.run(
        ["git", "-C", repo, "check-ignore", "-q", tok],
        capture_output=True,
        check=False,
    )
    return proc.returncode == 0


def _partition_paths(docs: dict[str, str], ignored, repo: str):
    missing: list[tuple[str, int, str]] = []
    absent: list[tuple[str, int, str]] = []
    for rel, text in docs.items():
        for lineno, tok in extract_paths(text):
            if os.path.exists(os.path.join(repo, tok)):
                continue
            if ignored(tok):
                absent.append((rel, lineno, tok))
            else:
                missing.append((rel, lineno, tok))
    return missing, absent


def check(docs: dict[str, str], ignored=None, repo: str | None = None) -> list[tuple[str, int, str]]:
    """Return hard-failing (doc, lineno, path) entries."""
    base = repo or REPO_ROOT
    ign = ignored or (lambda t: _git_is_ignored(t, base))
    missing, _absent = _partition_paths(docs, ign, base)
    return missing


def skipped(docs: dict[str, str], ignored=None, repo: str | None = None) -> list[tuple[str, int, str]]:
    """Return missing paths intentionally excluded by .gitignore."""
    base = repo or REPO_ROOT
    ign = ignored or (lambda t: _git_is_ignored(t, base))
    _missing, absent = _partition_paths(docs, ign, base)
    return absent


def _load_live_docs(repo: str) -> dict[str, str]:
    raw = knobs.list_knob("REFLECT_DOCS", repo) if hasattr(knobs, "list_knob") else None
    names = list(raw) if raw else list(DEFAULT_DOCS)
    docs: dict[str, str] = {}
    for name in names:
        if name == "HISTORY.md":
            continue
        fp = os.path.join(repo, name)
        if os.path.isfile(fp):
            with open(fp, encoding="utf-8", errors="replace") as fh:
                docs[name] = fh.read()
    return docs


def run(_argv=None) -> int:
    docs = _load_live_docs(REPO_ROOT)
    if not docs:
        print("check_doc_paths FAILED: zero live docs loaded")
        return 1
    ign = lambda t: _git_is_ignored(t, REPO_ROOT)  # noqa: E731
    missing, absent = _partition_paths(docs, ign, REPO_ROOT)
    if missing:
        print(f"check_doc_paths FAILED ({len(missing)} missing path(s)):")
        for rel, lineno, tok in missing:
            print(f"  - {rel}:{lineno} -> `{tok}`")
        return 1
    extra = f", {len(absent)} git-ignored skipped" if absent else ""
    print(f"doc paths ok ({len(docs)} live docs checked{extra})")
    return 0


def _cases():
    gone = "zreflect/definitely-not-here.py"
    nothing = lambda _t: False  # noqa: E731
    return [
        ("real_root_file_passes", lambda: check({"d.md": "`README.md`"}, nothing, REPO_ROOT) == []),
        ("missing_path_fails", lambda: len(check({"d.md": f"`{gone}`"}, nothing, REPO_ROOT)) == 1),
        ("placeholder_ignored", lambda: check({"d.md": "`papers/<slug>/paper.json`"}, nothing, REPO_ROOT) == []),
        ("dir_token_ignored", lambda: check({"d.md": "`shared_raw/objects/`"}, nothing, REPO_ROOT) == []),
        ("bare_non_root_ignored", lambda: check({"d.md": "`build_docx.py`"}, nothing, REPO_ROOT) == []),
        ("line_number_reported", lambda: check({"d.md": f"ok\n`{gone}`"}, nothing, REPO_ROOT)[0][1] == 2),
        ("gitignored_not_failed", lambda: check({"d.md": f"`{gone}`"}, lambda t: t == gone, REPO_ROOT) == []),
        ("gitignored_is_visible", lambda: len(skipped({"d.md": f"`{gone}`"}, lambda t: t == gone, REPO_ROOT)) == 1),
    ]


GATE = meta(
    "Live-doc path gate",
    "verify backticked repo paths in live docs exist on disk or are git-ignored (HISTORY.md excluded)",
    knobs=("REFLECT_DOCS",),
    runs_at="commit",
)


if __name__ == "__main__":
    sys.exit(main_selftest_or(sys.argv[1:], "Live-doc path gate", _cases, run))
