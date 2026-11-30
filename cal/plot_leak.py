#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Plot a leakage run of measure_rx.py: the leaked tone (with a 50 ohm load
on the RX port) at one RX gain, and the source power read at the same time."""
import argparse
import csv
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from compare_pad import MUTED, SERIES, SURFACE, TEXT, style  # noqa: E402


def referred_leak(path, gain):
    """Frequencies (Hz), leaked tone referred to `gain` (dBFS) and source power
    (dBm) of a leakage run. The leaked tone follows the RX gain 1 dB per dB,
    so every usable gain is referred to `gain` and the median taken."""
    with open(path) as file:
        rows = list(csv.DictReader(line for line in file if not line.startswith("#")))
    referred = defaultdict(list)
    source = {}
    for row in rows:
        hz = int(row["freq_hz"])
        source[hz] = float(row["source_dbm"])
        if not row["flag"]:
            referred[hz].append(float(row["tone_dbfs"]) - float(row["rx_gain"]) + gain)
    freqs = sorted(source)
    leak = np.array([np.median(referred[hz]) if referred[hz] else np.nan for hz in freqs])
    return freqs, leak, source


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("leak")
    parser.add_argument("--gain", type=float, default=40, help="RX gain the leakage is shown at, dB")
    parser.add_argument("--png", required=True)
    args = parser.parse_args()

    freqs, leak, source = referred_leak(args.leak, args.gain)
    mhz = np.array(freqs) / 1e6

    figure, (top, bottom) = plt.subplots(2, 1, figsize=(10, 7.5), sharex=True, facecolor=SURFACE,
                                         gridspec_kw={"hspace": 0.3})
    for axis in (top, bottom):
        style(axis)
    top.plot(mhz, leak, color=SERIES[0], linewidth=2)
    top.set_title(f"Leaked tone, 50 Ω on the RX port, RX gain {args.gain:g}", loc="left", fontsize=11, color=TEXT)
    top.set_ylabel("dBFS", color=MUTED)
    peak = int(np.nanargmax(leak))
    top.annotate(f"{leak[peak]:.1f} dBFS @ {mhz[peak]:.0f} MHz", (mhz[peak], leak[peak]), xytext=(10, -2),
                 textcoords="offset points", ha="left", va="center", fontsize=9, color=TEXT)
    top.margins(y=0.12)
    bottom.plot(mhz, [source[hz] for hz in freqs], color=SERIES[1], linewidth=2)
    bottom.set_title("Source at the end of the chain, read at the same time", loc="left", fontsize=11, color=TEXT)
    bottom.set_ylabel("dBm", color=MUTED)
    bottom.set_xlabel("MHz", color=MUTED)
    top.set_xlim(0, mhz[-1] * 1.04)
    figure.savefig(args.png, dpi=130, bbox_inches="tight", facecolor=SURFACE)


if __name__ == "__main__":
    main()
