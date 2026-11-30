// SPDX-License-Identifier: GPL-3.0-or-later
//
// cap: records the raw samples of a B210 to disk and proves that none is missing.
//
// Every packet received carries the timestamp of the FPGA's sample counter. The program
// compares that timestamp with the expected position (start + samples received so far):
// any gap is found, with its exact size and its position in the file. It also counts the
// overflows (O) and out-of-sequence packets (D) reported by UHD, and the blocks the disk
// did not absorb in time.
//
// Output in SigMF: <base>.sigmf-data (ci16_le) and <base>.sigmf-meta (JSON).
// Check an existing capture: cap --verify <base>

#include <uhd/usrp/multi_usrp.hpp>
#include <uhd/utils/thread.hpp>

#include <fcntl.h>
#include <getopt.h>
#include <sys/stat.h>
#include <unistd.h>

#include <atomic>
#include <chrono>
#include <cmath>
#include <complex>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

namespace {

using Clock = std::chrono::steady_clock;
using Sample = std::complex<int16_t>;

constexpr size_t ChunkSamples = size_t{1} << 20;  // 4 MiB per block
constexpr size_t ChunkBytes = ChunkSamples * sizeof(Sample);
constexpr size_t Alignment = 4096;

std::atomic<bool> interrupted{false};

struct Options {
    std::string args = "type=b200,num_recv_frames=1024";
    std::string antenna = "RX2";
    std::string base;
    double frequency = 2.45e9;
    double rate = 61.44e6;
    double gain = 40.0;
    double duration = 10.0;
    size_t ringMiB = 4096;
    bool gps = false;
    double pauseTest = 0.0;  // detector test: stop receiving for 200 ms at this second
};

struct Gap {
    uint64_t fileSample;  // position in the file where the gap is
    int64_t lost;         // missing samples
    const char* origin;   // "radio" (timestamp) or "disk" (block not absorbed)
};

// Queue of blocks between reception and writing: one producer, one consumer.
struct Ring {
    std::vector<Sample*> chunks;
    std::vector<size_t> filled;  // valid samples in each block
    std::atomic<uint64_t> head{0};
    std::atomic<uint64_t> tail{0};
    std::atomic<bool> done{false};
    std::atomic<bool> failed{false};
    std::atomic<uint64_t> written{0};
};

void usage() {
    std::cout <<
        "cap: verified capture of B210 samples (SigMF, ci16_le)\n"
        "  cap -o BASE [-f Hz] [-r S/s] [-g dB] [-d s] [-a RX2] [--ring MiB] [--gps] [--args ...]\n"
        "  cap --verify BASE\n"
        "  --test-pause S: stops receiving for 200 ms at second S (must report a loss)\n"
        "Defaults: -f 2.45e9 -r 61.44e6 -g 40 -d 10 -a RX2 --ring 4096\n"
        "  --args type=b200,num_recv_frames=1024\n";
}

std::string IsoUtc(std::time_t seconds, double fraction) {
    char text[64];
    std::tm tm{};
    gmtime_r(&seconds, &tm);
    std::strftime(text, sizeof(text), "%Y-%m-%dT%H:%M:%S", &tm);
    char frac[16];
    std::snprintf(frac, sizeof(frac), "%.6f", fraction);
    return std::string(text) + (frac + 1) + "Z";
}

std::string Escape(const std::string& text) {
    std::string out;
    for (const char c : text) {
        if (c == '"' || c == '\\') {
            out += '\\';
        }
        out += c;
    }
    return out;
}

void Writer(Ring& ring, int fd) {
    bool direct = true;
    for (;;) {
        const uint64_t tail = ring.tail.load(std::memory_order_relaxed);
        if (tail == ring.head.load(std::memory_order_acquire)) {
            if (ring.done.load(std::memory_order_acquire) &&
                tail == ring.head.load(std::memory_order_acquire)) {
                return;
            }
            std::this_thread::sleep_for(std::chrono::microseconds(500));
            continue;
        }
        const size_t slot = tail % ring.chunks.size();
        const size_t bytes = ring.filled[slot] * sizeof(Sample);
        if (direct && bytes % Alignment != 0) {
            // Last, partial block: O_DIRECT needs aligned sizes.
            fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) & ~O_DIRECT);
            direct = false;
        }
        const char* data = reinterpret_cast<const char*>(ring.chunks[slot]);
        size_t done = 0;
        while (done < bytes) {
            const ssize_t n = write(fd, data + done, bytes - done);
            if (n <= 0) {
                std::perror("write");
                ring.failed = true;
                return;
            }
            done += static_cast<size_t>(n);
        }
        ring.written.fetch_add(ring.filled[slot], std::memory_order_relaxed);
        ring.tail.store(tail + 1, std::memory_order_release);
    }
}

