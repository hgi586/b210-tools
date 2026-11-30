#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare the receiver scales (input power that reads 0 dBFS) obtained with
two transmit channels, from two CSV files written by analyze_rx.py.

The two sources leak into the receiver differently, so the scales may differ
by up to the sum of the two worst-case leak errors; a larger difference
points at another error. The script also picks, per frequency, the channel
whose leak is lower.
"""
import argparse
import csv
import math
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from compare_pad import GRID, MUTED, SERIES, SURFACE, TEXT, style  # noqa: E402


def load(path):
    """Per frequency: {gain: dBm at 0 dBFS}, and the worst leak ratio (dB)."""
    scale = defaultdict(dict)
    worst = {}
    with open(path) as file:
        for row in csv.DictReader(file):
            hz, gain = int(row["freq_hz"]), float(row["rx_gain"])
            scale[hz][gain] = float(row["dbm_at_0dbfs"])
            # A leak below the noise (low_snr) still bounds the ratio from above.
            if row["leak_flag"] in ("", "low_snr"):
                worst[hz] = max(worst.get(hz, -math.inf), float(row["leak_ratio_db"]))
    return scale, worst


def leak_error(ratio):
    return 20 * math.log10(1 + 10 ** (ratio / 20)) if ratio > -math.inf else 0.0


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("a")
    parser.add_argument("b")
    parser.add_argument("--names", nargs=2, default=["channel A", "channel B"])
    parser.add_argument("--png", required=True)
    args = parser.parse_args()

    scale_a, worst_a = load(args.a)
    scale_b, worst_b = load(args.b)
    freqs = sorted(set(scale_a) & set(scale_b))
    mhz = np.array(freqs) / 1e6

    difference, spread, bound = [], [], []
    print("     MHz  gains   B-A dB  spread   bound   leak A   leak B  pick")
    for hz in freqs:
        gains = sorted(set(scale_a[hz]) & set(scale_b[hz]))
        diffs = [scale_b[hz][g] - scale_a[hz][g] for g in gains]
        ratio_a, ratio_b = worst_a.get(hz, -math.inf), worst_b.get(hz, -math.inf)
        difference.append(np.median(diffs) if diffs else np.nan)
        spread.append(max(diffs) - min(diffs) if diffs else np.nan)
        bound.append(leak_error(ratio_a) + leak_error(ratio_b))
        pick = args.names[0] if ratio_a <= ratio_b else args.names[1]
        print(f"{hz / 1e6:8.1f}  {len(gains):5d}  {difference[-1]:+7.3f}  {spread[-1]:6.3f}  {bound[-1]:6.3f}"
              f"  {ratio_a:7.1f}  {ratio_b:7.1f}  {pick}")
    difference, bound = np.array(difference), np.array(bound)
    valid = ~np.isnan(difference)
    outside = np.sum(np.abs(difference[valid]) > bound[valid])
    print(f"B-A: median {np.median(difference[valid]):+.3f} dB, "
          f"{np.min(difference[valid]):+.3f} to {np.max(difference[valid]):+.3f} dB; "
          f"{outside} of {np.sum(valid)} frequencies outside the leak bound")
    best = [min(worst_a.get(hz, -math.inf), worst_b.get(hz, -math.inf)) for hz in freqs]
    print(f"worst leak error keeping the better channel per frequency: {max(map(leak_error, best)):.3f} dB")

    figure, (top, bottom) = plt.subplots(2, 1, figsize=(10, 7.5), sharex=True, facecolor=SURFACE,
                                         gridspec_kw={"hspace": 0.28})
    for axis in (top, bottom):
        style(axis)
    top.fill_between(mhz, -bound, bound, color=GRID, linewidth=0)
    top.plot(mhz, difference, color=SERIES[0], linewidth=2)
    top.annotate("worst-case leak error, both channels", (mhz[-1], bound[-1]), xytext=(6, 0),
                 textcoords="offset points", va="center", fontsize=9, color=MUTED)
    top.set_title(f"Scale difference, {args.names[1]} minus {args.names[0]} (median over common gains)",
                  loc="left", fontsize=11, color=TEXT)
    top.set_ylabel("dB", color=MUTED)

    for worst, color, name in ((worst_a, SERIES[0], args.names[0]), (worst_b, SERIES[1], args.names[1])):
        values = np.array([worst.get(hz, np.nan) for hz in freqs])
        values[np.isinf(values)] = np.nan
        bottom.plot(mhz, values, color=color, linewidth=2, label=name)
        last = np.flatnonzero(~np.isnan(values))[-1]
        bottom.annotate(name, (mhz[last], values[last]), xytext=(6, 0), textcoords="offset points",
                        va="center", fontsize=9, color=TEXT)
    bottom.set_title("Leakage relative to the signal (worst gain)", loc="left", fontsize=11, color=TEXT)
    bottom.set_ylabel("dB", color=MUTED)
    bottom.set_xlabel("MHz", color=MUTED)
    bottom.legend(frameon=False, fontsize=9, labelcolor=TEXT, loc="upper left")
    top.set_xlim(0, mhz[-1] * 1.25)
    figure.savefig(args.png, dpi=130, bbox_inches="tight", facecolor=SURFACE)


if __name__ == "__main__":
    main()
