# AVM arm64 guest components

The ROM workflow installs device/avm after patching the Android 13 source tree.
The avm_arm64-userdebug target inherits the ARM64-only redroid product and
its board layout. The original redroid_arm64_only-userdebug target remains
available for comparison. Both still depend on experimental prebuilts.

The userdebug probe in `/vendor/bin/avm_hw_probe` listens for one record
for up to three seconds. Enable Simulated battery in the Slot settings
and open its display. Run the probe in the guest. It prints no readings
and never requests vibration. Exit 0 means a record passed validation,
1 means the socket is unavailable, and 2 means no valid record arrived.

Future HAL services can link `libavm_guest_bridge` and include `bridge.h`.
Use one reader per connection. Reconnect with backoff after a disconnect
or when the display resumes. See docs/avm/SLOTS.md for the wire format.
The library and probe do not register Android HALs.
