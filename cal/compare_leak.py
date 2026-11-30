#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare two leakage runs of measure_rx.py made at different TX gains.

If the leak comes from the transmit chain after the TX gain stage, it moves
with the TX gain dB for dB, like the source power does; the script prints
both changes per frequency and plots them.
"""
import argparse

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from compare_pad import MUTED, SERIES, SURFACE, TEXT, style  # noqa: E402
from plot_leak import referred_leak  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("reference", help="leakage run the other is compared with")
    parser.add_argument("other")
    parser.add_argument("--name", default="change", help="what changed between the runs, for the title")
    parser.add_argument("--gain", type=float, default=40, help="RX gain the leakage is referred to, dB")
    parser.add_argument("--png", required=True)
    args = parser.parse_args()

    freqs_a, leak_a, source_a = referred_leak(args.reference, args.gain)
    freqs_b, leak_b, source_b = referred_leak(args.other, args.gain)
    freqs = sorted(set(freqs_a) & set(freqs_b))
    leak_a = dict(zip(freqs_a, leak_a))
    leak_b = dict(zip(freqs_b, leak_b))
    mhz = np.array(freqs) / 1e6
    leak_change = np.array([leak_b[hz] - leak_a[hz] for hz in freqs])
    source_change = np.array([source_b[hz] - source_a[hz] for hz in freqs])

    for hz, leak, source in zip(freqs, leak_change, source_change):
        print(f"{hz / 1e6:8.1f} MHz  leak {leak:+7.2f} dB  source {source:+7.2f} dB")
    valid = ~np.isnan(leak_change)
    print(f"leak change: median {np.median(leak_change[valid]):+.2f} dB, "
          f"{np.min(leak_change[valid]):+.2f} to {np.max(leak_change[valid]):+.2f} dB "
          f"over {np.sum(valid)} frequencies")
    print(f"source change: median {np.median(source_change):+.2f} dB, "
          f"{np.min(source_change):+.2f} to {np.max(source_change):+.2f} dB")

    figure, axis = plt.subplots(figsize=(10, 4.5), facecolor=SURFACE)
    style(axis)
    for values, color, label in ((source_change, SERIES[1], "source at the sensor"),
                                 (leak_change, SERIES[0], f"leaked tone, RX gain {args.gain:g}")):
        axis.plot(mhz, values, color=color, linewidth=2)
        last = np.flatnonzero(~np.isnan(values))[-1]
        axis.annotate(label, (mhz[last], values[last]), xytext=(6, 0), textcoords="offset points",
                      va="center", fontsize=9, color=TEXT)
    axis.set_title(f"Level change, {args.name}", loc="left", fontsize=11, color=TEXT)
    axis.set_ylabel("dB", color=MUTED)
    axis.set_xlabel("MHz", color=MUTED)
    axis.set_xlim(0, mhz[-1] * 1.22)
    figure.savefig(args.png, dpi=130, bbox_inches="tight", facecolor=SURFACE)


if __name__ == "__main__":
    main()
