# Slot APKs: hard isolation between instances (D-011)

Status: steps 1–5 implemented. Device boot and interaction tests are pending.

## 1. Problem

Today every instance runs under AVM's single uid: the app starts
`libvine_helper.so --rootless` with `ProcessBuilder`, the helper and every
guest process it boots share that uid, and all instances live under the
app's `filesDir/instances/`. tawcroot is not a sandbox (DESIGN §5), so a
guest app with native code in instance A can read instance B's files.

The host kernel only separates **uids**. A rootless app cannot create uids,
but every installed APK gets its own. A *slot APK* is a small companion
package whose only job is to run one instance's engine under its own uid.

## 2. Process model

```
 AVM app (uid A)                                 Slot APK n (uid Sn)
 ┌───────────────────────────────┐               ┌─────────────────────────────────┐
 │ UI, instance list, ROM store   │  bindService  │ SlotService (foreground)        │
 │ Hardware bridge (camera, GPS,  │──────────────▶│  ├─ AIDL ISlot (signature-      │
 │   sensors: permissions live    │    AIDL       │  │   protected, caller = uid A)  │
 │   here, never in a slot)       │◀──────────────│  └─ ProcessBuilder:             │
 │ DisplayBridge (draws frames)   │  fds: display,│      libvine_helper.so --rootless│
 │                                │  events       │        ├─ binderd, vine_wl, …   │
 │                                │               │        └─ tawcroot → guest      │
 └───────────────────────────────┘               │ filesDir/instances/<id>/         │
                                                  │   rootfs, data, run (uid Sn only)│
                                                  └─────────────────────────────────┘
```

- One slot hosts **one instance** at a time; its data stays in the slot's
  private dir for the instance's lifetime. Assignment instance ↔ slot is
  fixed at creation and encoded in the Room primary key as `sN_` followed
  by 32 hexadecimal UUID digits. Standard instances keep their UUIDs.
  The slot returns the private path for its helper. AVM only opens the
  framebuffer via Binder and requests deletion through the same service.
- Instances without a slot keep running in-process (today's model, soft
  isolation only). The UI marks which instances are isolated.

## 3. Slot APK contents

- One Gradle module `slot/`, product flavors `slot1` … `slotN` that differ
  only in `applicationId` (`org.androidvirtualmachine.slot1`, …) and label.
- Same signing key as AVM (required for the signature permission below).
- Declares **no dangerous permissions**. It needs only `INTERNET` (guest
  networking runs in its process), `FOREGROUND_SERVICE`,
  `FOREGROUND_SERVICE_SPECIAL_USE` and `POST_NOTIFICATIONS`. Camera,
  location etc. stay in AVM and are forwarded.
- Engine binaries: the slot ships its own copy of `libtawcroot.so`,
  `libbinderd.so`, `libvine_helper.so` and the other rootless tools. Executing another
  package's native libs is not something to rely on across vendors and
  SELinux policies. Cost: ~APK size × N; the slot module reuses the app's
  native build outputs, so there is one source of truth.

## 4. IPC: `ISlot` (AIDL)

Protected by `<permission android:name="org.androidvirtualmachine.permission.SLOT_CONTROL" android:protectionLevel="signature"/>`
declared by every slot; the service is `exported` only with that
permission, and every call also checks `Binder.getCallingUid()` against
AVM's uid (from `PackageManager`).

