# AVM native guest components

The ROM workflow installs device/avm after patching the Android 13 source tree.
The avm_arm64-userdebug target inherits the ARM64-only redroid product and
its board layout. The original redroid_arm64_only-userdebug target remains
available for comparison. The avm_x86_64-userdebug product inherits the
x86_64-only redroid product and board layout while sharing the architecture-neutral
AVM fragment and bridge implementation in this directory. The historical
directory name is retained so the existing ARM64 source paths remain stable.
These products still depend on experimental prebuilts.

The userdebug probe in `/vendor/bin/avm_hw_probe` listens for one record
for up to three seconds. Enable Simulated battery in the Slot settings
and open its display. Run the probe in the guest. It prints no readings
and never requests vibration. Exit 0 means a record passed validation,
1 means the socket is unavailable, and 2 means no valid record arrived.

The AVM workflow runs rom/device/adapt.py on a fresh hardware/interfaces
checkout. The adapters target android-13.0.0_r83 and reuse the AOSP AIDL
service entry points, VINTF fragments and init files. A source mismatch
stops the build before compilation. The original redroid job skips this step.

- Sensors publish accelerometer, gyroscope, magnetic field, light and
  proximity records. A missing record produces no event.
- GNSS delivers latitude, longitude and horizontal accuracy, ignoring
  duplicate fixes and fixes older than 30 seconds. No raw measurements
  or location batching are provided.
- Health uses the forwarded level and external power flag. Without a
  sample the virtual battery is full and connected.
- Vibration forwards pulses from 1 to 250 ms plus click and tick effects.
  The one-shot protocol cannot interrupt a pulse already sent.

The host tests exercise the adapter bodies using test doubles. Verify the
real service registrations on a booted image with service list, then check
dumpsys sensorservice, dumpsys location and dumpsys battery while toggling
the Slot sources. Keep real data sharing disabled for initial testing.
