#include "latest.h"

#include <atomic>
#include <chrono>
#include <thread>
#include <poll.h>
#include <unistd.h>

namespace avm {

Reader::~Reader() {
    if (fd_ >= 0) close(fd_);
}

std::optional<Sample> Reader::latest(Channel channel) {
    std::lock_guard<std::mutex> guard(lock_);
    if (fd_ < 0) fd_ = connect_bridge();
    if (fd_ < 0) return {};
    for (int i = 0; i < 256; ++i) {
        pollfd p{fd_, POLLIN, 0};
        if (poll(&p, 1, 0) < 0 || (p.revents & (POLLHUP | POLLERR | POLLNVAL))) break;
        if (!(p.revents & POLLIN)) return samples_[static_cast<size_t>(channel)];
        Sample sample{};
        if (receive(fd_, sample, 0) != Result::SampleReady) break;
        auto& saved = samples_[static_cast<size_t>(sample.channel)];
        if (!saved || sample.elapsed_ns > saved->elapsed_ns) saved = sample;
    }
    close(fd_);
    fd_ = -1;
    samples_ = {};
    return {};
}

std::optional<Sample> latest(Channel channel) {
    // The bridge broadcasts all channels. Drain even between slow battery
    // and GNSS queries so motion traffic cannot stall those connections.
    struct Pump {
        Reader reader;
        std::atomic<bool> stopping{false};
        std::thread worker{[this] {
            while (!stopping.load()) {
                reader.latest(Channel::Battery);
                std::this_thread::sleep_for(std::chrono::milliseconds(200));
            }
        }};
        ~Pump() {
            stopping.store(true);
            worker.join();
        }
    };
    static Pump pump;
    return pump.reader.latest(channel);
}

bool pulse(int ms) {
    if (ms <= 0 || ms > 250) return false;
    int fd = connect_bridge();
    if (fd < 0) return false;
    bool sent = vibrate(fd, ms);
    close(fd);
    return sent;
}
} // namespace avm