std::string ReadFile(const std::string& path) {
    std::ifstream in(path);
    std::stringstream text;
    text << in.rdbuf();
    return text.str();
}

// Reads a number after "key": in the JSON written by cap (not a general JSON parser).
bool FindNumber(const std::string& json, const std::string& key, double& value) {
    const auto at = json.find("\"" + key + "\":");
    if (at == std::string::npos) {
        return false;
    }
    value = std::strtod(json.c_str() + at + key.size() + 3, nullptr);
    return true;
}

int Verify(const std::string& base) {
    const std::string meta = ReadFile(base + ".sigmf-meta");
    double samples = 0, lost = 0, overflows = 0, sequence = 0;
    if (meta.empty() || !FindNumber(meta, "cap:samples", samples) ||
        !FindNumber(meta, "cap:lost_samples", lost) ||
        !FindNumber(meta, "cap:overflows", overflows) ||
        !FindNumber(meta, "cap:sequence_errors", sequence)) {
        std::cerr << "Cannot read the metadata: " << base << ".sigmf-meta\n";
        return 2;
    }
    struct stat st{};
    if (stat((base + ".sigmf-data").c_str(), &st) != 0) {
        std::cerr << "File not found: " << base << ".sigmf-data\n";
        return 2;
    }
    const auto expected = static_cast<uint64_t>(samples) * sizeof(Sample);
    const bool sizeOk = static_cast<uint64_t>(st.st_size) == expected;
    const bool clean = lost == 0 && overflows == 0 && sequence == 0;
    std::printf("File size: %lld bytes, expected %llu (%s)\n",
                static_cast<long long>(st.st_size), static_cast<unsigned long long>(expected),
                sizeOk ? "OK" : "DIFFERENT");
    std::printf("Recorded losses: %.0f samples, %.0f O, %.0f D\n", lost, overflows, sequence);
    std::printf("%s\n", sizeOk && clean ? "CAPTURE COMPLETE: no sample lost."
                                        : "CAPTURE INCOMPLETE.");
    return sizeOk && clean ? 0 : 1;
}

}  // namespace

