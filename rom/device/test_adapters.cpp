// Host contract tests. Compile the very same adapter bodies against small
// test doubles, without requiring a framework image or a Binder driver.
#include "latest.h"

#include <cassert>
#include <chrono>
#include <memory>
#include <string>
#include <vector>

namespace avm {
std::optional<Sample> input;
int duration;
std::optional<Sample> latest(Channel channel) {
    if (input && input->channel == channel) return input;
    return {};
}
bool pulse(int ms) {
    duration = ms;
    return true;
}
} // namespace avm

enum class SensorType { ACCELEROMETER, GYROSCOPE, MAGNETIC_FIELD, LIGHT, PROXIMITY };
enum class SensorStatus { ACCURACY_MEDIUM };
struct EventPayload {
    enum class Tag { scalar, vec3 };
    struct Vec3 { float x, y, z; SensorStatus status; } value{};
    float scalar{};
    template<Tag T, typename V> void set(V v) {
        if constexpr (T == Tag::scalar) scalar = v;
        else value = v;
    }
};
struct Event { int sensorHandle; SensorType sensorType; int64_t timestamp; EventPayload payload; };
struct Sensor {
    struct { SensorType type; int sensorHandle; } mSensorInfo{SensorType::ACCELEROMETER, 1};
    int64_t mAvmLastEvent = -1;
    std::vector<Event> read() {
#include "adapters/sensors.inc"
    }
};

namespace android { int64_t elapsedRealtimeNano() { return 45000000000LL; } }
struct ElapsedRealtime { enum { HAS_TIMESTAMP_NS = 1 }; int flags; int64_t timestampNs; };
struct GnssLocation {
    enum { HAS_LAT_LONG = 1, HAS_HORIZONTAL_ACCURACY = 16 };
    int gnssLocationFlags;
    double latitudeDegrees, longitudeDegrees, horizontalAccuracyMeters;
    ElapsedRealtime elapsedRealtime;
    int64_t timestampMillis;
};
struct Gnss {
    bool mIsActive = true, mFirstFixReceived = false;
    int mMinIntervalMs = 1000, received = 0;
    struct { bool wait_for(std::chrono::milliseconds) { return false; } } mThreadBlocker;
    void reportLocation(const GnssLocation& fix) {
        assert(fix.latitudeDegrees == 20 && fix.longitudeDegrees == -40);
        assert(fix.horizontalAccuracyMeters == 8 && fix.gnssLocationFlags == 17);
        ++received;
    }
    void poll() {
#include "adapters/gnss.inc"
    }
};

enum { EX_UNSUPPORTED_OPERATION = 1, EX_ILLEGAL_ARGUMENT, EX_ILLEGAL_STATE };
namespace ndk {
struct ScopedAStatus {
    int error;
    static ScopedAStatus ok() { return {0}; }
    static ScopedAStatus fromExceptionCode(int code) { return {code}; }
};
}
namespace aidl::android::hardware::health {
enum class BatteryHealth { GOOD };
enum class BatteryStatus { DISCHARGING, FULL, CHARGING };
enum class BatteryCapacityLevel { UNSUPPORTED };
struct HealthInfo {
    int batteryLevel, batteryVoltageMillivolts, batteryTemperatureTenthsCelsius;
    int batteryChargeTimeToFullNowSeconds;
    bool chargerAcOnline, batteryPresent;
    BatteryHealth batteryHealth;
    BatteryStatus batteryStatus;
    BatteryCapacityLevel batteryCapacityLevel;
    std::string batteryTechnology;
};
struct Health {
    virtual ~Health() = default;
    virtual ndk::ScopedAStatus getCapacity(int32_t*) = 0;
    virtual ndk::ScopedAStatus getChargeStatus(BatteryStatus*) = 0;
    virtual void UpdateHealthInfo(HealthInfo*) = 0;
};
}
#define AVM_HEALTH
#include "adapters/health.inc"

namespace aidl::android::hardware::vibrator {
enum class Effect { CLICK, TICK };
enum class EffectStrength { LIGHT, MEDIUM, STRONG };
struct IVibratorCallback {};
struct Vibrator {
    virtual ~Vibrator() = default;
    virtual ndk::ScopedAStatus getCapabilities(int32_t*) = 0;
    virtual ndk::ScopedAStatus on(int32_t, const std::shared_ptr<IVibratorCallback>&) = 0;
    virtual ndk::ScopedAStatus perform(Effect, EffectStrength,
                                      const std::shared_ptr<IVibratorCallback>&, int32_t*) = 0;
};
}
#include "adapters/vibrator.inc"

int main() {
    using namespace avm;
    Sensor s;
    assert(s.read().empty());
    input = Sample{Channel::Accel, 23, {1, 2, 3}};
    auto events = s.read();
    assert(events.size() == 1 && events[0].payload.value.z == 3);
    assert(s.read().empty());
    s.mSensorInfo.type = SensorType::LIGHT;
    input = Sample{Channel::Light, 24, {50}};
    assert(s.read().front().payload.scalar == 50);
    Gnss g;
    g.poll();
    input = Sample{Channel::Location, 0, {20, -40, 8}};
    g.poll();
    assert(g.received == 0);
    input->elapsed_ns = 44000000000LL;
    g.poll();
    assert(g.received == 1);
    using namespace aidl::android::hardware::health;
    GuestHealth guestHealth;
    Health& health = guestHealth;
    HealthInfo info{};
    health.UpdateHealthInfo(&info);
    assert(info.batteryLevel == 100 && info.chargerAcOnline);
    input = Sample{Channel::Battery, 1, {72, 0}};
    health.UpdateHealthInfo(&info);
    assert(info.batteryLevel == 72 && info.batteryStatus == BatteryStatus::DISCHARGING);
    input->values[1] = 1;
    health.UpdateHealthInfo(&info);
    assert(info.batteryStatus == BatteryStatus::CHARGING);
    using namespace aidl::android::hardware::vibrator;
    AvmVibrator v;
    assert(v.on(251, nullptr).error && duration == 0);
    assert(!v.on(250, nullptr).error && duration == 250);
    int32_t ms = 0;
    assert(!v.perform(Effect::TICK, EffectStrength::LIGHT, nullptr, &ms).error);
    assert(ms == 10 && duration == 10);
}
