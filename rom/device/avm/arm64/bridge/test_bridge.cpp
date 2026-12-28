#include "latest.h"

#include <cassert>
#include <cstdlib>
#include <string>
#include <sys/socket.h>
#include <unistd.h>

int main(int argc, char** argv) {
    using namespace avm;
    Sample sample{};
    if (argc == 2) {
        // A connected descriptor from the actual rootless helper integration test.
        int fd = std::atoi(argv[1]);
        assert(receive(fd, sample, 3000) == Result::SampleReady);
        assert(sample.channel == Channel::Battery && sample.elapsed_ns == 123);
        assert(sample.values[0] == 80 && sample.values[1] == 0);
        assert(vibrate(fd, 30));
        return 0;
    }

    assert(parse("v1 accel 12 0 0 9.80665", sample) && sample.channel == Channel::Accel);
    assert(parse("v1 gyro 13 -1.2E-3 3 4", sample) && sample.channel == Channel::Gyro);
    assert(parse("v1 mag 14 10 20 -30", sample) && sample.channel == Channel::Magnetic);
    assert(parse("v1 light 15 30", sample) && sample.channel == Channel::Light);
    assert(parse("v1 proximity 16 5", sample) && sample.channel == Channel::Proximity);
    assert(parse("v1 location 17 -90 180 5", sample) && sample.channel == Channel::Location);
    for (auto invalid : {"", "v2 light 1 1", "v1 gps 1 1", "v1 gyro 0 1 2",
                         "v1 location 0 91 0 3", "v1 location 0 0 0 -1", "v1 light 0 1e500",
                         "v1 battery 0 101 0", "v1 battery 0 80 2", "v1 battery 1 50 0 x",
                         "v1 light -1 10", "v1 light 1 NaN", "v1 proximity 1 -5"}) {
        assert(!parse(invalid, sample));
        assert(sample.channel == Channel::Location && sample.elapsed_ns == 17);
    }
    int stream[2];
    assert(socketpair(AF_UNIX, SOCK_SEQPACKET, 0, stream) == 0);
    Reader reader(stream[0]);
    assert(!reader.latest(Channel::Location));
    for (std::string line : {"v1 accel 25 1 2 3", "v1 location 26 35 -90 4", "v1 accel 24 0 0 0",
                             "v1 battery 27 88 1"}) {
        assert(send(stream[1], line.data(), line.size(), 0) == static_cast<ssize_t>(line.size()));
    }
    assert(reader.latest(Channel::Accel)->elapsed_ns == 25);
    assert(reader.latest(Channel::Location)->values[2] == 4);
    assert(reader.latest(Channel::Battery)->values[0] == 88);
    close(stream[1]);
    assert(!reader.latest(Channel::Location));
    int pair[2];
    assert(socketpair(AF_UNIX, SOCK_SEQPACKET, 0, pair) == 0);
    assert(receive(pair[0], sample, 0) == Result::Timeout);
    std::string oversized(256, '1');
    assert(send(pair[1], oversized.data(), oversized.size(), 0) == 256);
    assert(receive(pair[0], sample, 20) == Result::Invalid);
    assert(!vibrate(pair[0], 0) && !vibrate(pair[0], 251));
    assert(vibrate(pair[0], 250));
    char line[32]{};
    assert(recv(pair[1], line, sizeof(line), 0) == 14);
    assert(std::string(line) == "v1 vibrate 250");
    close(pair[1]);
    assert(receive(pair[0], sample, 20) == Result::Disconnected);
    close(pair[0]);
    return 0;
}
