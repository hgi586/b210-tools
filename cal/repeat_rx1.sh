#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Quick RX1 connection repeatability point: tone from TX channel (default 0 = A) into RX1, gain 20, 3-6 GHz.
# Usage: ./repeat_rx1.sh N [tx_channel]   (writes data/rep-rx1-N.csv), then: python3 compare_repeats.py data/rep-rx1-*.csv
cd "$(dirname "$0")"
python3 measure_rx.py --tx-gain 54 --channel "${2:-0}" --rx-channel 0 --start 3000 --stop 6000 --step 100 \
    --gains 20:20:1 --gain-settle 0.3 --setup "RX1 repeatability, connection $1" \
    --output "data/rep-rx1-$1.csv" > "data/rep-rx1-$1.log" 2>&1
