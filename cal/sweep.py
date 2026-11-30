# SPDX-License-Identifier: GPL-3.0-or-later
"""Frequency plan and B210 settings shared by the measurement scripts.

The source and receiver sweeps must run with the same TX settings: the
receiver calibration relies on the source power the meter measured.
"""
import math


def add_frequency_args(parser):
    parser.add_argument("--start", type=float, default=70, help="first frequency, MHz")
    parser.add_argument("--stop", type=float, default=6000, help="last frequency, MHz")
    parser.add_argument("--step", type=float, default=50, help="frequency step, MHz")
    parser.add_argument("--freq", type=float, nargs="+", help="measure only these frequencies, MHz")


def add_tx_args(parser):
    parser.add_argument("--tx-gain", type=float, required=True, help="B210 TX gain, dB")
    parser.add_argument("--amplitude", type=float, default=0.5, help="baseband amplitude, full scale = 1")
    parser.add_argument("--mcr", type=float, default=61.44e6, help="master clock rate, Hz (CyberEther's)")
    parser.add_argument("--tx-rate", type=float, default=3.84e6, help="TX sample rate, S/s")
    parser.add_argument("--lo-offset", type=float, default=1e6, help="TX LO offset from the tone, Hz")
    parser.add_argument("--channel", type=int, default=0)


def tx_description(args):
    return (f"tx gain {args.tx_gain} dB, amplitude {args.amplitude}, mcr {args.mcr:g} Hz, "
            f"tx rate {args.tx_rate:g} S/s, LO offset {args.lo_offset:g} Hz, channel {args.channel}")


def frequencies(args):
    """The start, then the multiples of the step up to the stop, in Hz."""
    if args.freq:
        return [f * 1e6 for f in args.freq]
    mhz = [args.start]
    k = math.floor(args.start / args.step) + 1
    while k * args.step < args.stop:
        mhz.append(k * args.step)
        k += 1
    mhz.append(args.stop)
    return [f * 1e6 for f in mhz]
