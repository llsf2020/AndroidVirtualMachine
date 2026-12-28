#include "bridge.h"

#include <cstdio>
#include <unistd.h>

int main() {
    int fd = avm::connect_bridge();
    if (fd < 0) {
        std::puts("AVM bridge unavailable");
        return 1;
    }
    avm::Sample sample{};
    auto result = avm::receive(fd, sample, 3000);
    close(fd);
    if (result != avm::Result::SampleReady) {
        std::puts("No valid AVM sample within 3 seconds");
        return 2;
    }
    std::puts("AVM sample received");
    return 0;
}
