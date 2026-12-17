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
