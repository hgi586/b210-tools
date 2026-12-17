# b210-tools

Two small tools used to turn a USRP B210 (here a clone with a Kintex-7 FPGA) and a laptop into a gap-free 61.44 MHz real-time spectrum analyzer with [CyberEther](https://github.com/luigifcruz/CyberEther), and to measure how far it can be trusted:

- **[`cap/`](cap/)**: a UHD capture program that records the raw sample stream to disk in SigMF and proves, from the FPGA timestamps, that no sample is missing.
- **[`cal/`](cal/)**: Python scripts that calibrate the receiver's 0 dBFS in dBm against an HP 437B power meter, per frequency and RX gain, with the B210's own transmitter as the source.
- **[`docs/`](docs/)**: the *Spectrum Analyzer Manual* for CyberEther with a B210: screen, keyboard and mouse controls, settings, Max Hold, Spectral Density, readings in dBm, the LO offset, real-time and noise figures, and the B210 setup for 61.44 MS/s. Read [the PDF](docs/spectrum-analyzer-manual.pdf), or download [the HTML](docs/spectrum-analyzer-manual.html) (one file, figures included) and open it in a browser. The source is `docs/manual-src/manual.html`; `docs/manual-src/build.sh` rebuilds both with LibreOffice.

The CyberEther changes used with them are upstream pull requests: [luigifcruz/CyberEther, author hgi586](https://github.com/luigifcruz/CyberEther/pulls?q=is%3Apr+author%3Ahgi586).

## Hardware used

- Dell Precision 3560 laptop (i7-1185G7, Iris Xe, NVIDIA T500), Ubuntu, UHD 4.9.
- USRP B210 clone (AD9361, Kintex-7 XC7K325T) with its own FPGA image. A genuine B210 should work the same way with UHD's default image.
- Portable NVMe SSD on a 10 Gbit/s USB port, ext4.
- HP 437B power meter with an 8481D diode sensor and the 11708A 30 dB reference attenuator, on a USBTMC USB-GPIB adapter (XyphroLabs UsbGpib); a 10 dB SMA pad, an instrument-grade SMA cable and a 0.57 N·m SMA torque wrench.

## B210 clone notes

- **Never let UHD load the stock B210 image on a Kintex-7 clone.** Point `UHD_IMAGES_DIR` at the folder with the clone's image and pass `fpga=<path>` in the device arguments. Loading the stock image left the board unusable until it was unplugged.
- At 61.44 MS/s, set `num_recv_frames=1024` (about 34 ms of USB buffering). With UHD's default of 16 frames (about 0.5 ms), short receive-thread delays overflow. Programs that cannot pass device arguments can get it from `~/.config/uhd.conf`:

  ```
  [type=b200]
  num_recv_frames=1024
  ```

## Licences

- Code: GPL-3.0-or-later (see [LICENSE](LICENSE)).
- Documentation and the measurement data in `cal/data`: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

AI assistance: Claude Code (Anthropic) wrote most of this code and documentation and ran the measurements at the author's request, on the author's hardware.
