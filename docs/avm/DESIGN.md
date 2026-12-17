# AndroidVirtualMachine: design

A second, complete Android running inside an ordinary app on a stock,
unrooted phone, in the spirit of VMOS, but built entirely from source that
anyone can read and rebuild.

This project is a fork of [Wayondroid](https://github.com/yoro1836/wayondroid)
(GPL-3.0). Its rootless engine (tawcroot + binderd) is the foundation; this
document describes where we take it. Upstream's own design notes stay in
[`docs/rootless.md`](../rootless.md), [`docs/rootless-boot.md`](../rootless-boot.md)
and [`docs/tawcroot/`](../tawcroot/README.md).

## 1. Goals

| # | Goal | What it means in practice |
|---|------|---------------------------|
| G1 | **Behaves like a real phone** | The guest has the hardware a phone has (sensors, camera, location, telephony, Wi-Fi, battery), a coherent device identity, and an environment whose `/proc`, properties and HAL behaviour match a real device closely enough that ordinary apps run without crashing or refusing to start. |
| G2 | **Stock Android (AOSP) inside** | The guest is AOSP built from source, not a vendor ROM and not a prebuilt image. Guest versions: Android 13 first, then 14 and 15. |
| G3 | **Isolation** | The guest cannot reach the host's data (hard boundary). Instances and the apps inside one guest are isolated as far as a rootless design allows; see §5 for which boundaries are hard and which are best-effort. |
| G4 | **Nothing hidden** | No telemetry, no analytics, no remote config, no closed binaries, in the app or in the ROM. Every artefact is built in public CI from pinned sources. |

### Non-goals

- Defeating a particular app's anti-fraud, anti-cheat, payment-risk or
  device-fingerprint checks. G1 is about compatibility (apps work), not about
  evading detection that platforms use to stop abuse.
- Passing hardware-backed attestation (Play Integrity "strong"/"device").
  No rootless container can, and we do not try to fake it.
- 32-bit guest apps in the first phases (see [§7](#7-known-constraints)).

## 2. Architecture

Three layers. Only the bottom of the host is the real kernel; everything a
guest process sees is either the real kernel or something tawcroot/binderd
emulates in userspace.

```
┌────────────────────────── Host phone (stock, unrooted) ──────────────────────────┐
│                                                                                   │
│  AVM app (app uid)                                                                │
│  ├─ UI: instances, ROM import, settings                    [host app layer]       │
│  ├─ Instance manager (one process tree per instance)                              │
│  ├─ Hardware bridge: sensors / location / camera / battery / network state        │
│  │      └─ permission-gated, user-approved per instance                           │
│  ├─ Display: vine_wl Wayland server → app Surface (zero-copy on Android 10+)      │
│  ├─ Audio: vine_pulse (PulseAudio protocol) → AAudio                              │
│  └─ GPU: gfxstream host renderer (kumquat) on the phone's Vulkan/GLES             │
│                                                                                   │
│  Engine                                                    [engine layer]         │
│  ├─ binderd: userspace binder / hwbinder / vndbinder                              │
│  └─ tawcroot: seccomp + SIGSYS syscall translation, path binds, owner emulation   │
│        └─ guest: init → servicemanager, surfaceflinger, zygote64 → system_server  │
│                                                                                   │
│  Guest ROM (AOSP from source)                              [guest layer]          │
│  ├─ frameworks: unmodified where possible                                         │
│  ├─ container patches (derived from redroid's AOSP patch set)                     │
│  └─ AVM device tree: device/avm/<arch>                                            │
│       ├─ HWC → Wayland (as Waydroid's hwcomposer)                                 │
│       ├─ virtual HALs fed by the hardware bridge (§3)                             │
│       └─ device identity: build props of a real device profile (§4)              │
└───────────────────────────────────────────────────────────────────────────────────┘
```

### Why this base

| Option | Verdict |
|---|---|
| twoyi | Engine (`libloader.so`) and ROM are closed binaries; discontinued in 2023. Fails G2 and G4. |
| VMOS open ROM (`open-vmos-aosp_5.1`) | Only the ROM half, Android 5.1, engine closed. Reference only. |
| VirtualApp / BlackBox family | App-level sandboxes, not a full Android. Fails G1/G2. |
| QEMU full-system | Far too slow on a phone. |
| AVF / pKVM | Real VMs, but only on a few devices. Possible future backend. |
| **Wayondroid** | Fully open rootless engine, already boots Android 13 (LineageOS 20) to a usable home screen. **Chosen.** |

## 3. Virtual hardware (G1)

Every HAL the guest needs is implemented in the AVM device tree and talks to
the host app's hardware bridge over a socket in the instance's `run/`
directory. Each source can be *passthrough* (real host data) or *synthetic*
(configured values), per instance.

| Guest HAL | Source on the host | Phase |
|---|---|---|
| Composer (display) | vine_wl → Surface | Done upstream |
| Audio | vine_pulse → AAudio | Done upstream |
| Graphics | gfxstream | Experimental upstream |
| Sensors (accel, gyro, mag, light, proximity, …) | `SensorManager` | 3 |
| GNSS / location | `LocationManager` | 3 |
| Battery / health | `BatteryManager` broadcasts | 3 |
| Camera | Camera2 frames → guest camera HAL | 4 |
| Radio (RIL) | synthetic: SIM, carrier, signal; data via the host network | 4 |
| Wi-Fi state | synthetic STA state backed by the host connection | 4 |
| Bluetooth | not planned before phase 5 | 5 |
| Vibrator, lights | host `Vibrator` | 3 |

## 4. Device identity and environment consistency (G1)

- **Device profiles**: a profile is a set of `ro.product.*`, `ro.build.*`,
  screen geometry/density and HAL capabilities taken from one real device
  model, applied consistently (a profile never mixes models). The guest no
  longer reports itself as `waydroid`.
- **Coherent environment**: values that apps read through public APIs
  (`Build`, `/proc/cpuinfo`, `/proc/meminfo`, display metrics, sensor list)
  agree with each other and with the profile.
- Out of scope: hiding the container from code that looks for it
  specifically (see Non-goals).

## 5. Security model (G3)

**Ground truth.** tawcroot is not a sandbox (upstream:
[overview § "What it explicitly is not"](../tawcroot/overview.md)). Its
SIGSYS handler runs in the same address space as guest code, the seccomp
filter lets tawcroot's own syscall stub through by instruction pointer
(findable via `/proc/self/maps`), and the owner table is mapped writable
into every guest process. Anything enforced in tawcroot can therefore be
bypassed by guest **native code**. The only hard boundaries are the ones the
host kernel and SELinux draw around a host uid.

| Boundary | Strength | Mechanism | Plan |
|---|---|---|---|
| Guest → host system and other host apps | **Hard** | Host kernel + `untrusted_app` SELinux around AVM's uid | Keep. Hardware bridge exposes only what the user enabled for that instance. |
| Guest → AVM's own host-side data | Soft | Same uid | Keep host-side secrets out of guest-reachable paths. |
| Instance ↔ instance | Soft today | Separate directories, same uid | Hard option: run instances in separate host uids (§5.1). |
| App ↔ app inside one guest | **None today**: every guest file belongs to one kernel uid ([upstream risk list](../rootless.md)) | — | Soft: DAC emulation from the owner store, enough for well-behaved apps and real-phone behaviour, not for native-code attackers. Hard: impossible without root or a VM (§5.1). |
| Guest root | Emulated | `su` in the guest | Off by default; per-instance toggle. |

### 5.1 Options for hard isolation

| Option | Isolates | Cost |
|---|---|---|
| Slot APKs: extra small APKs ("AVM slot 1…N"), each its own uid; an instance runs inside a slot's process ([SLOTS.md](SLOTS.md)) | Instance ↔ instance | User installs one APK per concurrent instance; IPC between main app and slots |
| Android `isolatedProcess` | — | Not viable: the `isolated_app` domain cannot open files or sockets a guest needs |
| Unprivileged user namespaces | — | Not available: blocked for `untrusted_app` |
| AVF / pKVM backend (real VM) | Everything, including app ↔ app | Only on devices that expose AVF to apps; separate engine |

## 6. Nothing hidden (G4)

- No analytics, crash-reporting, ads or remote-config SDKs. A CI check will
  fail the build if one appears in the dependency graph.
- **No network calls the user did not ask for.** The upstream app fetched a
  ROM catalogue from a third-party domain on its own; this is disabled
  (`ROM_MANIFEST_URL` is empty unless a build sets it).
- No prebuilt binaries in git. Third-party sources are pinned by full commit
  SHA (`deps/deps.list`) or sha256 (tarballs); CI actions are pinned by SHA.
- The ROM is built from AOSP source with our manifests, in public CI, once the
  ROM build is set up. Until then, phase-1 testing uses Waydroid's official
  LineageOS images, which are open source but built by a third party; they are
  a stopgap, never something we ship.
- Google apps are never bundled; users may add them.
- Later: reproducible builds, so anyone can verify a release matches the source.

## 7. Known constraints

From upstream's own risk list, verified against the source:

- **64-bit only**: tawcroot has no AArch32, so 32-bit guest apps do not run.
- **Phantom process killer** (Android 12+): the host kills app child processes
  beyond 32; a booted guest runs 60+. The user has to disable it once
  (Wireless debugging pairing from inside the app, as NestBox does).
- **16 KB page kernels**: 4 KB-aligned guest ELFs do not load. Needs a 16 KB
  aligned guest build.
- **Networking / FUSE**: no netns and no `/dev/fuse` without root; expected to
  need ROM patches.
- **Binder cost**: every call is a SIGSYS + socket round trip; patching
  libbinder in our ROM to talk to binderd directly is the fallback.
- **Memory**: ~1.5–2 GB per Android 13 instance.

## 8. Build and CI

- Everything compiles in GitHub Actions (`.github/workflows/build.yml`); no
  local builds.
- APK + tawcroot/binderd (NDK): GitHub-hosted runners.
- AOSP ROM: needs ~300 GB disk and 32 GB+ RAM, beyond hosted runners.
  Deferred (see DECISIONS D-004); options are a self-hosted runner or larger
  paid runners.

## 9. Roadmap

| Phase | Content |
|---|---|
| 0 | Fork, audit, CI, docs. |
| 1 | Green CI; boot Waydroid's LineageOS 20 image with the rootless engine on test devices; rebrand the app (package name, UI). |
| 2 | Soft app isolation (DAC emulation) and the chosen hard-isolation option (§5.1); device profiles (§4). |
| 3 | AVM device tree on AOSP 13 with sensors, GNSS, battery, vibrator; own ROM build pipeline. |
| 4 | Camera, radio, Wi-Fi HALs; AOSP 14 and 15 guests. |
| 5 | Performance (direct libbinder→binderd), 16 KB pages, reproducible builds. |
