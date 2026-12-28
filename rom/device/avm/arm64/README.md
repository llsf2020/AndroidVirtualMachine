# AVM arm64 guest components

This is a product fragment for Android 13. Copy the directory into
`device/avm/arm64` under the AOSP tree and include the following in the
AVM product makefile when bringing up the device.

```make
$(call inherit-product, device/avm/arm64/avm.mk)
```

The userdebug probe in `/vendor/bin/avm_hw_probe` listens for one record
for up to three seconds. Enable Simulated battery in the Slot settings
and open its display. Run the probe in the guest. It prints no readings
and never requests vibration. Exit 0 means a record passed validation,
1 means the socket is unavailable, and 2 means no valid record arrived.

Future HAL services can link `libavm_guest_bridge` and include `bridge.h`.
Use one reader per connection. Reconnect with backoff after a disconnect
or when the display resumes. See docs/avm/SLOTS.md for the wire format.
The library and probe do not register Android HALs. The redroid feasibility
target remains separate from this in-development device tree.
