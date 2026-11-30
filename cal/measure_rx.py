#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure the level the B210 receiver reports for its own transmitted tone,
against frequency and RX gain.

The TX side runs exactly as in measure_source.py (same arguments), so the
tone power at the end of the chain is the one the meter measured there.
- Leakage test: chain end on the power sensor (or a 50 ohm load) and a 50
  ohm load on the RX port. With --meter, the source power is read at each
  frequency at the same time.
- Calibration run: chain end on the RX port.
Each row gives the tone level in dBFS (complex full scale = 0 dBFS); rows
with a low SNR or a sample near full scale are kept and flagged.
"""
import argparse
import datetime
import os
import time

import numpy as np

import b210
import sweep
from hp437b import HP437B
from measure_source import add_limit_arg, read_power
from sensor import CalFactorTable

HERE = os.path.dirname(os.path.abspath(__file__))


def gain_list(text):
    first, last, step = (float(value) for value in text.split(":"))
    return list(np.arange(first, last + step / 2, step))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sweep.add_frequency_args(parser)
    sweep.add_tx_args(parser)
    parser.add_argument("--rx-rate", type=float, default=61.44e6, help="RX sample rate, S/s")
    parser.add_argument("--rx-offset", type=float, default=1e6, help="tone position above the RX LO, Hz")
    parser.add_argument("--antenna", default="RX2", help="UHD RX port (RX2 of channel A is RX1 on the clone)")
    parser.add_argument("--rx-channel", type=int, default=0,
                        help="RX channel; --channel is the TX one (0 = A, 1 = B)")
    parser.add_argument("--gains", type=gain_list, default=gain_list("0:76:1"), help="first:last:step, dB")
    parser.add_argument("--samples", type=int, default=65536, help="FFT length")
    parser.add_argument("--discard", type=int, default=16384, help="samples dropped at burst start")
    parser.add_argument("--settle", type=float, default=0.05, help="wait after tuning, s")
    parser.add_argument("--gain-settle", type=float, default=0.15,
                        help="wait after each RX gain change, s (the level drifts ~0.2 dB for ~100 ms)")
    parser.add_argument("--no-iq-tracking", action="store_true",
                        help="turn off AD9361 RX IQ tracking (UHD runs a one-shot quadrature cal per retune); "
                             "with a CW tone the tracking loop moves the level by up to 0.9 dB")
    parser.add_argument("--meter", action="store_true", help="also read the source power on the sensor")
    parser.add_argument("--sensor", default=os.path.join(HERE, "sensors", "8481D.csv"))
    parser.add_argument("--readings", type=int, default=3, help="meter readings averaged per frequency")
    parser.add_argument("--max-spread", type=float, default=0.03, help="re-read above this spread, dB")
    add_limit_arg(parser)
    parser.add_argument("--setup", required=True, help="what the TX chain and the RX port are connected to")
    parser.add_argument("--output", help="CSV file (default: data/rx-<serial>-<time>.csv)")
    args = parser.parse_args()

    plan = sweep.frequencies(args)
    table = CalFactorTable(args.sensor) if args.meter else None
    if table:
        for hz in plan:
            table.cal_factor(hz)

    usrp = b210.open_b210(args.mcr)
    serial = b210.serial(usrp)
    stamp = datetime.datetime.now()
    output = args.output or os.path.join(HERE, "data", f"rx-{serial}-{stamp:%Y%m%d-%H%M%S}.csv")
    os.makedirs(os.path.dirname(output), exist_ok=True)

    usrp.set_tx_antenna("TX/RX", args.channel)
    usrp.set_tx_gain(args.tx_gain, args.channel)
    receiver = b210.BurstReceiver(usrp, args.rx_channel, args.rx_rate, args.antenna, args.samples, args.discard)
    if args.no_iq_tracking:
        usrp.set_rx_iq_balance(False, args.rx_channel)
    rx_rate = usrp.get_rx_rate(args.rx_channel)
    meter = HP437B() if args.meter else None

    try:
        with open(output, "w") as csv, \
                b210.ToneTransmitter(usrp, args.channel, args.amplitude, args.tx_rate) as transmitter:
            for line in (
                f"B210 {serial}, {stamp:%Y-%m-%d %H:%M:%S}",
                f"setup: {args.setup}",
                sweep.tx_description(args),
                f"rx channel {args.rx_channel}, antenna {args.antenna}, rx rate {rx_rate:g} S/s, "
                f"mcr {usrp.get_master_clock_rate():g} Hz, "
                f"tone {args.rx_offset:g} Hz above the RX LO, {args.samples} samples, Blackman-Harris, "
                f"RX IQ tracking {'off' if args.no_iq_tracking else 'on'}",
                f"meter: {meter.identity()}, sensor {os.path.basename(args.sensor)}" if meter else "meter: none",
            ):
                csv.write(f"# {line}\n")
            csv.write("freq_hz,rx_gain,tone_dbfs,snr_db,peak,source_dbm,temp_c,flag\n")
            print(f"B210 {serial} -> {output}")
            if meter:
                meter.log_units()
                meter.reference(False)

            for hz in plan:
                usrp.set_tx_freq(b210.tune_request(hz, args.lo_offset), args.channel)
                usrp.set_rx_freq(b210.lo_tune_request(hz - args.rx_offset), args.rx_channel)
                b210.wait_lo_locked(usrp.get_tx_sensor, args.channel)
                b210.wait_lo_locked(usrp.get_rx_sensor, args.rx_channel)
                time.sleep(args.settle)
                source = ""
                if meter:
                    meter.set_cal_factor(table.cal_factor(hz))
                    power, _, _ = read_power(meter, transmitter, args.readings, args.max_spread,
                                             args.max_power)
                    source = f"{power:.3f}"
                temp = b210.temperature(usrp)
                levels = []
                for gain in args.gains:
                    usrp.set_rx_gain(gain, args.rx_channel)
                    time.sleep(args.gain_settle)
                    level, snr, peak, flag = measure(receiver, transmitter, rx_rate, args.rx_offset)
                    levels.append((gain, level, snr, flag))
                    csv.write(f"{hz:.0f},{gain:g},{level:.3f},{snr:.1f},{peak:.4f},{source},{temp:.1f},{flag}\n")
                csv.flush()
                print(summary(hz, source, temp, levels))
    finally:
        if meter:
            meter.close()


def measure(receiver, transmitter, rate, offset):
    """Tone level for the current gain, retried if the TX underflowed meanwhile."""
    for _ in range(3):
        underflows = transmitter.underflows
        samples = receiver.capture()
        if samples is None:
            return float("nan"), float("nan"), float("nan"), "overflow"
        if transmitter.underflows == underflows:
            break
    level, snr = b210.tone_level(samples, rate, offset)
    peak = float(max(np.max(np.abs(samples.real)), np.max(np.abs(samples.imag))))
    flag = ""
    if peak > 0.98:
        flag = "clip"
    elif transmitter.underflows != underflows:
        flag = "underflow"
    elif snr < 30:
        flag = "low_snr"
    return level, snr, peak, flag


def summary(hz, source, temp, levels):
    good = [(gain, level) for gain, level, _, flag in levels if not flag]
    text = f"{hz / 1e6:8.1f} MHz"
    if source:
        text += f"  source {float(source):8.3f} dBm"
    if good:
        text += (f"  gains {good[0][0]:g}-{good[-1][0]:g} usable"
                 f"  ({good[0][1]:.1f} to {good[-1][1]:.1f} dBFS)")
    else:
        text += "  no usable gain"
    return text + f"  {temp:.1f} C"


if __name__ == "__main__":
    main()