int main(int argc, char** argv) {
    Options opt;
    std::string verify;
    const option longOptions[] = {
        {"args", required_argument, nullptr, 'A'},
        {"ring", required_argument, nullptr, 'R'},
        {"gps", no_argument, nullptr, 'G'},
        {"test-pause", required_argument, nullptr, 'P'},
        {"verify", required_argument, nullptr, 'V'},
        {"verifier", required_argument, nullptr, 'V'},  // former name
        {"help", no_argument, nullptr, 'h'},
        {nullptr, 0, nullptr, 0},
    };
    for (int c; (c = getopt_long(argc, argv, "o:f:r:g:d:a:h", longOptions, nullptr)) != -1;) {
        switch (c) {
            case 'o': opt.base = optarg; break;
            case 'f': opt.frequency = std::atof(optarg); break;
            case 'r': opt.rate = std::atof(optarg); break;
            case 'g': opt.gain = std::atof(optarg); break;
            case 'd': opt.duration = std::atof(optarg); break;
            case 'a': opt.antenna = optarg; break;
            case 'A': opt.args = optarg; break;
            case 'R': opt.ringMiB = std::strtoul(optarg, nullptr, 10); break;
            case 'G': opt.gps = true; break;
            case 'P': opt.pauseTest = std::atof(optarg); break;
            case 'V': verify = optarg; break;
            default: usage(); return c == 'h' ? 0 : 2;
        }
    }
    if (!verify.empty()) {
        return Verify(verify);
    }
    if (opt.base.empty() || opt.duration <= 0 || opt.rate <= 0) {
        usage();
        return 2;
    }

    // ---- Block queue in memory, touched up front to avoid page faults later ----
    Ring ring;
    const size_t chunkCount = std::max<size_t>(4, opt.ringMiB * 1024 * 1024 / ChunkBytes);
    for (size_t i = 0; i < chunkCount; ++i) {
        auto* chunk = static_cast<Sample*>(std::aligned_alloc(Alignment, ChunkBytes));
        if (!chunk) {
            std::cerr << "Not enough memory for a " << opt.ringMiB << " MiB ring.\n";
            return 1;
        }
        std::memset(static_cast<void*>(chunk), 0, ChunkBytes);
        ring.chunks.push_back(chunk);
    }
    ring.filled.assign(chunkCount, 0);

    const std::string dataPath = opt.base + ".sigmf-data";
    const int fd = open(dataPath.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_DIRECT, 0644);
    if (fd < 0) {
        std::perror(dataPath.c_str());
        return 1;
    }

    // ---- Radio ----
    auto usrp = uhd::usrp::multi_usrp::make(opt.args);
    if (opt.gps) {
        usrp->set_clock_source("gpsdo");
        usrp->set_time_source("gpsdo");
        std::cout << "Waiting for the GPS lock" << std::flush;
        for (int i = 0; i < 300 && !usrp->get_mboard_sensor("ref_locked").to_bool(); ++i) {
            std::cout << '.' << std::flush;
            std::this_thread::sleep_for(std::chrono::seconds(1));
        }
        if (!usrp->get_mboard_sensor("ref_locked").to_bool()) {
            std::cerr << "\nThe GPS does not lock (antenna? view of the sky?).\n";
            return 1;
        }
        // Aligns the FPGA counter on GPS time at the next PPS edge.
        const auto gpsTime = usrp->get_mboard_sensor("gps_time").to_int();
        usrp->set_time_next_pps(uhd::time_spec_t(static_cast<double>(gpsTime + 1)));
        std::this_thread::sleep_for(std::chrono::milliseconds(1500));
        std::cout << " locked.\n";
    } else {
        usrp->set_time_now(uhd::time_spec_t(0.0));
    }
    usrp->set_rx_rate(opt.rate);
    usrp->set_rx_freq(uhd::tune_request_t(opt.frequency));
    usrp->set_rx_gain(opt.gain);
    usrp->set_rx_antenna(opt.antenna);
    const double rate = usrp->get_rx_rate();
    if (std::abs(rate - opt.rate) > 1.0) {
        std::cerr << "Applied rate " << rate << " instead of " << opt.rate << ".\n";
        return 1;
    }
    std::this_thread::sleep_for(std::chrono::milliseconds(200));

    uhd::stream_args_t streamArgs("sc16", "sc16");
    streamArgs.channels = {0};
    auto rx = usrp->get_rx_stream(streamArgs);
    const size_t packet = rx->get_max_num_samps();

    const auto total = static_cast<uint64_t>(std::llround(opt.duration * rate));
    std::signal(SIGINT, [](int) { interrupted = true; });

    std::thread writer(Writer, std::ref(ring), fd);
    uhd::set_thread_priority_safe(1.0, true);

    // Starts at a set time, so the timestamp of the first sample is known.
    const uhd::time_spec_t startTime = usrp->get_time_now() + uhd::time_spec_t(1.0);
    const std::time_t wallStart = std::time(nullptr) + 1;
    uhd::stream_cmd_t start(uhd::stream_cmd_t::STREAM_MODE_START_CONTINUOUS);
    start.stream_now = false;
    start.time_spec = startTime;
    rx->issue_stream_cmd(start);

    // The radio starts a few samples after the requested time: the reference is the
    // timestamp of the first packet received, and the offset is recorded separately.
    long long startTicks = 0;
    long long startOffset = 0;
    uhd::time_spec_t firstTime = startTime;
    bool timed = false;
    uint64_t device = 0;    // samples sent by the radio since the start (gaps included)
    uint64_t inFile = 0;    // samples placed in the file
    uint64_t overflows = 0, sequenceErrors = 0, timeouts = 0;
    int64_t lostRadio = 0, lostDisk = 0;
    std::vector<Gap> gaps;
    std::vector<Sample> scratch(packet);
    size_t offset = 0;      // position in the current block
    bool dropping = false;  // current block dropped for lack of room
    uint64_t ringPeak = 0;
    uhd::rx_metadata_t md;
    bool first = true;
    auto lastReport = Clock::now();
    const auto begin = Clock::now();

    std::cout << "Capturing " << total << " samples at " << rate / 1e6 << " MS/s ("
              << opt.duration << " s) to " << dataPath << '\n';

    while (device < total && !interrupted && !ring.failed) {
        const uint64_t head = ring.head.load(std::memory_order_relaxed);
        if (offset == 0) {
            const uint64_t used = head - ring.tail.load(std::memory_order_acquire);
            ringPeak = std::max(ringPeak, used);
            dropping = used >= chunkCount;
        }
        Sample* target = dropping ? scratch.data()
                                  : ring.chunks[head % chunkCount] + offset;
        const size_t want = dropping ? packet
            : std::min<uint64_t>({packet, ChunkSamples - offset, total - device});
        const size_t got = rx->recv(target, std::min<uint64_t>(want, total - device), md,
                                    first ? 3.0 : 0.5, true);

        if (md.error_code == uhd::rx_metadata_t::ERROR_CODE_TIMEOUT) {
            if (++timeouts > 3) {
                std::cerr << "No more samples from the radio.\n";
                break;
            }
            continue;
        }
        if (md.error_code == uhd::rx_metadata_t::ERROR_CODE_OVERFLOW) {
            md.out_of_sequence ? ++sequenceErrors : ++overflows;
            continue;
        }
        if (md.error_code != uhd::rx_metadata_t::ERROR_CODE_NONE) {
            std::cerr << "Receive error: " << md.strerror() << '\n';
            break;
        }
        first = false;
        timeouts = 0;
        if (got == 0) {
            continue;
        }

        // The packet's timestamp must fall exactly on the expected sample.
        if (md.has_time_spec && !timed) {
            timed = true;
            firstTime = md.time_spec;
            startTicks = md.time_spec.to_ticks(rate);
            startOffset = startTicks - startTime.to_ticks(rate);
        }
        if (md.has_time_spec) {
            const long long ticks = md.time_spec.to_ticks(rate) - startTicks;
            const auto expected = static_cast<long long>(device);
            if (ticks != expected) {
                const int64_t lost = ticks - expected;
                gaps.push_back({inFile, lost, "radio"});
                lostRadio += lost;
                device = ticks > 0 ? static_cast<uint64_t>(ticks) : 0;
            }
        }

        device += got;
        if (opt.pauseTest > 0 && device >= static_cast<uint64_t>(opt.pauseTest * rate)) {
            opt.pauseTest = 0;
            std::this_thread::sleep_for(std::chrono::milliseconds(200));
        }
        if (dropping) {
            lostDisk += static_cast<int64_t>(got);
            if (gaps.empty() || gaps.back().fileSample != inFile ||
                std::strcmp(gaps.back().origin, "disk") != 0) {
                gaps.push_back({inFile, 0, "disk"});
            }
            gaps.back().lost += static_cast<int64_t>(got);
            continue;
        }
        offset += got;
        inFile += got;
        if (offset == ChunkSamples || device >= total) {
            ring.filled[head % chunkCount] = offset;
            ring.head.store(head + 1, std::memory_order_release);
            offset = 0;
        }

        const auto now = Clock::now();
        if (now - lastReport >= std::chrono::seconds(1)) {
            lastReport = now;
            const double elapsed = std::chrono::duration<double>(now - begin).count();
            std::printf("\r%6.0f s  ring peak %3.0f %%  disk %6.1f MB/s  lost %lld  O %llu  D %llu ",
                        elapsed, 100.0 * ringPeak / chunkCount,
                        ring.written.load() * sizeof(Sample) / 1e6 / elapsed,
                        static_cast<long long>(lostRadio + lostDisk),
                        static_cast<unsigned long long>(overflows),
                        static_cast<unsigned long long>(sequenceErrors));
            std::fflush(stdout);
        }
    }
    if (offset > 0) {
        const uint64_t head = ring.head.load(std::memory_order_relaxed);
        ring.filled[head % chunkCount] = offset;
        ring.head.store(head + 1, std::memory_order_release);
    }

    rx->issue_stream_cmd(uhd::stream_cmd_t(uhd::stream_cmd_t::STREAM_MODE_STOP_CONTINUOUS));
    while (rx->recv(scratch.data(), scratch.size(), md, 0.2, true) > 0) {
    }
    ring.done = true;
    writer.join();
    fsync(fd);
    close(fd);

    const bool stoppedEarly = device < total;
    const int64_t lost = lostRadio + lostDisk;
    const bool clean = timed && lost == 0 && overflows == 0 && sequenceErrors == 0 && !stoppedEarly &&
                       !ring.failed && ring.written == inFile;

    // ---- SigMF metadata ----
    std::ofstream meta(opt.base + ".sigmf-meta");
    meta.precision(12);
    meta << "{\n  \"global\": {\n"
         << "    \"core:datatype\": \"ci16_le\",\n"
         << "    \"core:sample_rate\": " << rate << ",\n"
         << "    \"core:version\": \"1.0.0\",\n"
         << "    \"core:recorder\": \"cap\",\n"
         << "    \"core:hw\": \"" << Escape(usrp->get_mboard_name()) << " ("
         << Escape(opt.args) << "), antenna " << Escape(opt.antenna) << "\",\n"
         << "    \"core:description\": \"Raw B210 capture, full scale 32768\",\n"
         << "    \"cap:gain\": " << usrp->get_rx_gain() << ",\n"
         << "    \"cap:bandwidth\": " << usrp->get_rx_bandwidth() << ",\n"
         << "    \"cap:time_source\": \"" << (opt.gps ? "gpsdo" : "internal") << "\",\n"
         << "    \"cap:samples\": " << inFile << ",\n"
         << "    \"cap:lost_samples\": " << lost << ",\n"
         << "    \"cap:overflows\": " << overflows << ",\n"
         << "    \"cap:sequence_errors\": " << sequenceErrors << ",\n"
         << "    \"cap:complete\": " << (clean ? "true" : "false") << "\n"
         << "  },\n  \"captures\": [\n    {\n"
         << "      \"core:sample_start\": 0,\n"
         << "      \"core:frequency\": " << usrp->get_rx_freq() << ",\n"
         << "      \"core:datetime\": \""
         << (opt.gps ? IsoUtc(static_cast<std::time_t>(firstTime.get_full_secs()),
                              firstTime.get_frac_secs())
                     : IsoUtc(wallStart, 0.0))
         << "\",\n"
         << "      \"cap:device_time\": " << firstTime.get_real_secs() << ",\n"
         << "      \"cap:start_offset\": " << startOffset << "\n"
         << "    }\n  ],\n  \"annotations\": [";
    for (size_t i = 0; i < gaps.size(); ++i) {
        meta << (i ? "," : "") << "\n    {\"core:sample_start\": " << gaps[i].fileSample
             << ", \"core:sample_count\": 0, \"core:comment\": \"" << gaps[i].lost
             << " samples lost (" << gaps[i].origin << ")\"}";
    }
    meta << (gaps.empty() ? "" : "\n  ") << "]\n}\n";
    meta.close();

    const double seconds = static_cast<double>(inFile) / rate;
    std::printf("\n\n--- Report ---\n");
    std::printf("Samples in the file         : %llu (%.3f s)\n",
                static_cast<unsigned long long>(inFile), seconds);
    std::printf("Written to disk             : %llu\n",
                static_cast<unsigned long long>(ring.written.load()));
    std::printf("Start after the set time    : %lld samples\n", startOffset);
    if (!timed) {
        std::printf("No timestamp received: continuity cannot be checked.\n");
    }
    std::printf("Timestamp gaps (radio)      : %lld samples\n",
                static_cast<long long>(lostRadio));
    std::printf("Blocks not absorbed (disk)  : %lld samples\n",
                static_cast<long long>(lostDisk));
    std::printf("Overflows O / sequence D    : %llu / %llu\n",
                static_cast<unsigned long long>(overflows),
                static_cast<unsigned long long>(sequenceErrors));
    std::printf("Ring peak                   : %.0f %% of %zu MiB\n",
                100.0 * ringPeak / chunkCount, chunkCount * ChunkBytes >> 20);
    if (stoppedEarly) {
        std::printf("Capture stopped before the end.\n");
    }
    std::printf("%s\n", clean ? "CAPTURE COMPLETE: no sample lost."
                              : "CAPTURE INCOMPLETE: see the losses above.");
    return clean ? 0 : 1;
}
