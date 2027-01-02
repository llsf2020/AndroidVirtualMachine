# Wayondroid ROM kit

Everything a ROM needs to run inside a Wayondroid instance, kept next to the engine that expects it.

**Status: written against the engine contract and unit tested on a host, never run inside a booted Android ROM.** The engine runs a fake init on a real kernel in the host tests. Nothing here has booted a real Android system image yet, so treat the first boot as the open milestone, not a given.

## What the engine gives a guest

The runtime starts the ROM's `/init` (from `ramdisk.img`) as PID 1 with these things already in place:

| Path | What it is |
|---|---|
| `/system`, `/vendor` | The ROM's images, loop mounted read only. |
| `/data` | A sparse ext4 image created on first start. Its size is the instance's storage setting and is only an upper bound on real disk use. |
| `/cache` | 64 MB tmpfs. |
| `/proc`, `/sys`, `/dev` | Fresh mounts. `/proc/sys` and sysrq are read only, `/sys` is read only, `/dev` is a small tmpfs with null, zero, full, random, urandom, tty, fuse, pts, ptmx, console and the binder devices. There is no uevent source, so ueventd has nothing to do. |
| `/dev/binder`, `/dev/hwbinder`, `/dev/vndbinder` | A private binderfs instance when the phone kernel has binderfs, otherwise the Anbox binder devices if present. |
| `/vine` | The instance's shared folder. See below. |
| Network | Own network namespace with `eth0` already addressed (`10.77.<slot>.2/30`) and a default route, NATed by the host. |

The container has its own PID, UTS, IPC, network and mount namespaces and a cgroup. It has **no user namespace**: guest root is the phone's root. See the threat model in the documentation repository.

## The shared folder at `/vine`

| File | Direction | Meaning |
|---|---|---|
| `boot.prop` | host to guest | `ro.boot.vine.*` properties (instance, width, height, dpi, ram_mb, root, qemu32, net_ip, net_gw, net_dns). The engine also merges them into `default.prop` of the ramdisk and into `/proc/cmdline` as `androidboot.vine.*`. |
| `vinefb` | guest to host | The display. 4096 byte header then pixels. Write it with `hwc/vinefb_writer.h`. |
| `agent.sock` | host to guest | Unix socket the guest agent listens on. Input, app list, launch, icons, clipboard. |
| `boot_completed` | guest to host | Created by the guest when Android finished booting. The host marks the instance running when it appears. |

## Contents of this kit

| Path | Purpose |
|---|---|
| `INIT_PATCH.md` | What a stock Android `init` must change to live in a container, including the marker string the engine requires. |
| `init/init.vine.rc` | Ramdisk `/init.vine.rc`. Starts the agent, the network repair script and writes `boot_completed` once `sys.boot_completed=1`. |
| `system/etc/vine/net.sh` | Repairs `eth0` from the boot props if the engine's setup is missing. |
| `agent/` | The guest agent. `AgentProtocol.java` is plain Java and unit tested, `VineAgent.java` is the Android side (input injection, PackageManager, clipboard). `build_agent.sh` makes `vine-agent.jar`. |
| `hwc/vinefb_writer.h` | Header only writer for the display contract, tested against the host reader. |
| `package_vrom.py` | Packs `ramdisk.img`, `system.img` and an optional `vendor.img` into a `.vrom`. `--kind waydroid` packs a system-as-root image without a ramdisk (Waydroid's system and vendor images), which the app boots on the rootless engine (`docs/rootless.md`). |

## Assembling a ROM

1. Patch `init` as described in `INIT_PATCH.md` and rebuild the ramdisk.
2. Build the agent: `ANDROID_HOME=$HOME/Android/Sdk sh agent/build_agent.sh`, then copy `agent/build/vine-agent.jar` to `/system/framework/` of the system image.
3. Put `init/init.vine.rc` at the root of the ramdisk as `/init.vine.rc` (the engine sets `ro.hardware` to `vine` when it finds that file, so `init` loads it) and copy `system/etc/vine/net.sh` to `/system/etc/vine/` in the system image.
4. Make the ROM's graphics stack write finished frames through `vinefb::Writer` (for example from a small hwcomposer or gralloc shim, or the software renderer's present call).
5. Pack it: `python3 package_vrom.py images/ MyROM.vrom --name "My ROM" --android-version 13 --api-level 33`.
6. Import it in the app, create an instance, start it, and open Show diagnostics on the instance screen to read the tail of the boot log when it fails.

## Known open problems

- **The first real boot.** Nothing here proves that a stock Android 10+ userspace gets through `init` without a kernel that has what it expects (binder, ashmem or memfd, the right cgroups). The host probe in the app lists what the phone kernel offers.
- **SELinux.** The kernel's policy is the phone's. A guest `init` that loads its own policy is refused by the engine unless the marker is present, and even a patched `init` has to skip policy loading.
- **Android's own networking.** `eth0` works at the kernel level, but Android's ConnectivityService only treats it as the default network if the ROM ships Ethernet support. `net.sh` sets the addresses and DNS properties, it cannot make the framework adopt the interface.
- **Display.** No ROM writes `vinefb` yet. The host reader and guest writer match each other, which is all that is proven.
- **Guest root is host root.** There is no user namespace, so only run ROMs you trust.

## Android 13 Slot test artifacts

