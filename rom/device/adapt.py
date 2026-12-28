#!/usr/bin/env python3
"""Adapt the Android 13 AIDL services in a dedicated AVM source checkout."""
from pathlib import Path
import sys

ADAPTERS = Path(__file__).parent / "adapters"


def apply(root):
    changes = {}

    def replace(file, before, after):
        text = changes[file] if file in changes else file.read_text()
        if text.count(before) != 1:
            raise ValueError(f"Unsupported AOSP source at {file}: expected one {before[:50]!r}")
        changes[file] = text.replace(before, after)

    def section(file, start, end, body):
        text = changes[file] if file in changes else file.read_text()
        a = text.index(start)
        b = text.index(end, a)
        replace(file, text[a:b], body)

    def adapter(name):
        return (ADAPTERS / (name + ".inc")).read_text()

    sensors, gnss, health, vibrator = [root / name / "aidl/default"
                                        for name in ("sensors", "gnss", "health", "vibrator")]
    link = '"libavm_guest_bridge",'
    # The service links the implementation archive. Include bridge objects
    # in that archive so every final consumer can resolve avm::latest.
    replace(sensors / "Android.bp", 'name: "libsensorsexampleimpl",',
            'name: "libsensorsexampleimpl",\n    whole_static_libs: [' + link + '],')
    headers = sensors / "include/sensors-impl"
    for unused in ("AmbientTempSensor", "PressureSensor", "RelativeHumiditySensor", "HingeAngleSensor"):
        replace(headers / "Sensors.h", f"        AddSensor<{unused}>();\n", "")
    replace(headers / "Sensor.h", "std::atomic_bool mStopThread;",
            "std::atomic_bool mStopThread{false};\n    int64_t mAvmLastEvent = -1;")
    file = sensors / "Sensor.cpp"
    replace(file, '#include "sensors-impl/Sensor.h"', '#include "sensors-impl/Sensor.h"\n#include "latest.h"')
    replace(file, "lock.release();", "lock.unlock();")
    replace(file, "mSamplingPeriodNs(0)", "mSamplingPeriodNs(100000000)")
    replace(file, "mIsEnabled = enable;", "mIsEnabled = enable;\n        mAvmLastEvent = -1;")
    replace(file, "mCallback->postEvents(readEvents(), isWakeUpSensor());",
            "auto batch = readEvents();\n                if (!batch.empty()) mCallback->postEvents(batch, isWakeUpSensor());")
    start = "std::vector<Event> Sensor::readEvents() {\n"
    section(file, start, "\n}", start + adapter("sensors"))

    replace(gnss / "Android.bp", 'static_libs: [', 'static_libs: [\n        ' + link)
    file = gnss / "Gnss.cpp"
    replace(file, '#include "Utils.h"', '#include "Utils.h"\n#include "latest.h"\n#include <utils/SystemClock.h>')
    replace(file, "constexpr int TTFF_MILLIS = 2200;", "")
    section(file, "    int capabilities =", "    auto status =",
            "    int capabilities = IGnssCallback::CAPABILITY_SCHEDULING;\n")
    replace(file, "Google, Cuttlefish, AIDL v2", "AVM virtual GNSS")
    section(file, "        this->reportSvStatus();\n        if", "\n    });", adapter("gnss"))
    for method in ("setLocationEnabled(true)", "setLocationEnabled(false)", "setLocationInterval(mMinIntervalMs)"):
        replace(file, f"    mGnssMeasurementInterface->{method};", "")
    for name in ("injectLocation", "injectBestLocation"):
        section(file, '    ALOGD("' + name + '. lat:', '    return ScopedAStatus::ok();', "    (void)location;\n")
    section(file, "    if (mGnssMeasurementInterface == nullptr)", "\n}",
            "    *iGnssMeasurement = nullptr;\n    return ScopedAStatus::fromExceptionCode(EX_UNSUPPORTED_OPERATION);")
    section(file, "    *iGnssBatching = SharedRefBase", "\n}",
            "    *iGnssBatching = nullptr;\n    return ScopedAStatus::fromExceptionCode(EX_UNSUPPORTED_OPERATION);")

    # The recovery variant shares main.cpp but must not link a vendor-only library.
    name = 'name: "android.hardware.health-service.example",'
    replace(health / "Android.bp", name, name + '\n    cflags: ["-DAVM_HEALTH"],\n    static_libs: [' + link + '],')
    file = health / "main.cpp"
    start = "int main(int argc, char** argv) {"
    replace(file, start, adapter("health") + "\n" + start)
    replace(file, "auto binder = ndk::SharedRefBase::make<Health>", """#ifdef AVM_HEALTH
    config->periodic_chores_interval_fast = 5;
    config->periodic_chores_interval_slow = 5;
#endif
    auto binder = ndk::SharedRefBase::make<GuestHealth>""")

    replace(vibrator / "Android.bp", '        "libvibratorexampleimpl",\n    ],\n    srcs: ["main.cpp"]',
            '        "libvibratorexampleimpl",\n        ' + link + '\n    ],\n    srcs: ["main.cpp"]')
    file = vibrator / "main.cpp"
    replace(file, "int main() {", adapter("vibrator") + "\nint main() {")
    replace(file, "auto vib = ndk::SharedRefBase::make<Vibrator>();",
            "auto vib = ndk::SharedRefBase::make<AvmVibrator>();")
    replace(file, "auto managedVib = ndk::SharedRefBase::make<Vibrator>();", "auto managedVib = vib;")

    for file, text in changes.items():
        file.write_text(text)
        print("Adapted", file.relative_to(root))


if __name__ == "__main__":
    apply(Path(sys.argv[1]))
