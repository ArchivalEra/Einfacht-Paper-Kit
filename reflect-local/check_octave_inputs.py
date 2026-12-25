#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Self-proving gate verifying Octave scripts are clean, warning-visible, and logs are fresh."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = Path(os.path.dirname(THIS_DIR))
sys.path.insert(0, str(REPO_ROOT / "zreflect"))
sys.path.insert(0, str(REPO_ROOT / "tools"))

from gate import finish, main_selftest_or, meta  # noqa: E402
from workspace import paper_dir  # noqa: E402

PAPER_ROOT = paper_dir(REPO_ROOT)

SCRIPT_TO_LOG = (
    ("scripts/compute_and_plot.m", "data/fig2_metrics.txt"),
    ("scripts/solve_dr_table41.m", "data/dr_table41_metrics.txt"),
    ("scripts/journal_upgrade_8760_mpc.m", "data/journal_upgrade_metrics.txt"),
)

WARN_OFF_RE = re.compile(r"warning\s*\(\s*['\"]off['\"]")
ABS_PATH_RE = re.compile(r"/(?:home|mnt)/[A-Za-z0-9_.-]+|/\.t3/|scansci-pdf")


def check_script_text(name: str, src: str) -> list[str]:
    issues: list[str] = []
    if WARN_OFF_RE.search(src):
        issues.append(f"{name}: contains warning('off', ...)")
    if ABS_PATH_RE.search(src):
        issues.append(f"{name}: contains hardcoded local absolute path")
    return issues


def check_data_logs_clean(name: str, text: str) -> list[str]:
    if ABS_PATH_RE.search(text):
        return [f"data/{name}: contains hardcoded local path or workspace leak"]
    return []


def check_fig2_tiers(text: str) -> list[str]:
    issues: list[str] = []
    if "GB/T 6451 standard transformer tiers" in text:
        issues.append("fig2_metrics.txt: old heading 'GB/T 6451 standard transformer tiers' must distinguish preferred vs non-preferred")
    for tier in ("1x125MVA", "2x125MVA"):
        for line in text.splitlines():
            if tier in line and "(np)" not in line:
                issues.append(f"fig2_metrics.txt: non-preferred tier {tier} missing '(np)' marker")
    for req in ("2x90MVA", "3x63MVA"):
        if req not in text:
            issues.append(f"fig2_metrics.txt: missing required tier {req}")
    return issues


def _check_mpc_grid_and_capex(src: str) -> list[str]:
    issues: list[str] = []
    if "capex_lim_deg = (sav_yr - deg_base_exact)" in src:
        issues.append("journal_upgrade_8760_mpc.m: BESS CapEx double-counting regression (capex_lim_deg = (sav_yr - deg_base_exact))")
    if "hc_vec = linspace(0, 120, 121);" in src:
        issues.append("journal_upgrade_8760_mpc.m: coarse Fig 5-1 knot grid regression (hc_vec = linspace(0, 120, 121);)")
    hc_assigns = re.findall(r"\bhc_vec\s*=\s*([^;]*);", src, re.DOTALL)
    if not any("10.8" in rhs and "24.48" in rhs for rhs in hc_assigns):
        issues.append("journal_upgrade_8760_mpc.m: hc_vec assignment missing required knots 10.8 and 24.48")
    return issues


def _check_mpc_symbols_and_mutex(src: str) -> list[str]:
    issues: list[str] = []
    for sym in ("pN_eff_lb", "pN_rig_raw"):
        if sym not in src:
            issues.append(f"journal_upgrade_8760_mpc.m: missing required symbol {sym}")
    if "pN_rigid = max(0," in src:
        issues.append("journal_upgrade_8760_mpc.m: forbidden clamped pN_rigid = max(0, regression")
    if re.search(r"h_idx\s*=\s*min\s*\(\s*T\s*,", src):
        issues.append("journal_upgrade_8760_mpc.m: horizon-clamping bug regression (h_idx = min(T, t:(t+H-1)))")
    if "charge/discharge mutual exclusion" not in src or "[id(t) iw(t)]" not in src:
        issues.append("journal_upgrade_8760_mpc.m: missing lexicographic charge/discharge mutual exclusion (binary w(t))")
    return issues


