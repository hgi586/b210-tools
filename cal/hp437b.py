# SPDX-License-Identifier: GPL-3.0-or-later
"""HP 437B power meter over a USBTMC GPIB adapter (XyphroLabs UsbGpib).

Uses the kernel usbtmc driver directly, so it needs no VISA library. The
437B speaks HP-IB device codes; the ones used here follow the 437B command
set as implemented by pymeasure's hp437b driver.
"""
import fcntl
import os
import struct
import time

USBTMC_IOCTL_CLEAR = 0x5B02             # _IO(91, 2)
USBTMC_IOCTL_SET_TIMEOUT = 0x40045B0A  # _IOW(91, 10, __u32)
USBTMC488_IOCTL_GOTO_LOCAL = 0x5B14     # _IO(91, 20)

# Operating mode field of the status message (SM).
MODE_NORMAL = "00"
MODE_ZEROING = "06"
MODE_CALIBRATING = "08"

# The 437B returns this value when it has no valid reading.
INVALID = 9.0e40


class HP437BError(RuntimeError):
    pass


class HP437B:
    def __init__(self, path="/dev/usbtmc0", timeout=5.0):
        self.fd = os.open(path, os.O_RDWR)
        self.set_timeout(timeout)

    def close(self):
        try:
            fcntl.ioctl(self.fd, USBTMC488_IOCTL_GOTO_LOCAL)
        finally:
            os.close(self.fd)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def set_timeout(self, seconds):
        fcntl.ioctl(self.fd, USBTMC_IOCTL_SET_TIMEOUT, struct.pack("I", int(seconds * 1000)))

    def clear(self):
        """Device clear. After a read times out the adapter returns empty
        strings to every later query until it is cleared."""
        fcntl.ioctl(self.fd, USBTMC_IOCTL_CLEAR)

    def write(self, command):
        os.write(self.fd, command.encode("ascii"))

    def read(self):
        return os.read(self.fd, 256).decode("ascii").strip()

    def query(self, command):
        self.write(command)
        return self.read()

    def identity(self):
        return self.query("*IDN?")

    def status(self):
        """Status message fields, at the positions the 437B reports them."""
        message = self.query("SM")
        return {
            "measurement_error": message[0:2],
            "entry_error": message[2:4],
            "mode": message[4:6],
            "log": message[14] == "1",
            "reference_on": message[16] == "1",
            "raw": message,
        }

    def wait_normal(self, timeout):
        """Wait for a zero or calibration to finish."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                status = self.status()
            except OSError:
                # The meter may not answer while it works.
                time.sleep(1)
                continue
            if status["mode"] == MODE_NORMAL:
                if status["measurement_error"] != "00":
                    raise HP437BError(f"measurement error {status['measurement_error']}")
                return
            time.sleep(1)
        raise HP437BError(f"still busy after {timeout} s")

    def reference(self, on):
        """Turn the 1 mW, 50 MHz POWER REF output on or off."""
        self.write("OC1" if on else "OC0")

    def zero(self, timeout=60):
        """Zero the sensor. No RF may reach it, so the reference goes off."""
        self.reference(False)
        self.write("ZE")
        self.wait_normal(timeout)

    def calibrate(self, reference_cal_factor, timeout=60):
        """Calibrate against POWER REF, with the sensor's reference cal factor in %."""
        self.reference(True)
        self.write(f"CL{reference_cal_factor:.1f}PCT")
        self.wait_normal(timeout)

    def set_cal_factor(self, percent):
        self.write(f"KB{percent:.1f}PCT")

    def log_units(self):
        """Read in dBm, to 0.001 dB."""
        self.write("LG")
        self.write("RE3EN")

    def measure(self, timeout=30):
        """Trigger a settled reading (TR2) and return it."""
        self.set_timeout(timeout)
        try:
            value = float(self.query("TR2"))
        except TimeoutError:
            self.clear()
            raise
        finally:
            self.set_timeout(5)
        if value >= INVALID:
            raise HP437BError("no valid reading")
        return value
