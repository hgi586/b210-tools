#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Attenuation of a pad by substitution: two source sweeps at the same TX gain,
one without the pad and one with it, give its loss at each frequency."""
import argparse
import csv

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

SURFACE = "#fcfcfb"
TEXT = "#0b0b0b"
MUTED = "#52514e"
GRID = "#e4e3df"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a"]


def load(path):
    with open(path) as file:
        rows = list(csv.DictReader(line for line in file if not line.startswith("#")))
    return {
        "mhz": np.array([int(row["freq_hz"]) / 1e6 for row in rows]),
        "dbm": np.array([float(row["power_dbm"]) for row in rows]),
        "temp": np.array([float(row["temp_c"]) for row in rows]),
    }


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
    parser.add_argument("without", help="sweep without the pad")
    parser.add_argument("with_pad", help="sweep with the pad, same TX gain")
    parser.add_argument("--name", default="SMA pad")
    parser.add_argument("--csv", required=True, help="output attenuation table")
    parser.add_argument("--png", required=True, help="output plot")
    args = parser.parse_args()

    without, with_pad = load(args.without), load(args.with_pad)
    if not np.array_equal(without["mhz"], with_pad["mhz"]):
        raise SystemExit("the two sweeps do not cover the same frequencies")
    mhz = without["mhz"]
    loss = without["dbm"] - with_pad["dbm"]

    with open(args.csv, "w") as file:
        file.write(f"# {args.name} attenuation by substitution: {args.without} minus {args.with_pad}\n")
        file.write("mhz,attenuation_db,temp_without_c,temp_with_c\n")
        for row in zip(mhz, loss, without["temp"], with_pad["temp"]):
            file.write("{:.0f},{:.3f},{:.1f},{:.1f}\n".format(*row))

    figure, (top, bottom) = plt.subplots(2, 1, figsize=(10, 7.5), sharex=True, facecolor=SURFACE,
                                         gridspec_kw={"height_ratios": [1, 1], "hspace": 0.28})
    for axis in (top, bottom):
        style(axis)

    for data, label, color in ((without, "without pad", SERIES[0]), (with_pad, "with pad", SERIES[1])):
        top.plot(mhz, data["dbm"], color=color, linewidth=2, label=label)
        top.annotate(label, (mhz[-1], data["dbm"][-1]), xytext=(6, 0), textcoords="offset points",
                     va="center", fontsize=9, color=TEXT)
    top.set_title("Power at the sensor, same TX gain", loc="left", fontsize=11, color=TEXT)
    top.set_ylabel("dBm", color=MUTED)
    top.legend(frameon=False, fontsize=9, labelcolor=TEXT, loc="lower left")

    bottom.plot(mhz, loss, color=SERIES[0], linewidth=2)
    bottom.set_title(f"{args.name} attenuation (difference)", loc="left", fontsize=11, color=TEXT)
    bottom.set_ylabel("dB", color=MUTED)
    bottom.set_xlabel("MHz", color=MUTED)
    for index in (int(np.argmin(loss)), int(np.argmax(loss))):
        bottom.annotate(f"{loss[index]:.2f} dB @ {mhz[index]:.0f}", (mhz[index], loss[index]),
                        xytext=(0, 8 if index == int(np.argmax(loss)) else -14), textcoords="offset points",
                        ha="center", fontsize=9, color=TEXT)
    bottom.margins(x=0.02, y=0.25)
    top.set_xlim(0, mhz[-1] * 1.08)

    figure.savefig(args.png, dpi=130, bbox_inches="tight", facecolor=SURFACE)
    print(f"{args.name}: {loss.min():.2f} to {loss.max():.2f} dB, mean {loss.mean():.2f} dB")
    print(f"temperature without {without['temp'].min():.1f}-{without['temp'].max():.1f} C, "
          f"with {with_pad['temp'].min():.1f}-{with_pad['temp'].max():.1f} C")


if __name__ == "__main__":
    main()
