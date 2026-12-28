#pragma once

#include <array>
#include <cstdint>
#include <string_view>

namespace avm {

enum class Channel { Accel, Gyro, Magnetic, Light, Proximity, Location, Battery };

struct Sample {
    Channel channel;
    int64_t elapsed_ns;
    std::array<double, 3> values;
};

bool parse(std::string_view packet, Sample& sample);

// The caller owns the returned fd. Close and reconnect after a disconnect.
int connect_bridge();
enum class Result { SampleReady, Disconnected, Invalid, Timeout };
Result receive(int fd, Sample& sample, int timeout_ms);
bool vibrate(int fd, int ms);

} // namespace avm
