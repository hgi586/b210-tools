# SPDX-License-Identifier: GPL-3.0-or-later
"""Power sensor cal factor tables (CSV: mhz, cf_pct, rho, note)."""
import csv

import numpy as np


class CalFactorTable:
    def __init__(self, path):
        with open(path) as file:
            rows = [row for row in csv.DictReader(line for line in file if not line.startswith("#"))]
        self.path = path
        self.mhz = np.array([float(row["mhz"]) for row in rows])
        self.cf_pct = np.array([float(row["cf_pct"]) for row in rows])
        self.rho = np.array([float(row["rho"]) for row in rows])

    def cal_factor(self, hz):
        """Cal factor in %, interpolated linearly in frequency."""
        mhz = hz / 1e6
        if not self.mhz[0] <= mhz <= self.mhz[-1]:
            raise ValueError(f"{mhz} MHz is outside the {self.path} table")
        return float(np.interp(mhz, self.mhz, self.cf_pct))

    def reflection(self, hz):
        return float(np.interp(hz / 1e6, self.mhz, self.rho))
