# Supply-chain audit (goal G4)

Every third-party input is listed here with what it is, where it comes from,
and whether it may ship. "Ship" means: ends up in a release APK or ROM.

## 1. Wayondroid (upstream, fork base) · 2026-12-17

| Item | Finding | Verdict |
|---|---|---|
| Source deps (`deps/deps.list`: cleat, mesa, gfxstream, rutabaga_gfx) | Pinned by full commit SHA, verified at build time | OK |
| Tarball deps (talloc, libmd) | Pinned by sha256 (`dep_fetch_tarball`) | OK |
| Binaries in git | Only `gradle/wrapper/gradle-wrapper.jar` | OK |
| App permissions | storage, network, notifications, foreground service, wake lock, vibrate | OK |
| App network use | Fetched a ROM catalogue from `vineos.hexadecinull.dpdns.org` unprompted | **Removed** (D-006) |
| App dependencies | AndroidX, Compose, Hilt, Room, OkHttp, Coil, kotlinx, Shizuku: no telemetry | OK; enforced by `scripts/ci/check-no-telemetry.sh` |

## 2. redroid `device_redroid-prebuilts` · 2026-12-17

Pulled in by redroid's `local_manifests` (all versions). ~800 MB of prebuilt
binaries for arm, arm64, x86, x86_64; build process not published.

| Component (arm64) | Upstream project | Needed by AVM? |
|---|---|---|
| `libgallium_dri.so`, `*_dri.so`, `libEGL_mesa`, `libGLESv*_mesa`, `libglapi`, `libvulkan_{broadcom,freedreno,nouveau,panfrost,radeon,virtio}`, `libgbm` | Mesa (with `libLLVM-17`) | Mesa yes, but built by us: Wayondroid already builds Mesa's gfxstream driver from pinned source (`scripts/gpu/build-mesa-gfxstream-android.sh`); software rendering from source too. Hardware DRM drivers: no |
| `libdrm*` | libdrm | Only what Mesa needs, from source |
| `gralloc.cros`, `gralloc.gbm` | minigbm | Replaced by our gralloc (`app/src/main/cpp/rootless/gralloc_*`) |
| `hwcomposer.redroid` | redroid | No: AVM's display goes through a Wayland HWC to the app |
| `audio.primary.redroid` | redroid | No: AVM uses Waydroid's audio HAL → vine_pulse |
| `libOmxCore`, `libva*`, `*_drv_video.so`, `avcenc`, `h264encode`, `hevcencode`, `jpegenc`, `vp8enc`, `vp9enc`, `vainfo` | libva, VA-API test tools, OMX core | No (hardware video encode for cloud streaming) |
| `vncserver`, `libvncserver` | libvncserver | No (redroid's remote display) |
| `uinputd`, `libevdev` | redroid, libevdev | No (AVM injects input itself) |
| `libc++_shared.so` | LLVM libc++ (NDK) | No: comes from AOSP's own toolchain |

**Verdict**: may be used by the feasibility spike only (`rom-spike.yml`).
Before any ROM ships, the AVM device tree replaces `device/redroid-prebuilts`
entirely; nothing from it is needed once display, audio, input and GPU come
from AVM's own, source-built components.
