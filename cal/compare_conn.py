#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare RX1 connections: median of each group of measure_rx.py runs against
the baseline group. Frequencies whose baseline spread is >= --stable dB are
B210 tuning-state jumps and are reported apart.
Usage: compare_conn.py --base data/rep-rx1-cw-0?.csv --conn data/rep-rx1-cw-2?.csv"""
import argparse
import csv

import numpy as np


def load(path):
    levels = {}
    with open(path) as file:
        for row in csv.DictReader(line for line in file if not line.startswith("#")):
            if not row["flag"]:
                levels[int(row["freq_hz"]) // 1000000] = float(row["tone_dbfs"])
    return levels


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", nargs="+", required=True)
    parser.add_argument("--conn", nargs="+", required=True)
    parser.add_argument("--stable", type=float, default=0.1)
    args = parser.parse_args()
    base = [load(p) for p in args.base]
    conn = [load(p) for p in args.conn]
    freqs = sorted(set.intersection(*(set(r) for r in base + conn)))
    stable_diffs, all_diffs = [], []
    print("  MHz  stable  base_med  conn_med   diff  conn_spread")
    for f in freqs:
        stable = np.ptp([r[f] for r in base]) < args.stable
        diff = np.median([r[f] for r in conn]) - np.median([r[f] for r in base])
        all_diffs.append(diff)
        if stable:
            stable_diffs.append(diff)
        print(f"{f:5d}  {'yes' if stable else ' - '}   {np.median([r[f] for r in base]):8.2f}  "
              f"{np.median([r[f] for r in conn]):8.2f}  {diff:+.2f}   {np.ptp([r[f] for r in conn]):.2f}")
    print(f"stable freqs ({len(stable_diffs)}): median diff {np.median(stable_diffs):+.3f} dB, "
          f"max |diff| {np.max(np.abs(stable_diffs)):.3f} dB")
    print(f"all freqs: max |diff| {np.max(np.abs(all_diffs)):.3f} dB")


if __name__ == "__main__":
    main()
