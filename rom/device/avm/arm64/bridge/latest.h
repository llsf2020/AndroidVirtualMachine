#pragma once

#include "bridge.h"
#include <mutex>
#include <optional>

namespace avm {

// One socket per HAL process, shared by its Binder and sensor threads.
// A closed stream invalidates all channels before any cached sample is returned.
class Reader {
public:
    explicit Reader(int fd = -1) : fd_(fd) {}
    ~Reader();
    std::optional<Sample> latest(Channel channel);
private:
    std::mutex lock_;
    int fd_;
    std::array<std::optional<Sample>, 7> samples_{};
};

std::optional<Sample> latest(Channel channel);
bool pulse(int ms);
} // namespace avm
