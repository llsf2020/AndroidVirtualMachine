#include "bridge.h"

#include <charconv>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <poll.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

namespace avm {
namespace {
constexpr size_t max_packet = 195;
struct Format {
    std::string_view key;
    Channel channel;
    size_t count;
};
constexpr Format formats[] = {
    {"accel", Channel::Accel, 3}, {"gyro", Channel::Gyro, 3},
    {"mag", Channel::Magnetic, 3}, {"light", Channel::Light, 1},
    {"proximity", Channel::Proximity, 1}, {"location", Channel::Location, 3},
    {"battery", Channel::Battery, 2},
};

std::string_view take(std::string_view& line) {
    auto end = line.find(' ');
    auto word = line.substr(0, end);
    line.remove_prefix(end == line.npos ? line.size() : end + 1);
    return word;
}
} // namespace

bool parse(std::string_view line, Sample& sample) {
    if (line.empty() || line.size() > max_packet || line.back() == ' ' || take(line) != "v1") return false;
    auto key = take(line);
    const Format* format = nullptr;
    for (const auto& f : formats) if (key == f.key) format = &f;
    if (!format) return false;
    Sample value{format->channel, 0, {}};
    auto timestamp = take(line);
    if (timestamp.empty()) return false;
    auto end = timestamp.data() + timestamp.size();
    auto parsed = std::from_chars(timestamp.data(), end, value.elapsed_ns);
    if (parsed.ec != std::errc{} || parsed.ptr != end || value.elapsed_ns < 0) return false;
    auto& v = value.values;
    for (size_t i = 0; i < format->count; ++i) {
        auto word = take(line);
        char buf[48]{};
        if (word.empty() || word.size() >= sizeof(buf) ||
            word.find_first_not_of("0123456789.eE+-") != word.npos) return false;
        std::memcpy(buf, word.data(), word.size());
        char* tail = nullptr;
        v[i] = std::strtod(buf, &tail);
        if (tail != buf + word.size() || !std::isfinite(v[i])) return false;
    }
    if (!line.empty()) return false;
    if (key == "location" && (std::abs(v[0]) > 90 || std::abs(v[1]) > 180 || v[2] < 0)) return false;
    if (key == "battery" && (v[0] < 0 || v[0] > 100 || std::floor(v[0]) != v[0] ||
                             (v[1] != 0 && v[1] != 1))) return false;
    if ((key == "light" || key == "proximity") && v[0] < 0) return false;
    sample = value;
    return true;
}

int connect_bridge() {
    sockaddr_un addr{};
    addr.sun_family = AF_UNIX;
    constexpr char path[] = "/run/user/1000/avm-hw";
    std::memcpy(addr.sun_path, path, sizeof(path));
    int fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (fd < 0) return -1;
    if (connect(fd, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) == 0) return fd;
    close(fd);
    return -1;
}

Result receive(int fd, Sample& sample, int timeout_ms) {
    if (fd < 0 || timeout_ms < 0) return Result::Invalid;
    pollfd p{fd, POLLIN, 0};
    int ready = poll(&p, 1, timeout_ms);
    if (!ready) return Result::Timeout;
    if (ready < 0) return Result::Disconnected;
    char buf[max_packet + 1];
    auto n = recv(fd, buf, sizeof(buf), MSG_DONTWAIT);
    if (n <= 0) return Result::Disconnected;
    return parse({buf, static_cast<size_t>(n)}, sample) ? Result::SampleReady : Result::Invalid;
}

bool vibrate(int fd, int ms) {
    if (ms < 1 || ms > 250) return false;
    char buf[32];
    int n = std::snprintf(buf, sizeof(buf), "v1 vibrate %d", ms);
    return n > 0 && send(fd, buf, n, MSG_NOSIGNAL | MSG_DONTWAIT) == n;
}
} // namespace avm
