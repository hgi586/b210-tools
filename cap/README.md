# cap: verified capture to disk

`cap` records one B210 receive channel to a SigMF file (`ci16_le`) and checks, while it records, that every sample is there.

- **FPGA timestamps.** Each USB packet carries the time of the FPGA's sample counter. The timestamp of every packet must equal the start time plus the samples already received; any difference is a gap, recorded with its size and its position in the file.
- **UHD's own signals.** Overflows (`O`) and out-of-sequence packets (`D`) are counted separately.
- **The disk.** A real-time receive thread only copies and checks. A writer thread drains a lock-free ring of 4 MiB blocks (4 GiB by default, about 17 s at 61.44 MS/s) with `O_DIRECT`, so a slow write delays the ring, never the radio. A block the ring could not take is counted as a disk loss.
- **Proof afterwards.** The `.sigmf-meta` file records the sample count, the losses and an annotation at each gap; `cap --verify BASE` checks the file size against it.

Five minutes at 61.44 MS/s (245.76 MB/s) to a portable NVMe SSD: no gap.

## Build

Needs the UHD development files (`libuhd-dev` on Debian and Ubuntu).

```
g++ -std=c++20 -O2 -o cap cap.cc -luhd -lpthread
```

## Use

```
cap -o BASE [-f Hz] [-r S/s] [-g dB] [-d s] [-a RX2] [--ring MiB] [--gps] [--args ...]
cap --verify BASE
```

Defaults: 2.45 GHz, 61.44 MS/s, gain 40, 10 s, antenna RX2, 4096 MiB ring, `--args type=b200,num_recv_frames=1024`.

On a Kintex-7 clone, pass the clone's FPGA image, and set `UHD_IMAGES_DIR` so that UHD never falls back to the stock image:

```
UHD_IMAGES_DIR=$HOME/uhd_images ./cap -o /media/ssd/take1 -d 300 \
    --args type=b200,fpga=$HOME/uhd_images/usrp_b210_fpga_github.bin,num_recv_frames=1024
./cap --verify /media/ssd/take1
```

`--test-pause S` stops reading for 200 ms at second S; the capture must then report a loss, which checks the detector itself.

## Limits

- One channel, `sc16` only.
- The radio starts a few samples after the requested time (13 at 61.44 MS/s on the clone); the first packet's timestamp is the reference and the offset is written to the metadata.
- `--gps` waits for `ref_locked` from a GPSDO. The clone's GPS module gives time and PPS but no disciplined 10 MHz, so on that board `--gps` never locks and exits.
