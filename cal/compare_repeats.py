#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Print the tone level of several measure_rx.py runs against the first one,
per frequency and gain, with the spread across runs."""
import argparse
import csv

import numpy as np


def load(path):
    levels = {}
    with open(path) as file:
        for row in csv.DictReader(line for line in file if not line.startswith("#")):
            if not row["flag"]:
                levels[(int(row["freq_hz"]), float(row["rx_gain"]))] = float(row["tone_dbfs"])
    return levels


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", nargs="+")
    args = parser.parse_args()

    runs = [load(path) for path in args.runs]
    keys = sorted(set.intersection(*(set(run) for run in runs)))
    print("     MHz  gain  " + "  ".join(f"run{i} - run0" for i in range(1, len(runs))) + "   spread")
    spreads = []
    for key in keys:
        values = np.array([run[key] for run in runs])
        spreads.append(np.ptp(values))
        print(f"{key[0] / 1e6:8.0f}  {key[1]:4g}  " + "  ".join(f"{v - values[0]:+11.2f}" for v in values[1:])
              + f"   {spreads[-1]:6.2f}")
    print(f"spread across runs: median {np.median(spreads):.2f} dB, max {np.max(spreads):.2f} dB")


if __name__ == "__main__":
    main()
