// Control interface of a slot APK (docs/avm/SLOTS.md §4). Every call is
// checked against the AVM app's uid; the service also requires the
// signature permission SLOT_CONTROL.
package org.androidvirtualmachine.slot;

interface ISlot {
    // Bumped on any incompatible change; AVM refuses a slot that differs.
    int protocolVersion();

    // Which slot this is (1..N).
    int slotNumber();

    // One line of the helper protocol (app/.../helper/HelperProtocol.kt),
    // answered with one reply line. Not wired to an engine yet.
    String helperCommand(String line);
}
