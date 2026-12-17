# Decision log

Newest last. Each entry: date, decision, why, consequences.

## D-001 · 2026-12-17 · Fork Wayondroid with its full history

- **Decision**: the repository starts from Wayondroid's full git history
  (`upstream` remote = `https://github.com/yoro1836/wayondroid`); our work is
  committed on top.
- **Why**: it is the only open, working rootless "Android in an app" engine
  (see DESIGN §2). Keeping history preserves authorship and lets us merge
  upstream fixes.
- **Consequences**: the project is GPL-3.0 (D-002). Upstream files
  (`.gitlab-ci.yml`, `.gitlab/`) stay to keep merges clean.

## D-002 · 2026-12-17 · GPL-3.0, public repository

- **Decision**: license GPL-3.0 (inherited); repository is public.
- **Why**: required to reuse Wayondroid's code; being public is also the
  strongest evidence for goal G4 (nothing hidden).

## D-003 · 2026-12-17 · Guest is AOSP; Android 13, then 14 and 15

- **Decision**: the guest is AOSP built from source plus our container patches
  and device tree. Android 13 first (the version the engine already boots),
  then 14 and 15.
- **Why**: goal G2. Vendor ROMs and Google factory images cannot run without
  their hardware; AOSP can, given a device layer.

## D-004 · 2026-12-17 · No ROM build yet

- **Decision**: CI builds only the app and the engine for now. Phase-1 testing
  uses Waydroid's official LineageOS 20 images.
- **Why**: an AOSP build needs ~300 GB disk and 32 GB+ RAM, beyond GitHub's
  hosted runners. Choosing between a self-hosted runner and paid larger
  runners is postponed.
- **Consequences**: third-party images are test-only and never shipped (G4).

## D-005 · 2026-12-17 · Pin every third-party input

- **Decision**: GitHub Actions are referenced by full commit SHA; deps by
  commit SHA (`deps/deps.list`) or sha256 (tarballs).
- **Why**: goal G4; a moved tag cannot change what we build.

## D-006 · 2026-12-17 · No remote ROM catalogue by default

- **Decision**: the upstream app fetched `manifest.json` from
  `vineos.hexadecinull.dpdns.org` on its own. The URL is now a build property
  (`-PromManifestUrl=`), empty by default, and an empty URL means no request.
- **Why**: goal G4: the app makes no network request the user did not ask for.

## D-007 · 2026-12-17 · All compilation in CI

- **Decision**: nothing is compiled on developer machines; GitHub Actions
  builds and tests every push.

## D-008 · 2026-12-17 · Minimum host: Android 9 (API 28)

- **Decision**: `minSdk = 28`. Android 10+ is recommended (zero-copy display,
  GPU acceleration).
- **Why**: tawcroot needs a seccomp filter (`SECCOMP_RET_TRAP`) and
  `memfd_create`. Google only made seccomp mandatory from Android 8, and many
  Android 7 arm64 devices run 3.10/3.18 kernels without it (3.10 also lacks
  `memfd_create`). tawcroot itself targets API 28+. Supporting Android 7 would
  need a separate ptrace backend: slower and a large amount of work.

## D-009 · 2026-12-17 · Application id `org.androidvirtualmachine`, name "AVM"

- **Decision**: application id and Kotlin/Java/AIDL packages move from
  `com.hexadecinull.vineos` to `org.androidvirtualmachine` (debug builds:
  `.debug` suffix); JNI symbols and the guest agent follow. User-visible
  name: "AVM".
- **Kept as is**: internal identifiers such as `Vine*` classes,
  `Theme.Wayondroid`, `vineos.db`, to keep upstream merges small.
- Also removed the third-party ROM store host from `NetworkModule`'s
  (inactive) certificate pinning.

## D-010 · 2026-12-17 · Build the ROM on free GitHub-hosted runners

- **Decision**: the AOSP ROM is to be built on free GitHub-hosted runners
  (public repo: 4 vCPU, 16 GB RAM, no minute limit, 6 h per job), squeezing
  disk and splitting the build across jobs if needed. Supersedes the
  "postponed" part of D-004.
- **Why**: no cost and no infrastructure to own. Rejected: ephemeral cloud
  self-hosted runners (cost, credentials) and paid larger runners (need a
  Team/Enterprise organisation).
- **Risk**: disk. A runner can be made to offer roughly 100 GB by deleting
  preinstalled tools and pooling the root disk with `/mnt`; an AOSP 13 tree
  plus `out/` is usually larger. Time: a 4-core cold build exceeds one 6 h
  job, so `out/` has to be carried between jobs.
- **Next**: `rom-spike.yml` measures disk, source size and build progress
  per job on redroid's AOSP 13 (`redroid_arm64_only`). Its numbers decide
  the pipeline design.
- **To audit**: redroid's manifest pulls `device_redroid-prebuilts`
  (prebuilt binaries). Must be rebuilt from source or replaced before
  anything is shipped (G4).

## D-011 · 2026-12-17 · Isolation: soft DAC in the guest + slot APKs between instances

- **Decision**:
  1. Inside a guest, emulate Unix DAC (owner/group/mode checks) in tawcroot
     from the owner store. Best-effort: it reproduces real-phone behaviour
     for well-behaved apps; guest native code can bypass it (DESIGN §5).
  2. Between instances, hard isolation through **slot APKs**: small
     companion APKs, each with its own uid; an instance runs inside a slot's
     process, so the host kernel separates instances.
  3. AVF/pKVM backend (hard app ↔ app isolation): not now; revisit later.
- **Why**: hard isolation inside one uid is impossible rootless; slot APKs
  are the only rootless way to get a kernel boundary between instances.
- **Cost**: one extra APK per concurrently isolated instance; IPC between the
  main app and the slots.
