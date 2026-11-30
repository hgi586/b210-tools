#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check a receiver scale against a new signal run.

The scale (from analyze_rx.py) gives the input power that reads 0 dBFS per
frequency and gain, and the source power the meter read. A new signal run of
measure_rx.py, made after reconnecting the cable, gives fresh dBFS readings:
each reading plus the scale must give back the source power. The script prints
the error per band and per gain, and the worst points.
"""
import argparse
import csv

import numpy as np

BANDS = [(0, 1000), (1000, 3500), (3500, 4050), (4050, 5500), (5500, 6000)]


def load(path, key):
    values = {}
    with open(path) as file:
        for row in csv.DictReader(line for line in file if not line.startswith("#")):
            if row.get("flag", ""):
                continue
            try:
                values[(int(row["freq_hz"]) // 1000000, float(row["rx_gain"]))] = float(row[key])
            except (KeyError, ValueError):
                pass
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("scale", help="CSV written by analyze_rx.py")
    parser.add_argument("signal", help="new measure_rx.py signal run")
    args = parser.parse_args()

    scale = load(args.scale, "dbm_at_0dbfs")
    source = {key[0]: value for key, value in load(args.scale, "source_dbm").items()}
    reading = load(args.signal, "tone_dbfs")
    rows = np.array([(mhz, gain, dbfs + scale[(mhz, gain)] - source[mhz])
                     for (mhz, gain), dbfs in reading.items()
                     if (mhz, gain) in scale and np.isfinite(scale[(mhz, gain)])])
    if not len(rows):
        raise SystemExit("no common frequency and gain")
    error = rows[:, 2]
    print(f"{len(rows)} points: median {np.median(error):+.3f} dB, "
          f"5-95 % {np.percentile(error, 5):+.3f} to {np.percentile(error, 95):+.3f} dB, "
          f"worst {np.abs(error).max():.3f} dB")
    for low, high in BANDS:
        mask = (rows[:, 0] >= low) & (rows[:, 0] < high)
        if mask.any():
            print(f"  {low:5d}-{high:5d} MHz  {mask.sum():4d} points  median {np.median(error[mask]):+.3f}  "
                  f"worst {np.abs(error[mask]).max():.3f} dB")
    for gain in sorted(set(rows[:, 1])):
        mask = rows[:, 1] == gain
        print(f"  gain {gain:4.0f}  {mask.sum():4d} points  median {np.median(error[mask]):+.3f}  "
              f"worst {np.abs(error[mask]).max():.3f} dB")
    worst = rows[np.argsort(-np.abs(error))][:6]
    print("worst points: " + ", ".join(f"{mhz:.0f} MHz gain {gain:.0f} {err:+.2f} dB"
                                       for mhz, gain, err in worst))


if __name__ == "__main__":
    main()