def check_mpc_invariants(src: str) -> list[str]:
    return _check_mpc_grid_and_capex(src) + _check_mpc_symbols_and_mutex(src)


_EXPECTED_N1_INFEAS_RE = re.compile(r"MPC NO-GC \(ub=85\.5\)\s*\|\s*fail=290\s+over=36")


def check_log_health(dr_text: str, ju_text: str) -> list[str]:
    issues: list[str] = []
    for m in re.finditer(r"\|\s*([0-9.]+e-[0-9]+)\s*$", dr_text, re.MULTILINE):
        if float(m.group(1)) > 1e-10:
            issues.append(f"dr_table41 balance residual too large: {m.group(1)}")
    unexpected_fail = [
        ln for ln in ju_text.splitlines()
        if re.search(r"fail=[1-9]", ln) and not _EXPECTED_N1_INFEAS_RE.search(ln)
    ]
    if "fail=0" not in ju_text or unexpected_fail:
        issues.append("journal_upgrade_metrics.txt reports GLPK failure")
    if re.search(r"mis=[1-9]", ju_text):
        issues.append("journal_upgrade_metrics.txt reports executor mismatch")
    return issues


def _collect_data_and_mpc_issues() -> list[str]:
    issues: list[str] = []
    for txt_path in sorted((PAPER_ROOT / "data").glob("*.txt")):
        issues.extend(check_data_logs_clean(txt_path.name, txt_path.read_text(encoding="utf-8")))
    fig2_path = PAPER_ROOT / "data/fig2_metrics.txt"
    if fig2_path.exists():
        issues.extend(check_fig2_tiers(fig2_path.read_text(encoding="utf-8")))
    mpc_path = PAPER_ROOT / "scripts/journal_upgrade_8760_mpc.m"
    if mpc_path.exists():
        issues.extend(check_mpc_invariants(mpc_path.read_text(encoding="utf-8")))
    return issues


def collect_issues() -> list[str]:
    issues: list[str] = []
    for script_rel, log_rel in SCRIPT_TO_LOG:
        sp = PAPER_ROOT / script_rel
        lp = PAPER_ROOT / log_rel
        if not sp.exists() or not lp.exists():
            issues.append(f"missing {script_rel} or {log_rel}")
            continue
        issues.extend(check_script_text(script_rel, sp.read_text(encoding="utf-8")))
        if lp.stat().st_size == 0:
            issues.append(f"empty log: {log_rel}")
        elif lp.stat().st_mtime < sp.stat().st_mtime:
            issues.append(f"stale log {log_rel} older than {script_rel}")
    issues.extend(_collect_data_and_mpc_issues())
    dr_path = PAPER_ROOT / "data/dr_table41_metrics.txt"
    ju_path = PAPER_ROOT / "data/journal_upgrade_metrics.txt"
    if dr_path.exists() and ju_path.exists():
        issues.extend(
            check_log_health(
                dr_path.read_text(encoding="utf-8"),
                ju_path.read_text(encoding="utf-8"),
            )
        )
    return issues


def run(_argv: list[str]) -> int:
    issues = collect_issues()
    return finish(
        "check_octave_inputs",
        issues,
        "octave inputs ok (clean scripts, fresh logs, zero GLPK failures)",
    )


