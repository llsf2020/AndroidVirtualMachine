#ifdef AVM_HEALTH
#include "latest.h"
namespace aidl::android::hardware::health {
class AvmHealth final : public Health {
  public:
    using Health::Health;

    ndk::ScopedAStatus getCapacity(int32_t* out) override {
        HealthInfo info{};
        UpdateHealthInfo(&info);
        *out = info.batteryLevel;
        return ndk::ScopedAStatus::ok();
    }

    ndk::ScopedAStatus getChargeStatus(BatteryStatus* out) override {
        HealthInfo info{};
        UpdateHealthInfo(&info);
        *out = info.batteryStatus;
        return ndk::ScopedAStatus::ok();
    }

  protected:
    void UpdateHealthInfo(HealthInfo* info) override {
        // A disconnected guest uses a fixed virtual supply. Never fall
        // through to the host's power_supply readings.
        auto battery = avm::latest(avm::Channel::Battery);
        const int level = battery ? static_cast<int>(battery->values[0]) : 100;
        const bool online = !battery || battery->values[1] == 1;
        *info = HealthInfo{};
        info->batteryPresent = true;
        info->batteryHealth = BatteryHealth::GOOD;
        info->batteryLevel = level;
        info->chargerAcOnline = online;
        info->batteryStatus = !online ? BatteryStatus::DISCHARGING :
                (level == 100 ? BatteryStatus::FULL : BatteryStatus::CHARGING);
        info->batteryCapacityLevel = BatteryCapacityLevel::UNSUPPORTED;
        info->batteryTechnology = "Li-ion";
        info->batteryVoltageMillivolts = 3900;
        info->batteryTemperatureTenthsCelsius = 250;
        info->batteryChargeTimeToFullNowSeconds = -1;
    }
};
} // namespace aidl::android::hardware::health
using GuestHealth = aidl::android::hardware::health::AvmHealth;
#else
using GuestHealth = Health;
#endif
