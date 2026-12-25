#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Shenli Yao
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Step 1: Compute deterministic summary metrics from synthetic data/samples.csv."""

from __future__ import annotations

import csv
import sys
from pathlib import Path


def compute(data_dir: Path) -> Path:
    src = data_dir / "samples.csv"
    rows = list(csv.DictReader(src.read_text(encoding="utf-8").splitlines()))
    vals = [float(r["reading"]) for r in rows]
    if not vals:
        raise ValueError(f"No readings found in {src}")
    n = len(vals)
    mean_v = sum(vals) / n
    min_v = min(vals)
    max_v = max(vals)
    span_v = max_v - min_v
    lines = [
        "# Synthetic calibration metrics (computed by compute.py)",
        f"n_samples={n}",
        f"mean_reading={mean_v:.2f}",
        f"min_reading={min_v:.2f}",
        f"max_reading={max_v:.2f}",
        f"span_reading={span_v:.2f}",
    ]
    out = data_dir / "demo_metrics.txt"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return out


def main() -> int:
    data_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "data"
    out = compute(data_dir)
    print(f"COMPUTED: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