def _cases() -> list[tuple[str, object]]:
    good_fig2 = (
        "--- GB/T 6451 preferred / non-preferred transformer tiers ---\n"
        "  2x90MVA k=1.7100\n"
        "  3x63MVA k=1.7955\n"
        "  1x125MVA (np) k=1.1875\n"
        "  2x125MVA (np) k=2.3750\n"
    )
    good_mpc = (
        "hc_vec = sort(unique([0:1:120, 10.8, 24.48]));\n"
        "pN_rig_raw = max(0, p_F - theta_rigid .* hm_vec);\n"
        "pN_eff_lb = max(p_F - deltaC_av, p_F - theta_rigid .* hm_vec);\n"
        "% Enforce charge/discharge mutual exclusion\n"
        "Ax(4*T + t, [id(t) iw(t)]) = [1, P_b];\n"
    )
    return [
        ("script.clean", lambda: check_script_text("x.m", "disp(1);") == []),
        ("★ script.warn_off", lambda: len(check_script_text("x.m", 'warning("off","all")')) == 1),
        ("★ script.abs_path", lambda: len(check_script_text("x.m", 'p="/mnt/hdd/foo"')) == 1),
        ("★ log.glpk_fail", lambda: len(check_log_health("", "fail=2")) >= 1),
        ("★ log.exec_mis", lambda: len(check_log_health("", "fail=0 mis=3")) >= 1),
        ("★ log.bad_res", lambda: len(check_log_health("0 | 1.0e-6", "fail=0")) >= 1),
        ("data.clean", lambda: check_data_logs_clean("fig3_metrics.txt", "Source CSV: data/x.csv") == []),
        ("★ data.abs_path_home", lambda: len(check_data_logs_clean("fig3_metrics.txt", "/home/user/x.csv")) == 1),
        ("★ data.abs_path_t3", lambda: len(check_data_logs_clean("fig3_metrics.txt", "foo/.t3/bar")) == 1),
        ("★ data.abs_path_scansci", lambda: len(check_data_logs_clean("fig3_metrics.txt", "ref scansci-pdf")) == 1),
        ("fig2.clean", lambda: check_fig2_tiers(good_fig2) == []),
        (
            "★ fig2.old_heading",
            lambda: len(check_fig2_tiers(good_fig2 + "\nGB/T 6451 standard transformer tiers")) == 1,
        ),
        (
            "★ fig2.missing_np_1x125",
            lambda: len(check_fig2_tiers(good_fig2.replace("1x125MVA (np)", "1x125MVA"))) == 1,
        ),
        (
            "★ fig2.missing_np_2x125",
            lambda: len(check_fig2_tiers(good_fig2.replace("2x125MVA (np)", "2x125MVA"))) == 1,
        ),
        (
            "★ fig2.missing_2x90",
            lambda: len(check_fig2_tiers(good_fig2.replace("2x90MVA", "2x80MVA"))) == 1,
        ),
        (
            "★ fig2.missing_3x63",
            lambda: len(check_fig2_tiers(good_fig2.replace("3x63MVA", "3x50MVA"))) == 1,
        ),
        ("mpc.clean", lambda: check_mpc_invariants(good_mpc) == []),
        (
            "★ mpc.capex_double_count",
            lambda: len(check_mpc_invariants(good_mpc + "\ncapex_lim_deg = (sav_yr - deg_base_exact);")) == 1,
        ),
        (
            "★ mpc.coarse_hc_vec",
            lambda: len(check_mpc_invariants(good_mpc + "\nhc_vec = linspace(0, 120, 121);")) == 1,
        ),
        (
            "★ mpc.missing_knots",
            lambda: len(check_mpc_invariants(good_mpc.replace("24.48", "25.0"))) == 1,
        ),
        (
            "★ mpc.missing_pn_eff_lb",
            lambda: len(check_mpc_invariants(good_mpc.replace("pN_eff_lb", "pN_old"))) == 1,
        ),
        (
            "★ mpc.missing_pn_rig_raw",
            lambda: len(check_mpc_invariants(good_mpc.replace("pN_rig_raw", "pN_old"))) == 1,
        ),
        (
            "★ mpc.pn_rigid_clamped",
            lambda: len(check_mpc_invariants(good_mpc + "\npN_rigid = max(0, p_F);")) == 1,
        ),
        (
            "★ mpc.horizon_min_T_bug",
            lambda: len(check_mpc_invariants(good_mpc + "\nh_idx = min(T, t:(t + H - 1));")) == 1,
        ),
        (
            "★ mpc.missing_mutex",
            lambda: len(check_mpc_invariants(good_mpc.replace("[id(t) iw(t)]", "[id(t)]"))) == 1,
        ),
    ]


GATE = meta(
    "Octave input & solver gate",
    "verify Octave scripts suppress no warnings, leak no paths, and metric logs are fresh",
    runs_at="commit",
)

if __name__ == "__main__":
    sys.exit(main_selftest_or(sys.argv[1:], "check_octave_inputs", _cases, run))
