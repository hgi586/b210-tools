# SPDX-License-Identifier: GPL-3.0-or-later
"""B210 access for calibration, with the same FPGA image CyberEther loads."""
import os
import threading
import time

import numpy as np

# A B210 clone with a Kintex-7 FPGA needs its own image. Put it in ~/uhd_images
# (or point B210_FPGA at it); a genuine B210 uses UHD's default image.
IMAGES_DIR = os.path.expanduser("~/uhd_images")
FPGA = os.environ.get("B210_FPGA", os.path.join(IMAGES_DIR, "usrp_b210_fpga_github.bin"))
MAX_RF_HZ = 6e9

# UHD reads this when it loads the firmware and FPGA, so set it before import.
if os.path.isdir(IMAGES_DIR):
    os.environ.setdefault("UHD_IMAGES_DIR", IMAGES_DIR)
import uhd  # noqa: E402


def open_b210(master_clock_rate=None, num_recv_frames=1024):
    args = f"type=b200,num_recv_frames={num_recv_frames}"
    if os.path.exists(FPGA):
        args += f",fpga={FPGA}"
    if master_clock_rate:
        args += f",master_clock_rate={master_clock_rate:.0f}"
    return uhd.usrp.MultiUSRP(args)


def serial(usrp):
    return usrp.get_usrp_tx_info(0)["mboard_serial"]


def temperature(usrp):
    return usrp.get_rx_sensor("temp", 0).to_real()


def tune_request(hz, lo_offset):
    """Put the LO lo_offset away from hz, and the DSP shifts the tone back to hz.

    The offset keeps the LO leakage away from the tone; it flips below the
    tone at the top of the RF range.
    """
    if hz + lo_offset > MAX_RF_HZ:
        lo_offset = -lo_offset
    return uhd.types.TuneRequest(hz, lo_offset)


def lo_tune_request(hz):
    """Tune the LO itself, with no DSP shift, as CyberEther does on receive."""
    return uhd.types.TuneRequest(hz, 0.0)


def wait_lo_locked(get_sensor, channel, timeout=1.0):
    deadline = time.monotonic() + timeout
    while not get_sensor("lo_locked", channel).to_bool():
        if time.monotonic() > deadline:
            raise RuntimeError("LO did not lock")
        time.sleep(0.01)


class ToneTransmitter:
    """Transmit a constant baseband sample, which the DUC turns into a tone
    at the tuned frequency, until stopped. Counts underflows, since one
    during a power reading would lower it."""

    def __init__(self, usrp, channel, amplitude, rate):
        usrp.set_tx_rate(rate, channel)
        args = uhd.usrp.StreamArgs("fc32", "sc16")
        args.channels = [channel]
        self.streamer = usrp.get_tx_stream(args)
        self.buffer = np.full((1, int(rate / 100)), amplitude, dtype=np.complex64)
        self.underflows = 0
        self.running = False

    def __enter__(self):
        self.running = True
        self.sender = threading.Thread(target=self._send, daemon=True)
        self.monitor = threading.Thread(target=self._monitor, daemon=True)
        self.sender.start()
        self.monitor.start()
        return self

    def __exit__(self, *_):
        self.running = False
        self.sender.join()
        self.monitor.join()

    def _send(self):
        metadata = uhd.types.TXMetadata()
        metadata.start_of_burst = True
        while self.running:
            self.streamer.send(self.buffer, metadata)
            metadata.start_of_burst = False
        metadata.end_of_burst = True
        self.streamer.send(np.zeros((1, 0), dtype=np.complex64), metadata)

    def _monitor(self):
        metadata = uhd.types.TXAsyncMetadata()
        events = (uhd.types.TXMetadataEventCode.underflow, uhd.types.TXMetadataEventCode.underflow_in_packet)
        while self.running:
            if self.streamer.recv_async_msg(metadata, 0.1) and metadata.event_code in events:
                self.underflows += 1


class BurstReceiver:
    """Capture short bursts of samples with a fixed gain (AGC off)."""

    def __init__(self, usrp, channel, rate, antenna, samples, discard):
        usrp.set_rx_rate(rate, channel)
        usrp.set_rx_antenna(antenna, channel)
        usrp.set_rx_agc(False, channel)
        args = uhd.usrp.StreamArgs("fc32", "sc16")
        args.channels = [channel]
        self.streamer = usrp.get_rx_stream(args)
        self.discard = discard
        self.buffer = np.zeros((1, discard + samples), dtype=np.complex64)

    def capture(self, attempts=5):
        """The last `samples` samples of a burst, or None if every burst overflowed."""
        for _ in range(attempts):
            command = uhd.types.StreamCMD(uhd.types.StreamMode.num_done)
            command.num_samps = self.buffer.shape[1]
            command.stream_now = True
            self.streamer.issue_stream_cmd(command)
            metadata = uhd.types.RXMetadata()
            received = 0
            while received < self.buffer.shape[1]:
                count = self.streamer.recv(self.buffer[:, received:], metadata, 1.0)
                if metadata.error_code != uhd.types.RXMetadataErrorCode.none:
                    break
                received += count
            if received == self.buffer.shape[1]:
                return self.buffer[0, self.discard:].copy()
            self._drain()
        return None

    def _drain(self):
        metadata = uhd.types.RXMetadata()
        scratch = np.zeros((1, 4096), dtype=np.complex64)
        while self.streamer.recv(scratch, metadata, 0.05):
            pass


def blackman_harris(n):
    k = np.arange(n) * 2 * np.pi / n
    return 0.35875 - 0.48829 * np.cos(k) + 0.14128 * np.cos(2 * k) - 0.01168 * np.cos(3 * k)


def tone_level(samples, rate, frequency, lobe=6, search=20):
    """Power of the tone near `frequency` (baseband Hz), in dBFS (complex
    full scale 1.0 = 0 dBFS), and its SNR in the bins it occupies.

    Sums the window main lobe, which keeps the result exact whatever the
    tone's position between bins, and removes the noise the lobe holds.
    """
    n = len(samples)
    window = blackman_harris(n)
    power = np.abs(np.fft.fft(samples * window)) ** 2 / (n * np.sum(window ** 2))
    center = int(round(frequency / rate * n))
    near = (center + np.arange(-search, search + 1)) % n
    peak = int(near[np.argmax(power[near])])
    bins = (peak + np.arange(-lobe, lobe + 1)) % n
    around = (peak + np.concatenate([np.arange(-400, -40), np.arange(41, 401)])) % n
    noise = np.median(power[around]) / np.log(2) * len(bins)  # median of exponential -> mean
    signal = np.sum(power[bins]) - noise
    if signal <= 0:
        return float("-inf"), float("-inf")
    return 10 * np.log10(signal), 10 * np.log10(signal / noise)
