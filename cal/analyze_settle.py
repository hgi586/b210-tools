#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Summarize and plot settle_test.py results: level versus time after the
retune, per frequency, with the level the sweep would read (0.35-0.40 s)
and the final level (last 0.2 s) of every trial."""
import argparse

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

WINDOWS = {
    "after lock, before gain write": (0.040, 0.075),
    "sweep reading (0.35-0.40 s)": (0.35, 0.40),
    "final (last 0.2 s)": None,
}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("npz", nargs="+")
    parser.add_argument("--png")
    args = parser.parse_args()

    runs = [np.load(path) for path in args.npz]
    groups = {}
    for run in runs:
        block = float(run["block_s"])
        for i in range(len(run["freq"])):
            key = (str(run["mode"][i]), float(run["freq"][i]))
            levels = run["levels"][i]
            levels = levels[np.isfinite(levels)]
            times = run["t0"][i] + (np.arange(len(levels)) + 0.5) * block
            groups.setdefault(key, []).append((times, levels, float(run["lock"][i]),
                                               float(run["regain"][i]), str(run["errors"][i])))

    for (mode, mhz), trials in sorted(groups.items()):
        print(f"\n{mode} {mhz:.0f} MHz, {len(trials)} trials")
        table = {name: [] for name in WINDOWS}
        for times, levels, lock, regain, errors in trials:
            for name, window in WINDOWS.items():
                if window is None:
                    mask = times > times[-1] - 0.2
                else:
                    mask = (times > window[0]) & (times < window[1])
                table[name].append(np.median(levels[mask]))
        for name, values in table.items():
            values = np.array(values)
            print(f"  {name:32s} median {np.median(values):7.2f}  min {values.min():7.2f}  max {values.max():7.2f}"
                  f"  spread {np.ptp(values):.2f} dB")
            print("     sorted: " + " ".join(f"{v:.2f}" for v in np.sort(values)))
        # Slow drift inside the record, after the gain write settles.
        drifts = []
        for times, levels, *_ in trials:
            a = np.median(levels[(times > 0.35) & (times < 0.40)])
            b = np.median(levels[times > times[-1] - 0.2])
            drifts.append(b - a)
        print(f"  drift from 0.35-0.40 s to the end: median {np.median(drifts):+.3f}, "
              f"range {min(drifts):+.3f} to {max(drifts):+.3f} dB")
        bad = [errors for *_, errors in trials if errors]
        if bad:
            print(f"  trials with stream events: {len(bad)} ({', '.join(sorted(set(bad)))})")

    if args.png:
        keys = sorted(groups)
        fig, axes = plt.subplots(len(keys), 1, figsize=(10, 2.6 * len(keys)), sharex=True, squeeze=False)
        for axis, key in zip(axes[:, 0], keys):
            trials = groups[key]
            final = np.median([np.median(l[t > t[-1] - 0.2]) for t, l, *_ in trials])
            for times, levels, lock, regain, _ in trials:
                valid = levels > -200
                axis.plot(times[valid] * 1e3, levels[valid] - final, lw=0.7, alpha=0.5, color="#2a6fdb")
            axis.axvline(np.median([t[2] for t in trials]) * 1e3, color="#888", lw=1, ls="--")
            axis.axvline(np.median([t[3] for t in trials]) * 1e3, color="#888", lw=1, ls=":")
            axis.axvspan(350, 400, color="#f0b429", alpha=0.25, lw=0)
            axis.set_ylim(-1.5, 1.5)
            axis.set_ylabel("dB vs median final")
            axis.set_title(f"{key[0]} retune, {key[1]:.0f} MHz ({len(trials)} trials); "
                           f"dashed = lock, dotted = gain write, band = sweep reading", fontsize=9, loc="left")
            axis.grid(alpha=0.3)
        axes[-1, 0].set_xlabel("time after the retune command (ms)")
        fig.tight_layout()
        fig.savefig(args.png, dpi=110)
        print("plot", args.png)


if __name__ == "__main__":
    main()
