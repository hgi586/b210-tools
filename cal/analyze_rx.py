#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare a leakage run with a signal run of measure_rx.py.

- Scale: the input power (dBm) that reads 0 dBFS, per frequency and RX gain,
  from the source power the meter read during the leakage run.
- Leakage ratio: leakage level minus signal level at the same gain, and the
  worst error it can cause on the signal reading, 20 log(1 + 10^(ratio/20)).
"""
import argparse
import csv
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

SURFACE = "#fcfcfb"
TEXT = "#0b0b0b"
MUTED = "#52514e"
GRID = "#e4e3df"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]


def load(path):
    rows = defaultdict(dict)
    source = {}
    with open(path) as file:
        for row in csv.DictReader(line for line in file if not line.startswith("#")):
            hz, gain = int(row["freq_hz"]), float(row["rx_gain"])
            rows[hz][gain] = (float(row["tone_dbfs"]), row["flag"])
            if row["source_dbm"]:
                source[hz] = float(row["source_dbm"])
    return rows, source


def style(axis):
    axis.set_facecolor(SURFACE)
    axis.grid(True, color=GRID, linewidth=0.8)
    axis.tick_params(colors=MUTED, labelsize=9)
    for side in ("top", "right"):
        axis.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        axis.spines[side].set_color(GRID)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("leak", help="run with 50 ohm on the RX port and --meter")
    parser.add_argument("signal", help="run with the chain on the RX port, same TX settings")
    parser.add_argument("--scale-gains", type=float, nargs="+", default=[0, 10, 20, 30])
    parser.add_argument("--csv", required=True)
    parser.add_argument("--png", required=True)
    args = parser.parse_args()

    leak, source = load(args.leak)
    signal, _ = load(args.signal)

    ratios = {}
    with open(args.csv, "w") as file:
        file.write("freq_hz,rx_gain,source_dbm,signal_dbfs,dbm_at_0dbfs,leak_dbfs,leak_ratio_db,leak_flag\n")
        for hz in sorted(signal):
            per_gain = []
            for gain, (level, flag) in sorted(signal[hz].items()):
                if flag:
                    continue
                scale = source[hz] - level
                leak_level, leak_flag = leak.get(hz, {}).get(gain, (float("nan"), "missing"))
                ratio = leak_level - level
                if leak_flag in ("", "low_snr"):
                    per_gain.append((ratio, leak_flag))
                file.write(f"{hz},{gain:g},{source[hz]:.3f},{level:.3f},{scale:.3f},"
                           f"{leak_level:.3f},{ratio:.2f},{leak_flag}\n")
            measured = [ratio for ratio, flag in per_gain if not flag]
            ratios[hz] = (max(measured) if measured else None,
                          max((ratio for ratio, _ in per_gain), default=None))

    figure, (top, bottom) = plt.subplots(2, 1, figsize=(10, 7.5), sharex=True, facecolor=SURFACE,
                                         gridspec_kw={"hspace": 0.28})
    for axis in (top, bottom):
        style(axis)

    mhz = np.array(sorted(ratios)) / 1e6
    worst = np.array([ratios[hz][0] if ratios[hz][0] is not None else np.nan for hz in sorted(ratios)])
    top.plot(mhz, worst, color=SERIES[0], linewidth=2)
    for threshold, label in ((-40, "-40 dB: error < 0.09 dB"), (-50, "-50 dB: error < 0.03 dB")):
        top.axhline(threshold, color=MUTED, linewidth=1, linestyle="--")
        top.annotate(label, (mhz[-1], threshold), xytext=(4, 3), textcoords="offset points",
                     fontsize=8, color=MUTED, ha="right")
    top.set_title("Leakage relative to the signal (worst gain)", loc="left", fontsize=11, color=TEXT)
    top.set_ylabel("dB", color=MUTED)

    for gain, color in zip(args.scale_gains, SERIES):
        points = [(hz / 1e6, source[hz] - signal[hz][gain][0]) for hz in sorted(signal)
                  if gain in signal[hz] and not signal[hz][gain][1]]
        if not points:
            continue
        x, y = zip(*points)
        top_label = f"gain {gain:g}"
        bottom.plot(x, y, color=color, linewidth=2, label=top_label)
        bottom.annotate(top_label, (x[-1], y[-1]), xytext=(6, 0), textcoords="offset points",
                        va="center", fontsize=9, color=TEXT)
    bottom.set_title("Input power that reads 0 dBFS", loc="left", fontsize=11, color=TEXT)
    bottom.set_ylabel("dBm", color=MUTED)
    bottom.set_xlabel("MHz", color=MUTED)
    bottom.legend(frameon=False, fontsize=9, labelcolor=TEXT, loc="upper left")
    top.set_xlim(0, mhz[-1] * 1.08)

    figure.savefig(args.png, dpi=130, bbox_inches="tight", facecolor=SURFACE)
    valid = worst[~np.isnan(worst)]
    if len(valid):
        index = int(np.nanargmax(worst))
        error = 20 * np.log10(1 + 10 ** (worst[index] / 20))
        print(f"worst leakage ratio {worst[index]:.1f} dB at {mhz[index]:.0f} MHz "
              f"(error up to {error:.3f} dB); median {np.median(valid):.1f} dB")
    print(f"{np.sum(np.isnan(worst))} frequencies with leakage below the noise at every usable gain")


if __name__ == "__main__":
    main()
