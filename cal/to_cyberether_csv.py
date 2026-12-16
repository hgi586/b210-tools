#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Convert a scale from analyze_rx.py to the calibration file proposed for CyberEther.

The output has one row per RX gain and one column per frequency in MHz. A
`level_dbm` row gives the source level at each frequency (here, what the
power meter read), and each cell is the tone level in dBFS read at that gain
and frequency. It is the same layout as a file filled by hand from a signal
generator and a marker: CyberEther computes K = level_dbm - reading + gain
and shows dBm = dBFS - gain + K. See luigifcruz/CyberEther#515.

Readings flagged during the measurement (clipped, low SNR) stay empty.
"""
import argparse
import csv
import math


def read_scale(path):
    """(frequency in Hz, gain) -> dBFS reading, and frequency -> source dBm."""
    readings, levels = {}, {}
    with open(path) as file:
        for row in csv.DictReader(line for line in file if not line.startswith("#")):
            hz = int(row["freq_hz"])
            gain = float(row["rx_gain"])
            try:
                source = float(row["source_dbm"])
                dbfs = float(row["signal_dbfs"])
                scale = float(row["dbm_at_0dbfs"])
            except (KeyError, ValueError):
                continue
            if math.isfinite(source):
                levels[hz] = source
            if math.isfinite(dbfs) and math.isfinite(scale):
                readings[(hz, gain)] = dbfs
    return readings, levels


def number(value, digits):
    text = f"{value:.{digits}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("scale", help="CSV written by analyze_rx.py")
    parser.add_argument("output", help="calibration CSV to write, e.g. calibration-<serial>.csv")
    parser.add_argument("--gains", type=float, nargs="+", help="keep only these gains (default: all)")
    parser.add_argument("--digits", type=int, default=2, help="decimals in the output")
    args = parser.parse_args()

    readings, levels = read_scale(args.scale)
    frequencies = sorted(levels)
    gains = sorted({gain for _, gain in readings})
    if args.gains:
        wanted = set(args.gains)
        gains = [gain for gain in gains if gain in wanted]
    if not frequencies or not gains:
        raise SystemExit("no usable readings")

    with open(args.output, "w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["gain_db"] + [number(hz / 1e6, 6) for hz in frequencies])
        writer.writerow(["level_dbm"] + [number(levels[hz], args.digits) for hz in frequencies])
        for gain in gains:
            cells = [number(readings[(hz, gain)], args.digits) if (hz, gain) in readings else ""
                     for hz in frequencies]
            writer.writerow([number(gain, 2)] + cells)

    filled = sum(1 for key in readings if key[1] in set(gains))
    print(f"{args.output}: {len(gains)} gains x {len(frequencies)} frequencies, "
          f"{filled} readings, {len(gains) * len(frequencies) - filled} empty")


if __name__ == "__main__":
    main()
