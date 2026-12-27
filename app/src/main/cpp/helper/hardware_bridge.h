#pragma once

#include <chrono>
#include <map>
#include <string>
#include <vector>

namespace vine {

// Owned by the helper event loop. Never block the control pipe on a guest.
class HardwareBridge {
public:
    HardwareBridge() = default;
    HardwareBridge(const HardwareBridge&) = delete;
    HardwareBridge& operator=(const HardwareBridge&) = delete;
    ~HardwareBridge();

    bool start(const std::string& run, bool vibration);
    bool publish(const std::string& record);
    int poll_vibration();

private:
    int dir_ = -1;
    int server_ = -1;
    bool bound_ = false;
    bool vibration_ = false;
    std::chrono::steady_clock::time_point next_{};
    std::vector<int> peers_;
    std::map<std::string, std::string> latest_;
};

} // namespace vine
