#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Zero and calibrate the HP 437B with its sensor on POWER REF.

Setup: the sensor on the POWER REF output, through the HP 11708A 30 dB
reference attenuator for a diode sensor (8481D). After calibration the
script reads the reference a few times, which should give 0 dBm without
the attenuator and -30 dBm with it.
"""
import argparse
import statistics

from hp437b import HP437B


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ref_cf", type=float, help="sensor reference cal factor in %% (REF CF on its label)")
    parser.add_argument("--readings", type=int, default=5)
    args = parser.parse_args()

    with HP437B() as meter:
        print(meter.identity())
        meter.log_units()
        print("Zeroing...")
        meter.zero()
        print("Calibrating...")
        meter.calibrate(args.ref_cf)
        # The last sweep may have left another cal factor set.
        meter.set_cal_factor(args.ref_cf)
        meter.reference(True)
        readings = [meter.measure() for _ in range(args.readings)]
        meter.reference(False)
        print("Reference readings (dBm):", " ".join(f"{r:.3f}" for r in readings))
        print(f"Mean {statistics.mean(readings):.3f} dBm, spread {max(readings) - min(readings):.3f} dB")


if __name__ == "__main__":
    main()
