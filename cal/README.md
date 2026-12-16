# cal: B210 receiver calibration in dBm

These scripts measure, for one RX port, the input power that reads 0 dBFS at each frequency and RX gain. With that table, a spectrum analyzer can show dBm at the connector instead of dBFS. The reference is an HP 437B power meter; the B210's own transmitter is the source, so no signal generator is needed.

## Method: substitution

```
B210 TX/RX (channel B) -> 10 dB SMA pad -> cable -> cable end
   step 1: cable end -> SMA-N -> 8481D sensor -> HP 437B   (source power, dBm)
           RX1 terminated with 50 ohm                      (leak only, dBFS)
   step 2: cable end -> RX1                                (tone, dBFS)
   scale = source dBm - tone dBFS, per frequency and gain
```

- The pad stays bolted to the TX port as part of the source, so the source is well matched; the 8481D is well matched too (reflection coefficient 0.017 to 0.046 below 6 GHz).
- The tone also leaks from TX to RX inside the board. It is coherent with the signal, so it cannot be subtracted from a power reading; step 1 measures it with RX1 terminated, and `analyze_rx.py` turns it into a bound on the error at each frequency. The leak only exists on this bench: in use, the TX is off.
- Use the TX channel on the other side of the board from the RX port: on the clone, TX on channel B leaks 7 to 29 dB less into RX1 above 4 GHz than TX on channel A.

## Procedure

All commands run from this folder. The 437B is on `/dev/usbtmc0` (kernel `usbtmc` driver, no VISA).

1. **Zero and calibrate the meter**, sensor on POWER REF through the 11708A, meter warmed up: `python3 zero_cal.py 100.0` (the sensor's reference cal factor). It should read -30.000 dBm.
2. **Check that the RX connection repeats.** Cable end on RX1, tightened with a 0.57 N·m torque wrench while holding the panel connector. Several sweeps without touching (`./repeat_rx1.sh 0a 1`, `0b`, ...), then reconnect a few times and sweep again; compare with `python3 compare_conn.py --base data/rep-rx1-0?.csv --conn data/rep-rx1-1?.csv`. `wiggle.py` shows the level live while the cable is moved.
3. **Source and leak**, cable end on the sensor, RX1 terminated:
   `python3 measure_rx.py --tx-gain 54 --channel 1 --rx-channel 0 --meter --no-iq-tracking --stop 5950 --setup "..." --output data/leak.csv`
4. **Signal**, cable end on RX1, same settings without `--meter`:
   `python3 measure_rx.py --tx-gain 54 --channel 1 --rx-channel 0 --no-iq-tracking --stop 5950 --setup "..." --output data/signal.csv`
5. **Scale**: `python3 analyze_rx.py data/leak.csv data/signal.csv --csv data/scale.csv --png data/scale.png`
6. **Verify** after reconnecting the cable: a signal run at a few gains (`--gains 0:40:10`), then `python3 verify_scale.py data/scale.csv data/verif.csv`.
7. **Export for CyberEther**: `python3 to_cyberether_csv.py data/scale.csv data/calibration-<serial>.csv` writes the file proposed in [luigifcruz/CyberEther#515](https://github.com/luigifcruz/CyberEther/issues/515): one row per gain, one column per frequency in MHz, a `level_dbm` row with the source level, and the dBFS readings in the cells. It is the same layout as a file filled by hand from a signal generator and a marker. `--gains 20 40` keeps only some gains.

A full sweep (119 frequencies × 77 gains) takes about 15 minutes. `measure_rx.py` stops the tone if the sensor reads above -20 dBm (`--max-power`), the top of the 8481D's square-law range.

## Pitfalls found on the way

- **The AD9361 RX IQ tracking moves a CW tone.** After a retune, the level either sits in one of two states 0.6 dB apart for 0.1 to 1.3 s, or follows a 0.5 to 0.9 dB sawtooth that never settles (4000 MHz on the clone). It is not synthesizer settling: retuning only the TX or only the RX does the same, and with the tracking off the level is flat within 0.02 dB from the end of the retune. `settle_test.py` and `analyze_settle.py` show it (`data/settle-*.png`). Always measure with `--no-iq-tracking`, and apply the table with the tracking off too: even when settled, the tracking shifts the level by up to 0.45 dB.
- **With the tracking off, UHD cannot tune the RX LO to 6 GHz**: its one-shot quadrature calibration places the TX LO above the RX LO, and above 6 GHz the VCO fails. The table stops at 5950 MHz.
- **The SMA connection.** Reconnected by hand, the clone's RX1 moved the level by up to 3.5 dB above 4 GHz, and handling the cable by up to 4 dB. With an instrument-grade cable and the torque wrench, three reconnections agreed within 0.32 dB.
- **RX gain steps are not nominal**: gain 0 to 10 gives only 6 to 8 dB depending on frequency, so the table must cover every gain, not one offset per frequency. The scale also drops 6.5 dB between 4000 and 4050 MHz.
- After an RX gain change the level settles in about 100 ms; `measure_rx.py` waits `--gain-settle` (0.15 s).

## Result on the clone (RX1, 2026-11-30)

`data/rx-scaleB-c4-g54.csv` and `.png`, from `data/leakB-c4-g54.csv` and `data/signalB-c4-g54.csv`: 70 to 5950 MHz, gains 0 to 76, IQ tracking off.

| | |
|---|---|
| 0 dBFS at gain 0 | about +6 dBm below 1 GHz to +19 dBm near 3.9 GHz |
| 0 dBFS at gain 30 | -22 to -7 dBm |
| Leak | worst -33.1 dB below the signal (5650 MHz): at most 0.19 dB of error; median -52 dB |
| Reproducibility | after a fresh reconnection, the table predicted the meter within ±0.1 dB at all 552 points checked (gains 0 to 40, `data/verifB-c4-g54.csv`) |
| Not included | mismatch between RX1 and the source: with a source reflection coefficient of about 0.1 behind the pad, an RX1 return loss of 10 dB would add up to ±0.27 dB |

## Files

| Script | What it does |
|---|---|
| `hp437b.py`, `zero_cal.py`, `sensor.py`, `sensors/8481D.csv` | 437B driver over USBTMC, zero and calibration, sensor cal factors (above 11 GHz not confirmed, unused here) |
| `b210.py`, `sweep.py` | B210 access, tone transmitter, burst receiver, tone level; frequency plan |
| `measure_rx.py` | leak and signal runs (optionally with the meter) |
| `analyze_rx.py`, `verify_scale.py` | scale and leak bound; check against a new run |
| `to_cyberether_csv.py` | export the scale as a calibration CSV (`data/calibration-31B92DD.csv` for the clone) |
| `repeat_rx1.sh`, `compare_conn.py`, `compare_repeats.py`, `wiggle.py` | connection repeatability |
| `settle_test.py`, `analyze_settle.py` | tone level versus time after a retune |
| `measure_source.py`, `compare_pad.py`, `compare_leak.py`, `compare_scale.py`, `plot_leak.py` | earlier source, pad and leak studies |

The B210 clone needs its own FPGA image: put it in `~/uhd_images` or set `B210_FPGA`; a genuine B210 uses UHD's default image.
