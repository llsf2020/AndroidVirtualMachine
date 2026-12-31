# Progress

Status per phase (phases are defined in [DESIGN §9](DESIGN.md#9-roadmap)).
Update this file in the same commit as the work it describes.

## Current handoff · 2026-12-31 UTC (x86_64 System continuation)

- **Run 52803790165** (same commit `ecf38ed`, j2, previous Ninja and C/C++ cache hits): prepare started 23:04 UTC on Dec 30; System failed 03:39 UTC on Dec 31. Last logged step 67,294/74,330 (90.5%); Docker reported `oom=true` and Ninja was killed. At 03:39:04 the build cgroup used ~12.49 GB, peaked at ~13.27 GB, used ~3.72 GB swap; host MemAvailable ~12,043 MiB and swap free ~16,749 MiB. This indicates the cgroup ceiling/short peak, not proven host-wide swap exhaustion.
- Failure checkpoint save reproduced locally: restore moved `out` away but left `state.json` and the checkpoint root; a subsequent save hit FileExistsError. The scoped correction consumes only a verified checkpoint after a successful restore; unexpected root entries are rejected before moving files. Mac and Linux replay the save→restore→save regression, including wrong identity and unexpected-entry rejection.
- Local workflow correction (not yet dispatched): x86_64 System retains 2 GiB host reserve instead of 3.25 GiB, preserving the previous Soong graph-generation GC target. Next build recommended j1; other targets unchanged. Mac and Linux ROM monitor tests and YAML parsing passed. Real next-run OOM behavior is still unverified.
- **Offline Vendor continuation**: optional `offline_vendor_source` (verified local metadata: build number, epoch, product, source revision digest) runs only System for that identity, verifies the actual synced source digest, requires a trusted ancestral main-run identity and refuses simultaneous remote partition reuse. Automatic packaging is disabled in this mode. After System succeeds, verify both images and their exact matching source records before local assembly. This avoids depending on an expiring Vendor artifact or exposing a public Release. Invalid descriptors, conflicting inputs, and the workflow package exclusion were tested locally.
- Source identity protections are unchanged: Ninja checkpoints are same-commit only. A new workflow commit cannot automatically consume the earlier full Ninja checkpoint; the C/C++ compiler cache remains reusable by the existing prefix. Early System checkpoint `early-system-52803790165-1` exists; final checkpoint was not saved. Vendor `partition-vendor-52483208742` verified available at 07:27 UTC, expires 09:54:04 UTC Dec 31; retrieved through the authorized Linux proxy and cached locally in the private, gitignored `.sync/rom-vendor-52483208742` directory (233 MiB image, source manifest and SHA256 verified on both Linux and Mac). This is not a GitHub Actions artifact after expiry and must not be represented as an automatically reusable remote input. No full ROM produced, release published or new run dispatched.

## Phase 0 · Fork, audit, CI, docs

- [x] Survey open-source projects (twoyi, Wayondroid, NestBox, VMOS open ROM,
      VirtualApp family, redroid, Waydroid). Result: DESIGN §2.
- [x] Import Wayondroid with full history (159 upstream commits).
- [x] Audit for hidden payloads:
  - deps pinned by commit SHA and sha256: OK
  - no prebuilt binaries in git apart from the Gradle wrapper: OK
  - app permissions: storage, network, notifications, foreground service: OK
  - **found**: the app fetched a ROM catalogue from a third-party domain
    without being asked → disabled (D-006)
- [x] GitHub Actions: debug APK, unit tests + ktlint, native test suites.
- [x] Design, decisions and progress docs.
- [x] First green CI run (2026-12-17, run 50007423898, commit d9ee08e):
      debug APK, unit tests + ktlint, all 6 native suites. The first run
      needed two fixes: tawcroot host tests need gcc 14 (`-std=c23`); two
      upstream ktlint violations. Debug APK builds in ~4 min.

**Phase 0 done.**

## Phase 1 · Boot on test devices, rebrand

- [x] Fix whatever the first CI runs surface.
- [x] Minimum host Android 9 (D-008).
- [x] Rebrand: application id / packages → `org.androidvirtualmachine`,
      app name "AVM" (D-009).
- [ ] New app icon.
- [ ] Boot Waydroid LineageOS 20 (`waydroid_arm64_only`) on at least one
      test device; record device, host Android version, result.
- [x] AVM Android 13 arm64 full build imported on the Android 14 x86_64
      emulator. Slot 1 unpacked both images and started display and audio.
      The loader rejected AArch64 init with exit 63. Rootless compatibility
      now checks the primary host ABI even when Android advertises translated
      app ABIs. Guest boot and HAL registration still need a matching
      native host.
- [ ] Add native x86_64 Android 13 ROM for the existing emulator. Local
      implementation adds the upstream x86_64-only board, shared HALs,
      the same split partition workflow, target-checked packaging and an
      architecture-aware Lite workflow. Keep the verified ARM64 full and Lite
      artifacts unchanged. Local fixture, device, reuse and checksum tests
      passed on Mac and/or Linux; remote AOSP compilation, actual import,
      boot and HAL registration remain unverified.
- [x] CI check that fails on analytics/telemetry/ads/push dependencies
      (`scripts/ci/check-no-telemetry.sh`).

## ROM build feasibility (D-010)

- [x] Spike workflow `rom-spike.yml`: free-runner disk, AOSP 13 + redroid
      source size, build progress within one job.
- [x] Run 1 (50018347785): runner root disk 145 GB (89 GB free; 127 GB
      after removing preinstalled tools; no separate `/mnt`), 4 vCPU,
      15 GB RAM. Pooled ext4 volume 120 GB (104 GB after a 16 GB swapfile).
      **Sync ran out of space** (git objects + checkout at the same time,
      failing on chromium-webview's LFS prebuilts); no build.
- [x] Run 2 (50024676266): btrfs volume 109 GB (12 GB swap LV apart).
      Failed before syncing anything: `repo list` shows only checked-out
      projects, so the batch list was empty. Fixed with `repo list -a`.
- [x] Run 3 (50108774055): runner lost contact after 1h03m. GitHub
      returned an empty log archive. Last stage and cause unknown.
- [x] Added minute-by-minute resource samples and five-minute log uploads.
      Run 52083262157 reached AOSP sync and published the first snapshot.
- [x] Run 52083262157 lost contact during Soong startup. The last sample
      showed 73 GiB free on the build volume and no recorded OOM kills.
- [x] Run 52127127518 confirmed a container OOM generating build.ninja.
      Apply GC settings inside Blueprint's clean environment and increase swap.
- [x] Run 52151247689 passed Soong and reached 63,041 of 98,830 Ninja
      actions with one job. The time budget expired with 56 GiB free,
      the container still running and no OOM. Keep the Soong settings
      while increasing parallelism for the main build.
- [ ] Design the multi-job pipeline from the numbers.
- [x] Audit `device_redroid-prebuilts` ([AUDIT §2](AUDIT.md)): Mesa, libdrm,
      libva, VNC, encoders, built by redroid; spike-only, replaced by
      source-built AVM components before shipping.

## Phase 2 · Isolation (D-011), device profiles

- [ ] Soft DAC emulation in tawcroot (`--dac`, needs `--owners`; off by
      default until a device boot confirms the rootfs owners are right):
  - [x] step 1: open/openat (leaf r/w, O_CREAT parent w+x, search on every
        directory component) and faccessat/access (real ids);
        `tests/integration/test_dac.c`
  - [x] step 2: mkdir/mknod/symlink (parent w+x; EEXIST first),
        unlink/rmdir (parent w+x, sticky bit → EPERM), rename (both ends),
        truncate (w), chmod (owner only). opendir is covered by step 1
        (open O_DIRECTORY needs r).
  - [x] step 2b: execve/execveat by path (x, search on the way), link
        (new name), utimensat (owner, or w for "now"; both-OMIT untouched)
  - [x] Check execveat by fd, cross-parent directory moves (including
        exchange), and protected hardlink sources by path and fd.
  - [ ] step 3: turn on in the app's rootless engine after a device boot
- [x] Slot APK design: process model, IPC, instance ↔ slot assignment
      ([SLOTS.md](SLOTS.md)).
- [x] Slot APK implementation ([SLOTS.md §7](SLOTS.md#7-implementation-order)):
  - [x] step 1: `slot/` module (flavors slot1…slot4), `SlotService` with
        `ISlot` AIDL, signature permission `SLOT_CONTROL` (declared by the
        app and every slot), caller-uid check; CI builds slot1.
  - [x] step 2: `VineRuntime.openDisplayFd/reopenDisplayFd` (vinefb mapped
        from a binder-passed fd; GPU zero-copy off for slots until the GPU
        socket is passed too); `ISlot` v2 (`startEngine` hands out the
        engine's stdin/stdout/stderr pipes, `engineExitCode`, `waitEngine`,
        `stopEngine`, `openDisplay`); `SlotProcess` wraps them as a
        `Process` so `HelperClient` runs unchanged; CI keeps the two
        `ISlot.aidl` copies identical
  - [x] step 3: ROM import, start/stop/display/input wired (device validation pending)
    - [x] Slot engine packaging and APK content check, ISlot v3 staged
          import and controller-side ROM writer
    - [x] Bind verified slots and persist assignment during instance creation
    - [x] Route engine lifecycle, display and input to the assigned slot
  - [x] step 4: scope events and app queries to each slot, resume or boot
        on shortcut taps, and save/list/restore/delete offline snapshots.
        Live launcher and device validation pending.
  - [x] step 5: per-slot sensor, location, battery and vibration forwarding
        over the v5 helper pipes and guest socket. Guest HALs and physical
        device verification are pending.
- [ ] Device profiles (DESIGN §4).
  - [x] Per-slot AVM display and model presets. Adaptive retains the
        existing resolution preference and ROM identity. Fixed profiles
        apply at next boot and never change hardware-sharing permissions.
  - [ ] Verify the properties on a booted guest and align the device
        tree, build properties and available HALs with the selected model.

## Phase 3 and later

- [x] Exercise the Slot packer and Actions uploader using raw and sparse
      test partitions. Real ROM import and boot remain unverified.
- [x] Initial device/avm/arm64 product fragment and guest bridge client
      with host tests against the Slot helper.
- [x] Wire the avm_arm64-userdebug target, board layout and install step.
- [x] Adapt Android 13 sensor, GNSS, health and vibrator AIDL services
      to the bridge. Exercise the adapters with host test doubles.
- [ ] Verify the complete AVM image build, service registration, first boot
      and host callbacks on Android. Replace redroid prebuilts before release.