| Call | Purpose |
|---|---|
| `helperCommand(String line): String` | Pass-through of today's helper protocol (`helper/HelperProtocol.kt`): start, stop, pause, list apps, snapshots, … |
| `events(ISlotEvents cb)` | Helper events (boot progress, state changes) pushed back to AVM |
| `openDisplay(): ParcelFileDescriptor` | The instance's `vinefb` opened read-write by the slot; AVM mmaps the fd instead of opening a path |
| `input(byte[] packed)` | Touch / key / text, batched (today's `sendTouch`/`sendKey`/`sendText`) |
| `beginImport` / `finishImport` | AVM writes the images to slot-owned staging files and commits the instance |
| `hardware` over the engine pipes | Sensor, location and battery samples to the guest and bounded vibration requests back |
| `wipe()` | Delete the instance's data in the slot |

Display zero-copy (AHardwareBuffer over a socket) comes later; the first
version passes the existing shared-memory framebuffer as an fd. Until the
GPU server's socket is passed as well, slot instances run with GPU
acceleration off (the presenter finds its socket by the vinefb path).

Since ISlot v2, `startEngine()` returns the engine's stdin, stdout and
stderr as pipe ends; the app wraps them in `SlotProcess`, a `Process`, so
the existing `HelperClient` and helper protocol run over them unchanged.

ISlot v3 adds `beginImport` and `finishImport`. The app opens the ROM once
and writes the manifest, system and optional vendor image to slot-owned
descriptors. The app checks supplied SHA-256 digests before commit. The
slot renames its staging directory into place on commit and discards it
on abort or controller death. A running engine or occupied slot rejects
new imports. Only rootless ROMs are supported in slots.

ISlot v5 requires matching app and slot APKs. The controller routes events,
app queries and launches over each slot's helper pipes. App lists are cached
per instance. Pinned shortcuts include the slot number in their label and
identify the instance and package independently. Rootless guests currently
provide package names and use the launcher fallback icon.

### Offline snapshots

Boot a slot at least once. Stop it before creating, restoring or deleting a
snapshot. The controller binds the slot helper without booting the guest.
The helper copies the extracted root filesystem, data and ROM stamp into
private storage. It remaps ownership by inode on both copy passes. Session
sockets and running processes are excluded. Allow space for an extra full
copy during restore. A directory exchange publishes the restored tree, so
a filesystem without atomic exchange support will reject the operation.
Restoring clears the app list cache but keeps pinned shortcuts.

## 5. What stays the same

The guest boot still uses tawcroot and binderd: they run
exactly as today, just in another package's process and directory. The
changes are in the Kotlin app (`VineVMManager` gains a slot-backed
`HelperClient` transport), in `VineRuntime.openDisplay` (fd instead of
path), and the new `slot/` module.

## 6. Limits

- **Phantom process killer is system-wide**: Android 12+ caps phantom
  processes at 32 across *all* apps, so slots do not raise the budget; the
  user still has to disable the monitor (as for one instance).
- Memory: each slot is a separate process tree; same per-instance cost as
  today (~1.5–2 GB for Android 13).
- The user installs one slot APK per concurrently isolated instance.
- Slots isolate instances from each other and from AVM's own data. They do
  not isolate apps *inside* one guest from each other (DESIGN §5).

## 7. Implementation order

1. `slot/` module + flavor, `SlotService`, signature permission, caller-uid
   check; CI builds `slot1` alongside the app.
2. `VineRuntime.openDisplay(fd)`; `HelperClient` transport abstraction
   (process pipe vs. `ISlot`).
3. ROM import into a slot; start/stop/display/input end to end.
4. Events, snapshots, app list, shortcuts through the slot.
5. Hardware-bridge forwarding to the guest socket.

## 8. Hardware socket (ISlot v5)

Select Off, Simulated or Host for each source in the slot details. All
default to Off. Simulation uses a stationary device, zero coordinates and
80% unplugged battery. Vibration supports only Off and Host. The app
requests location permission only when Host location is selected. Coarse
permission uses the network provider. Missing permission or hardware
produces no samples. Only a resumed, running slot display forwards data.
Stopping, pausing or leaving it closes clients and drops the sample cache.

The controller sends `hardware <id> open` (or `open-vibration`), samples
and `close` as separate helper requests through the existing engine pipes.
The guest connects to `/run/user/1000/avm-hw` using Unix SOCK_SEQPACKET.
Up to eight same-UID clients receive the latest record for each enabled
channel on connect, then updates. Reconnect after EOF. Slow readers are
disconnected. Each packet contains one ASCII line without a newline.

- `v1 accel|gyro|mag <ns> <x> <y> <z>` uses Android sensor axes and units.
- `v1 light|proximity <ns> <value>` uses lux or cm.
- `v1 location <ns> <latitude> <longitude> <accuracy_m>` uses degrees.
- `v1 battery <ns> <percent> <plugged>` uses 0 or 1 for plugged.
- Timestamps are host elapsed realtime in nanoseconds. The only guest
  request is `v1 vibrate <ms>` (1–250 ms, at most once per second).
  Invalid requests disconnect that client.

The native integration test acts as the guest reader. Registering Android
HAL services in the AOSP device tree remains phase 3 work. This socket
shares data with the entire selected guest, without per-guest-app filtering.