The manual rom-spike workflow packages successful Android 13 builds of
`avm_arm64-userdebug`, `redroid_arm64_only-userdebug` or
`avm_x86_64-userdebug` for import testing. It keeps the archive in Actions
for three days. It does not create a release. The experimental
redroid binaries still require replacement before distribution (AVM audit §2).
Booting with the AVM guest services has not been verified.

Download the artifact named `avm-test-api33-<arch>-<target>-<run>-<attempt>`,
where `arch` is `arm64` or `x86_64`. Unzip the outer archive and run
`shasum -a 256 -c *.vrom.sha256` in the extracted directory. Import the inner .vrom from the ROMs screen.
The regular build workflow uploads a separate non-bootable fixture for CI.

The Slot packer expects one product directory with system.img and an
optional vendor.img. It expands sparse images with simg2img, checks the
filesystem magic and /system/bin/init with debugfs, and excludes ramdisk.img.
It verifies each payload digest after writing the ZIP. The outer checksum
covers the finished archive. These checks do not authenticate the ROM.

### Native x86_64 emulator validation (experimental)

1. Run the existing **rom-spike** workflow with
   `lunch_target=avm_x86_64-userdebug` (Android 13, build enabled).
   For the first x86_64 run, leave both reuse IDs and the resume ID empty.
   It uses the same independent System/Vendor jobs, CPU/memory limits,
   diagnostic snapshots, compiler cache and bounded Ninja checkpoints as ARM64.
   Partition reuse and checkpoint restoration must match product and source;
   an ARM64 partition or checkpoint cannot supply an x86_64 build.
2. After the two x86_64 partitions pass their checks and the package job
   succeeds, run **AVM Lite** with `abi=x86_64` and `source_run` set to that
   successful full ROM run ID. The workflow selects the matching test artifact,
   verifies its manifest and checksums, and produces `AVM-Lite-x86_64` and the
   default XZ test download. The existing ARM64 defaults and names are unchanged.
3. Fetch the cached Lite VROM as described below, import it in the native x86_64
   emulator, create an isolated Slot, and validate `sys.boot_completed`,
   service registration, display/input, sensor, GNSS, health and vibration.
   Start with simulated data only. A package or host fixture test does not
   establish successful guest boot or live HAL behavior.

The full-ROM packaging job checks the actual ELF machine of the guest init
as well as the product and partition metadata. The separate non-bootable CI
fixture is not a native guest. No test artifacts are released publicly.


### Local test cache

Run `python3 rom/lite_cache.py fetch LITE_RUN_ID` from the repository root.
Use the successful AVM Lite workflow ID. The full ROM stays separate.
For remote GitHub access append `--ssh HOST --identity KEY --proxy PROXY_URL`
to run authenticated GitHub CLI reads on the SSH host. Supply an SSH alias
with a known host key and a proxy without credentials. Use
`--abi arm64-v8a` before `fetch` for an indexed ARM64 Lite build.

The first fetch checks the run, downloads the index and Lite XZ, and verifies
the expanded archive and both images. Repeating the same ID checks the local
SHA-256 offline. The active file lives under `.sync/lite-cache/<abi>/`.
For a new run the tool copies unchanged partitions from the cache. Each changed
partition uses a smaller XZ delta when its baseline matches, otherwise its own
XZ image. Choose `base_lite_run` when packaging against a specific cached
build. Automatic selection uses the latest available index for the ABI.
An initial build without a baseline publishes the index and both partitions.

The cache replaces the import file only after reconstructing the exact target
archive and verifying all digests. Import the result into a fresh test Slot.
Existing instances and full ROM downloads remain untouched. Test artifacts
expire after seven days. Offline cache hits continue to work after expiry.

### Free System relay on public main

For x86_64, choose `relay=true` in rom-spike and a maximum of three
build jobs. The first two runners reserve 63 minutes each for handoff
and reporting. The third reserves 33 minutes. Each runner syncs and
checks its own source. The System parallelism ceiling falls from 3 to
2 to 1. Heavy JVM, Rust and linker rules share one exclusive lock.
The ARM64 targets keep their previous settings.

Only a budget stop or a Docker OOM with usable Ninja output permits
a handoff. The stopped build's complete out tree is compressed with
Zstandard into 1 GiB volumes in a single one-day artifact. The next
job checks the previous job's manifest digest, all volume digests,
source revisions, run, build identity and target before extracting.
Relay jobs read existing caches but do not save new Actions cache
entries. Runner loss before the upload finishes still needs manual
recovery from an earlier verified checkpoint. No retries follow a
source error, broken archive or failed restore.

Review the job summary for transfer times, compressed size and
repeated outputs. The build-log filter samples Ninja explanations.
A restored large graph scheduling at least 90% of its previous total
and more than twice its prior remaining work (minimum 5000 tasks)
stops early for review. Small Soong bootstrap counters are excluded.
This guard applies to full handoffs with recorded graph totals only.

For automatic Full and Lite XZ packaging, leave the offline Vendor
field blank and build Vendor in the same run or reuse a valid online
artifact. The Lite cache client accepts the successful parent run ID.
For a local Vendor, keep the offline identity and download only the
System partition artifact. On Linux with the ROM tools, run
`bash rom/assemble_offline.sh SYSTEM_DIR VENDOR_DIR NEW_OUTPUT_DIR`.
It checks both sources and digests before creating Full, Lite, XZ
and indexed updates. Neither input directory is modified.
