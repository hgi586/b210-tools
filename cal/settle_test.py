#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tone level versus time right after a retune, to see whether the level
jumps between sweeps come from synthesizer settling or from discrete states.

Each trial tunes away (--away MHz below the target), waits, then starts a
continuous RX record, tunes to the target and keeps recording. The tone
level is computed per block (Hann-weighted demodulation at the tone) and
saved, with the retune and lock instants on the same device clock.

Modes: both = TX and RX retune (like measure_rx.py), rx = only the RX LO
moves (TX stays on the target), tx = only the TX LO moves.
After lock it waits --settle s and re-sets the RX gain, as measure_rx.py
does, so the level the sweep reads is at about lock + settle + gain-settle.
"""
import argparse
import datetime
import os
import threading
import time

import numpy as np

import b210

HERE = os.path.dirname(os.path.abspath(__file__))


class Recorder:
    """Continuous sc16 RX record into a preallocated buffer, in a thread."""

    def __init__(self, usrp, channel, rate, antenna, seconds):
        usrp.set_rx_rate(rate, channel)
        usrp.set_rx_antenna(antenna, channel)
        usrp.set_rx_agc(False, channel)
        args = b210.uhd.usrp.StreamArgs("sc16", "sc16")
        args.channels = [channel]
        self.streamer = usrp.get_rx_stream(args)
        self.rate = usrp.get_rx_rate(channel)
        self.total = int(seconds * self.rate)
        self.buffer = np.zeros((1, 2 * self.total), dtype=np.int16)
        self.chunk = 200_000

    def start(self):
        self.received = 0
        self.errors = []
        self.start_time = None
        self.done = threading.Event()
        command = b210.uhd.types.StreamCMD(b210.uhd.types.StreamMode.num_done)
        command.num_samps = self.total
        command.stream_now = True
        self.streamer.issue_stream_cmd(command)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        metadata = b210.uhd.types.RXMetadata()
        view = self.buffer.reshape(-1)
        while self.received < self.total:
            end = min(self.received + self.chunk, self.total)
            target = view[2 * self.received:2 * end].reshape(1, -1)
            count = self.streamer.recv(target, metadata, 1.0)
            if metadata.error_code != b210.uhd.types.RXMetadataErrorCode.none:
                self.errors.append(str(metadata.error_code))
                if metadata.error_code == b210.uhd.types.RXMetadataErrorCode.timeout:
                    break
            if count and self.start_time is None:
                self.start_time = metadata.time_spec.get_real_secs()
            self.received += count
        self.done.set()

    def wait(self):
        self.thread.join()

    def samples(self, first=0, last=None):
        """Samples first..last as complex64, converted on demand to keep memory low."""
        last = self.received if last is None else min(last, self.received)
        data = self.buffer.reshape(-1)[2 * first:2 * last].astype(np.float32) / 32768.0
        return (data[0::2] + 1j * data[1::2]).astype(np.complex64)


def tone_frequency(recorder, rate, nominal):
    """Baseband tone frequency from the last 2^18 samples (parabolic peak)."""
    n = 1 << 18
    tail = recorder.samples(recorder.received - n) * np.hanning(n)
    spectrum = np.abs(np.fft.fft(tail))
    center = int(round(nominal / rate * n))
    near = center + np.arange(-50, 51)
    k = int(near[np.argmax(spectrum[near % n])])
    a, b, c = np.log(spectrum[(k - 1) % n]), np.log(spectrum[k % n]), np.log(spectrum[(k + 1) % n])
    delta = 0.5 * (a - c) / (a - 2 * b + c)
    return (k + delta) * rate / n


def block_levels(recorder, rate, frequency, block):
    """Tone power per block in dBFS (complex full scale 1.0 = 0 dBFS)."""
    blocks = recorder.received // block
    window = np.hanning(block).astype(np.float32)
    weight = np.sum(window)
    levels = np.empty(blocks, dtype=np.float32)
    step = 256
    n = np.arange(block)
    for first in range(0, blocks, step):
        last = min(first + step, blocks)
        start = first * block
        segment = recorder.samples(start, last * block).reshape(last - first, block)
        phase = np.exp(-2j * np.pi * frequency / rate * (start + np.arange((last - first) * block)))
        demod = (segment * phase.reshape(last - first, block)) @ window
        levels[first:last] = 20 * np.log10(np.abs(demod) / weight + 1e-12)
    return levels


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--freq", type=float, nargs="+", required=True, help="target tone frequencies, MHz")
    parser.add_argument("--modes", nargs="+", default=["both"], choices=["both", "rx", "tx"])
    parser.add_argument("--trials", type=int, default=20)
    parser.add_argument("--away", type=float, default=100, help="tune this far below first, MHz")
    parser.add_argument("--away-wait", type=float, default=0.3, help="time spent away, s")
    parser.add_argument("--pre", type=float, default=0.1, help="record before the retune, s")
    parser.add_argument("--seconds", type=float, default=1.6, help="record length, s")
    parser.add_argument("--block", type=float, default=100e-6, help="level block length, s")
    parser.add_argument("--tx-gain", type=float, default=54)
    parser.add_argument("--amplitude", type=float, default=0.5)
    parser.add_argument("--tx-rate", type=float, default=3.84e6)
    parser.add_argument("--lo-offset", type=float, default=1e6)
    parser.add_argument("--channel", type=int, default=1, help="TX channel (1 = B)")
    parser.add_argument("--rx-channel", type=int, default=0)
    parser.add_argument("--antenna", default="RX2")
    parser.add_argument("--rx-rate", type=float, default=61.44e6)
    parser.add_argument("--rx-offset", type=float, default=1e6)
    parser.add_argument("--rx-gain", type=float, default=20)
    parser.add_argument("--settle", type=float, default=0.05, help="wait after lock before re-setting the gain, s")
    parser.add_argument("--no-regain", action="store_true", help="do not re-set the RX gain after the retune")
    parser.add_argument("--no-iq-tracking", action="store_true",
                        help="turn off AD9361 RX IQ tracking (UHD then runs a one-shot quadrature cal)")
    parser.add_argument("--no-dc-tracking", action="store_true", help="turn off AD9361 RX BB DC tracking")
    parser.add_argument("--setup", required=True)
    parser.add_argument("--output")
    args = parser.parse_args()

    # A retune holds the Python lock for 30-60 ms, so the receive ring must
    # cover that: 8192 frames is about 270 ms at 61.44 MS/s.
    usrp = b210.open_b210(61.44e6, num_recv_frames=8192)
    stamp = datetime.datetime.now()
    output = args.output or os.path.join(HERE, "data", f"settle-{stamp:%Y%m%d-%H%M%S}.npz")
    usrp.set_tx_antenna("TX/RX", args.channel)
    usrp.set_tx_gain(args.tx_gain, args.channel)
    usrp.set_rx_gain(args.rx_gain, args.rx_channel)
    if args.no_iq_tracking:
        usrp.set_rx_iq_balance(False, args.rx_channel)
    if args.no_dc_tracking:
        usrp.set_rx_dc_offset(False, args.rx_channel)
    recorder = Recorder(usrp, args.rx_channel, args.rx_rate, args.antenna, args.seconds)
    rate = recorder.rate
    block = int(round(args.block * rate))

    def tune_tx(mhz):
        usrp.set_tx_freq(b210.tune_request(mhz * 1e6, args.lo_offset), args.channel)

    def tune_rx(mhz):
        usrp.set_rx_freq(b210.lo_tune_request(mhz * 1e6 - args.rx_offset), args.rx_channel)

    def wait_locked():
        b210.wait_lo_locked(usrp.get_tx_sensor, args.channel)
        b210.wait_lo_locked(usrp.get_rx_sensor, args.rx_channel)

    results = {"levels": [], "t0": [], "tune": [], "lock": [], "regain": [], "freq": [], "mode": [],
               "trial": [], "errors": [], "temp": [], "tone_hz": []}
    with b210.ToneTransmitter(usrp, args.channel, args.amplitude, args.tx_rate) as transmitter:
        for mode in args.modes:
            for mhz in args.freq:
                for trial in range(args.trials):
                    away = mhz - args.away
                    if mode in ("both", "tx"):
                        tune_tx(away)
                    else:
                        tune_tx(mhz)
                    if mode in ("both", "rx"):
                        tune_rx(away)
                    else:
                        tune_rx(mhz)
                    wait_locked()
                    time.sleep(args.away_wait)
                    underflows = transmitter.underflows
                    recorder.start()
                    while recorder.start_time is None and not recorder.done.is_set():
                        time.sleep(0.001)
                    time.sleep(args.pre)
                    t_tune = usrp.get_time_now().get_real_secs()
                    if mode in ("both", "tx"):
                        tune_tx(mhz)
                    if mode in ("both", "rx"):
                        tune_rx(mhz)
                    wait_locked()
                    t_lock = usrp.get_time_now().get_real_secs()
                    t_regain = float("nan")
                    if not args.no_regain:
                        time.sleep(args.settle)
                        t_regain = usrp.get_time_now().get_real_secs()
                        usrp.set_rx_gain(args.rx_gain, args.rx_channel)
                    recorder.wait()
                    errors = list(recorder.errors)
                    if transmitter.underflows != underflows:
                        errors.append("tx underflow")
                    tone = tone_frequency(recorder, rate, args.rx_offset)
                    levels = block_levels(recorder, rate, tone, block)
                    t0 = recorder.start_time
                    results["levels"].append(levels)
                    results["t0"].append(t0 - t_tune)
                    results["tune"].append(0.0)
                    results["lock"].append(t_lock - t_tune)
                    results["regain"].append(t_regain - t_tune)
                    results["freq"].append(mhz)
                    results["mode"].append(mode)
                    results["trial"].append(trial)
                    results["errors"].append(";".join(errors))
                    results["temp"].append(b210.temperature(usrp))
                    results["tone_hz"].append(tone)
                    times = t0 - t_tune + (np.arange(len(levels)) + 0.5) * block / rate
                    late = levels[(times > 0.35) & (times < 0.40)]
                    end = levels[times > times[-1] - 0.1]
                    print(f"{mode:4s} {mhz:6.0f} MHz trial {trial:2d}: lock {1e3 * (t_lock - t_tune):6.1f} ms, "
                          f"level at 0.35-0.40 s {np.median(late):7.2f}, last 0.1 s {np.median(end):7.2f} dBFS"
                          f"{'  ' + ';'.join(errors) if errors else ''}", flush=True)

    # Records cut by a stream error are shorter: pad them with NaN.
    length = max(len(level) for level in results["levels"])
    padded = np.full((len(results["levels"]), length), np.nan, dtype=np.float32)
    for row, level in zip(padded, results["levels"]):
        row[:len(level)] = level
    np.savez_compressed(
        output, levels=padded,
        t0=np.array(results["t0"]), lock=np.array(results["lock"]), regain=np.array(results["regain"]),
        freq=np.array(results["freq"]), mode=np.array(results["mode"]), trial=np.array(results["trial"]),
        errors=np.array(results["errors"]), temp=np.array(results["temp"]), tone_hz=np.array(results["tone_hz"]),
        block_s=block / rate, setup=args.setup, args=str(vars(args)))
    print("saved", output)


if __name__ == "__main__":
    main()
