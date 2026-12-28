#include "latest.h"
namespace aidl::android::hardware::vibrator {
class AvmVibrator final : public Vibrator {
  public:
    ndk::ScopedAStatus getCapabilities(int32_t* caps) override {
        *caps = 0;
        return ndk::ScopedAStatus::ok();
    }
    ndk::ScopedAStatus on(int32_t ms, const std::shared_ptr<IVibratorCallback>& cb) override {
        if (cb) return ndk::ScopedAStatus::fromExceptionCode(EX_UNSUPPORTED_OPERATION);
        if (ms < 1 || ms > 250) return ndk::ScopedAStatus::fromExceptionCode(EX_ILLEGAL_ARGUMENT);
        if (!avm::pulse(ms)) return ndk::ScopedAStatus::fromExceptionCode(EX_ILLEGAL_STATE);
        return ndk::ScopedAStatus::ok();
    }
    ndk::ScopedAStatus perform(Effect effect, EffectStrength strength,
                               const std::shared_ptr<IVibratorCallback>& cb, int32_t* duration) override {
        if (effect != Effect::CLICK && effect != Effect::TICK)
            return ndk::ScopedAStatus::fromExceptionCode(EX_UNSUPPORTED_OPERATION);
        if (strength != EffectStrength::LIGHT && strength != EffectStrength::MEDIUM &&
            strength != EffectStrength::STRONG)
            return ndk::ScopedAStatus::fromExceptionCode(EX_ILLEGAL_ARGUMENT);
        *duration = effect == Effect::CLICK ? 30 : 10;
        return on(*duration, cb);
    }
};
} // namespace aidl::android::hardware::vibrator
using aidl::android::hardware::vibrator::AvmVibrator;
