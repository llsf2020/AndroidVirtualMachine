#include "hardware_bridge.h"

#include <cerrno>
#include <cstdio>
#include <fcntl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

namespace vine {
namespace {
constexpr char endpoint[] = "avm-hw";

bool deliver(int fd, const std::string& line) {
    return send(fd, line.data(), line.size(), MSG_DONTWAIT | MSG_NOSIGNAL) == static_cast<ssize_t>(line.size());
}

int duration(const std::string& line) {
    constexpr char prefix[] = "v1 vibrate ";
    if (line.compare(0, sizeof(prefix) - 1, prefix) != 0 || line.size() > sizeof(prefix) + 2) return 0;
    int ms = 0;
    for (size_t i = sizeof(prefix) - 1; i < line.size(); ++i) {
        if (line[i] < '0' || line[i] > '9') return 0;
        ms = 10 * ms + line[i] - '0';
    }
    return ms <= 250 ? ms : 0;
}
} // namespace

HardwareBridge::~HardwareBridge() {
    for (int fd : peers_) close(fd);
    if (server_ >= 0) close(server_);
    if (bound_) unlinkat(dir_, endpoint, 0);
    if (dir_ >= 0) close(dir_);
}

bool HardwareBridge::start(const std::string& run, bool vibration) {
    vibration_ = vibration;
    dir_ = open(run.c_str(), O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW | O_RDONLY);
    if (dir_ < 0) return false;
    struct stat st{};
    if (fstatat(dir_, endpoint, &st, AT_SYMLINK_NOFOLLOW) == 0) {
        if (!S_ISSOCK(st.st_mode) || unlinkat(dir_, endpoint, 0) != 0) return false;
    }
    sockaddr_un addr{};
    addr.sun_family = AF_UNIX;
    // The complete app-private path often exceeds sun_path.
    snprintf(addr.sun_path, sizeof(addr.sun_path), "/proc/self/fd/%d/%s", dir_, endpoint);
    server_ = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (server_ < 0 || bind(server_, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) != 0) return false;
    bound_ = true;
    return listen(server_, 8) == 0;
}

bool HardwareBridge::publish(const std::string& record) {
    if (record.size() > 192) return false;
    const auto split = record.find(' ');
    const auto key = record.substr(0, split);
    if (key != "accel" && key != "gyro" && key != "mag" && key != "light" &&
        key != "proximity" && key != "location" && key != "battery") return false;
    if (split == std::string::npos || split + 1 >= record.size() ||
        record.find_first_not_of("0123456789.eE+- ", split + 1) != std::string::npos) return false;
    const auto& line = latest_[key] = "v1 " + record;
    for (auto it = peers_.begin(); it != peers_.end();) {
        if (deliver(*it, line)) {
            ++it;
        } else {
            // A stalled reader must reconnect and gets fresh values then.
            close(*it);
            it = peers_.erase(it);
        }
    }
    return true;
}

int HardwareBridge::poll_vibration() {
    for (int i = 0; i < 8; ++i) {
        int fd = accept4(server_, nullptr, nullptr, SOCK_NONBLOCK | SOCK_CLOEXEC);
        if (fd < 0) break;
        ucred peer{};
        socklen_t len = sizeof(peer);
        bool ok = peers_.size() < 8 && getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &len) == 0 && peer.uid == getuid();
        for (const auto& entry : latest_) ok = ok && deliver(fd, entry.second);
        if (ok) peers_.push_back(fd);
        else close(fd);
    }
    int pulse = 0;
    for (auto it = peers_.begin(); it != peers_.end();) {
        char buf[32];
        const auto n = recv(*it, buf, sizeof(buf), MSG_DONTWAIT);
        if (n < 0 && (errno == EAGAIN || errno == EINTR)) {
            ++it;
            continue;
        }
        const int ms = n > 0 && vibration_ ? duration(std::string(buf, n)) : 0;
        if (!ms) {
            close(*it);
            it = peers_.erase(it);
            continue;
        }
        ++it;
        const auto now = std::chrono::steady_clock::now();
        if (now >= next_) {
            pulse = ms;
            next_ = now + std::chrono::seconds(1);
        }
    }
    return pulse;
}
} // namespace vine
