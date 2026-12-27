// Control interface of a slot APK (docs/avm/SLOTS.md §4). Every call is
// checked against the AVM app's uid; the service also requires the
// signature permission SLOT_CONTROL.
//
// This file exists twice, in slot/ and app/ (same path); CI fails when the
// copies differ (scripts/ci/check-slot-aidl.sh).
package org.androidvirtualmachine.slot;

interface ISlot {
    // Bumped on any incompatible change; AVM refuses a slot that differs.
    const int PROTOCOL_VERSION = 5;
    int protocolVersion();

    // Which slot this is (1..N).
    int slotNumber();

    // Starts the rootless engine (libvine_helper.so --rootless) in this
    // slot's process and returns its stdin, stdout and stderr as pipe ends,
    // in that order. AVM speaks the helper protocol over them unchanged
    // (app/.../helper/HelperClient.kt). Fails if an engine is running.
    ParcelFileDescriptor[] startEngine();

    // The engine's exit code, or ENGINE_RUNNING while it runs.
    int engineExitCode();

    // Blocks up to timeoutMs; true once the engine has exited.
    boolean waitEngine(long timeoutMs);

    // Kills the engine (and with it every guest process).
    void stopEngine();

    // The instance's vinefb opened read-write by the slot, or null if the
    // guest has not made one yet. AVM maps it (VineRuntime.openDisplayFd).
    ParcelFileDescriptor openDisplay(String instanceId);

    // v3. AVM streams verified rootless payloads into the returned descriptors
    // (manifest, system, optional vendor). Only publish after all writes finish.
    ParcelFileDescriptor[] beginImport(String instanceId, boolean vendor, IBinder owner);
    void finishImport(IBinder owner, boolean commit);

    String instancePath(String instanceId);
    void wipe(String instanceId);

    const int ENGINE_RUNNING = -1000;
}
