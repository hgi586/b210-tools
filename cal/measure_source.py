#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure the B210 transmitter's output power against frequency with the HP 437B.

Setup: B210 TX/RX -> the chain under test -> power sensor, with the meter
already zeroed and calibrated (zero_cal.py). The power read is what the
chain delivers to a 50 ohm load at its end; the script sets the sensor cal
factor for each frequency and writes one CSV row per frequency as it goes.
"""
import argparse
import datetime
import os
import statistics
import time

import b210
import sweep
from hp437b import HP437B
from sensor import CalFactorTable

HERE = os.path.dirname(os.path.abspath(__file__))


class PowerLimitError(RuntimeError):
    pass


def add_limit_arg(parser):
    parser.add_argument("--max-power", type=float, default=-20,
                        help="stop if the sensor reads above this, dBm (top of the 8481D square-law range)")


def read_power(meter, transmitter, count, max_spread, limit):
    """Settled readings with no underflow during them, and a small spread.
    Raises PowerLimitError at the first reading above limit; leaving the
    transmitter's context then stops the tone."""
    for _ in range(3):
        underflows = transmitter.underflows
        readings = []
        for _ in range(count):
            readings.append(meter.measure())
            if readings[-1] > limit:
                raise PowerLimitError(f"sensor reads {readings[-1]:.2f} dBm, above {limit:g} dBm")
        spread = max(readings) - min(readings)
        if transmitter.underflows == underflows and spread <= max_spread:
            break
    return statistics.mean(readings), spread, transmitter.underflows - underflows


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sweep.add_frequency_args(parser)
    sweep.add_tx_args(parser)
    parser.add_argument("--sensor", default=os.path.join(HERE, "sensors", "8481D.csv"))
    parser.add_argument("--readings", type=int, default=3, help="meter readings averaged per frequency")
    parser.add_argument("--max-spread", type=float, default=0.03, help="re-read above this spread, dB")
    parser.add_argument("--settle", type=float, default=0.3, help="wait after tuning, s")
    add_limit_arg(parser)
    parser.add_argument("--setup", required=True, help="what sits between TX/RX and the sensor")
    parser.add_argument("--output", help="CSV file (default: data/source-<serial>-<time>.csv)")
    args = parser.parse_args()

    table = CalFactorTable(args.sensor)
    plan = sweep.frequencies(args)
    for hz in plan:
        table.cal_factor(hz)

    usrp = b210.open_b210(args.mcr)
    serial = b210.serial(usrp)
    stamp = datetime.datetime.now()
    output = args.output or os.path.join(HERE, "data", f"source-{serial}-{stamp:%Y%m%d-%H%M%S}.csv")
    os.makedirs(os.path.dirname(output), exist_ok=True)

    usrp.set_tx_antenna("TX/RX", args.channel)
    usrp.set_tx_gain(args.tx_gain, args.channel)

    with HP437B() as meter, open(output, "w") as csv, \
            b210.ToneTransmitter(usrp, args.channel, args.amplitude, args.tx_rate) as transmitter:
        meter.log_units()
        meter.reference(False)
        for line in (
            f"B210 {serial}, {stamp:%Y-%m-%d %H:%M:%S}",
            f"setup: {args.setup}",
            f"sensor: {os.path.basename(args.sensor)}, meter: {meter.identity()}",
            sweep.tx_description(args),
        ):
            csv.write(f"# {line}\n")
        csv.write("freq_hz,power_dbm,spread_db,cal_factor_pct,temp_c,underflows\n")
        print(f"B210 {serial} -> {output}")

        for hz in plan:
            usrp.set_tx_freq(b210.tune_request(hz, args.lo_offset), args.channel)
            b210.wait_lo_locked(usrp.get_tx_sensor, args.channel)
            time.sleep(args.settle)
            cal_factor = table.cal_factor(hz)
            meter.set_cal_factor(cal_factor)
            power, spread, underflows = read_power(meter, transmitter, args.readings, args.max_spread,
                                                   args.max_power)
            temp = b210.temperature(usrp)
            csv.write(f"{hz:.0f},{power:.3f},{spread:.3f},{cal_factor:.2f},{temp:.1f},{underflows}\n")
            csv.flush()
            flag = "" if spread <= args.max_spread and not underflows else "  <- check"
            print(f"{hz / 1e6:8.1f} MHz  {power:8.3f} dBm  spread {spread:.3f}  CF {cal_factor:.2f} %  "
                  f"{temp:.1f} C{flag}")


if __name__ == "__main__":
    main()
