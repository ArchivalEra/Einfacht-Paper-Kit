#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Step 2: Strictly extract metrics from demo_metrics.txt into data/metrics.json."""

from __future__ import annotations

import re
import sys
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(KIT_ROOT / "tools"))

from assembly import require_match, sha256_file, write_json_deterministic  # noqa: E402


def export_metrics(data_dir: Path) -> Path:
    log_path = data_dir / "demo_metrics.txt"
    csv_path = data_dir / "samples.csv"
    text = log_path.read_text(encoding="utf-8")
    scalars = {
        "n_samples": require_match(r"^n_samples=(\d+)$", text, "n_samples", flags=re.MULTILINE).group(1),
        "mean_reading": require_match(r"^mean_reading=([0-9.]+)$", text, "mean_reading", flags=re.MULTILINE).group(1),
        "min_reading": require_match(r"^min_reading=([0-9.]+)$", text, "min_reading", flags=re.MULTILINE).group(1),
        "max_reading": require_match(r"^max_reading=([0-9.]+)$", text, "max_reading", flags=re.MULTILINE).group(1),
        "span_reading": require_match(r"^span_reading=([0-9.]+)$", text, "span_reading", flags=re.MULTILINE).group(1),
    }
    payload = {
        "schema": 1,
        "source_csv_sha256": sha256_file(csv_path),
        "source_log_sha256": sha256_file(log_path),
        "scalars": scalars,
    }
    out = data_dir / "metrics.json"
    write_json_deterministic(out, payload)
    return out


def main() -> int:
    data_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "data"
    out = export_metrics(data_dir)
    print(f"EXPORTED: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
