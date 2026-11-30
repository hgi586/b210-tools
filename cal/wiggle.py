#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Watch the received tone live at a few frequencies while someone moves a
cable or presses on a connector, to find mechanical contact problems.

Each line shows the elapsed time and each frequency's level relative to the
median of the first cycles (taken without touching anything); deviations
above --mark are flagged. All readings also go to a CSV file.
"""
import argparse
import datetime
import os
import time

import numpy as np

import b210

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--freq", type=float, nargs="+", default=[4200, 4800, 6000], help="MHz")
    parser.add_argument("--tx-channel", type=int, default=0)
    parser.add_argument("--tx-gain", type=float, default=54)
    parser.add_argument("--rx-gain", type=float, default=20)
    parser.add_argument("--duration", type=float, default=150, help="s")
    parser.add_argument("--baseline", type=int, default=5, help="cycles taken as the reference")
    parser.add_argument("--mark", type=float, default=0.3, help="flag deviations above this, dB")
    parser.add_argument("--output", help="CSV file (default: data/wiggle-<time>.csv)")
    args = parser.parse_args()

    stamp = datetime.datetime.now()
    output = args.output or os.path.join(HERE, "data", f"wiggle-{stamp:%Y%m%d-%H%M%S}.csv")
    usrp = b210.open_b210(61.44e6)
    usrp.set_tx_antenna("TX/RX", args.tx_channel)
    usrp.set_tx_gain(args.tx_gain, args.tx_channel)
    receiver = b210.BurstReceiver(usrp, 0, 61.44e6, "RX2", 65536, 16384)
    rate = usrp.get_rx_rate(0)
    usrp.set_rx_gain(args.rx_gain, 0)
    freqs = [f * 1e6 for f in args.freq]

    with open(output, "w") as csv, \
            b210.ToneTransmitter(usrp, args.tx_channel, 0.5, 3.84e6):
        csv.write(f"# wiggle test {stamp:%Y-%m-%d %H:%M:%S}, tx channel {args.tx_channel}, "
                  f"tx gain {args.tx_gain}, rx gain {args.rx_gain}\n")
        csv.write("elapsed_s,freq_hz,tone_dbfs\n")
        print("\nDo not touch anything until the reference is taken.\n", flush=True)
        reference = None
        history = []
        start = time.time()
        while time.time() - start < args.duration:
            levels = []
            for hz in freqs:
                usrp.set_tx_freq(b210.tune_request(hz, 1e6), args.tx_channel)
                usrp.set_rx_freq(b210.lo_tune_request(hz - 1e6), 0)
                b210.wait_lo_locked(usrp.get_tx_sensor, args.tx_channel)
                b210.wait_lo_locked(usrp.get_rx_sensor, 0)
                time.sleep(0.03)
                samples = receiver.capture()
                level = b210.tone_level(samples, rate, 1e6)[0] if samples is not None else float("nan")
                levels.append(level)
                csv.write(f"{time.time() - start:.2f},{hz:.0f},{level:.3f}\n")
            csv.flush()
            elapsed = time.time() - start
            if reference is None:
                history.append(levels)
                if len(history) == args.baseline:
                    reference = np.median(history, axis=0)
                    print(f"{elapsed:6.1f} s  reference taken: "
                          + "  ".join(f"{f:g} MHz {r:.2f} dBFS" for f, r in zip(args.freq, reference))
                          + "\n\n>>> GO: move the cable / press on the connector now <<<\n", flush=True)
                continue
            cells = []
            for f, level, ref in zip(args.freq, levels, reference):
                dev = level - ref
                cells.append(f"{f:5g}: {dev:+6.2f}{' <--' if abs(dev) > args.mark else '    '}")
            print(f"{elapsed:6.1f} s   " + "   ".join(cells), flush=True)
    print(f"\nDone. Readings in {output}", flush=True)


if __name__ == "__main__":
    main()
