# Native APK support on FlairiumOS (EmberKen)

Status: research + design, 2026-12-12. Direction from Alyshia:
**Waydroid is out as the final answer.** Study Waydroid and public
Android images, then build near-close native `.apk` support
ourselves on EmberKen. Waydroid stays only as a stopgap/reference
(see `docs/waydroid.md`); nothing here depends on it.

## The honest headline

An APK is not a program, it is a *contract with a whole operating
system*: binary manifest, DEX bytecode, compiled resources, native
`.so` per ABI, and a signature. Running one "native, without a
problem" means providing, in some form:

1. **ART** (or a DEX interpreter/JIT/AOT) + core libraries
   (`java.*`, `android.*` framework APIs apps call).
2. **Binder IPC** + the system services behind those APIs
   (PackageManager, ActivityManager, WindowManager, SurfaceFlinger,
   AudioFlinger, InputFlinger, PowerManager, …).
3. **Zygote** process model (fork-per-app, specialization:
   UID/GID, SELinux context, seccomp, mount namespace).
4. **PackageManager** install pipeline (verify signature, parse
   manifest, assign UID, dexopt, register components/permissions).
5. **Graphics/input/audio HALs** bridged to KWin/Wayland, PipeWire,
   evdev — Android expects SurfaceFlinger/BufferQueue/gralloc.
6. **Bionic libc** for native `.so` code (apps' JNI libraries link
   against bionic, not glibc/musl).

There is no shortcut where EmberKen alone makes APKs run. The
kernel is necessary (binder etc.) but maybe 5% of the work. The
other 95% is Android userspace. So the real question is: **which
Android userspace do we run, and how tightly do we fuse it with
FlairiumOS?**

## What we broke down: Android-x86 9.0-r2

Downloaded legally from the project's SourceForge release
(2026-12-12), SHA-256 verified against the published value
`f7eb8fc5…4604e`, unpacked locally (ISO → `system.sfs` squashfs →
`system.img` ext4 → file tree; ramdisk cpio parsed). Inventory
only — no code copied. Local copy in `~/workspace/android-re/`
(not in any repo).

- ISO 921 MB: `kernel` (bzImage 4.19.110-android-x86_64),
  `initrd.img`, `ramdisk.img`, `system.sfs` (899 MB squashfs
  wrapping one 2.4 GB ext4 `system.img`), GRUB/isolinux.
- System tree: 6,705 files, 2.2 GB. `lib/` 557 MB + `lib64/`
  241 MB (bionic + framework native libs, both ABIs),
  `priv-app/` 451 MB, `app/` 391 MB (94 APKs total),
  `vendor/` 240 MB (HAL services: audio, camera, wifi, power,
  light, usb, bluetooth…), `framework/` 202 MB (boot classpath
  jars are mostly stubs; real code in `framework/oat/x86_64`
  `.odex/.vdex`, 46 MB), `fonts/` 69 MB, `bin/` 30 MB.
- `build.prop`: Android 9, SDK 28, userdebug/test-keys,
  `abilist=x86_64,x86,armeabi-v7a,armeabi` (ARM via native
  bridge), security patch 2018-08-05. Old — a study specimen,
  not a base to ship.
- Ramdisk: Android `init` (2.4 MB) + `init.rc`,
  `init.zygote64_32.rc` (`app_process64 -Xzygote …
  --start-system-server`, plus 32-bit secondary zygote),
  `sepolicy` (366 KB compiled policy) + plat/vendor
  file/service/hwservice/property/seapp contexts, fstab, ueventd.
- Key binaries (ELF x86-64, interpreter `/system/bin/linker64`
  = bionic, stripped): `app_process64` 24 KB (zygote entry,
  links libandroid_runtime/libbinder/libhwbinder),
  `surfaceflinger` 32 KB (links libsurfaceflinger, HIDL
  graphics allocator), `servicemanager` (links libselinux),
  `installd` (PackageManager's privileged helper),
  `libart.so` 7.7 MB, plus servicemanager/hwservicemanager,
  vold, netd, lmkd, logd, keystore, gatekeeperd, audioserver,
  cameraserver, mediaserver, drmserver, healthd, wificond,
  storaged, statsd, traced. REA 7.1.0 is installed; its native
  provider needs Ghidra ≥12.2 + JDK 25 (we have older), so
  binary inspection here used readelf/rizin — enough for
  inventory; decompilation is neither needed nor wanted for
  clean-room design.
- Lesson from the specimen: even a *minimal* Android is
  init + sepolicy + zygote + system_server (framework.jar/
  services.jar oat) + ~30 native daemons + HALs + bionic +
  ART + 94 system APKs. That whole stack is the "runtime".
  There is no small subset that runs arbitrary APKs.

## Kernel vs userspace: the honest split

Alyshia's model is right: past kernel + security, Android is
system apps and user apps. But the runtime between them is
userspace, and it cannot move into EmberKen:

| Layer | Where | Pieces |
|---|---|---|
| Kernel (EmberKen) | ring 0 | binder/binderfs, memfd, SELinux, namespaces, cgroups, PSI, seccomp, dmabuf, sync_file, fanotify, netfilter/bridge/veth/tun, uinput/uhid, overlayfs |
| Runtime (userspace, `.airp`) | ring 3 | Android init (or our supervisor), servicemanager/hwservicemanager, ART + boot classpath, zygote, system_server (Package/Activity/Window managers), SurfaceFlinger→Wayland bridge, AudioFlinger→PipeWire, installd, vold/netd/lmkd/logd/keystore, HAL shims, bionic |
| Apps | ring 3 | system APKs we choose, user APKs |

Putting ART/PackageManager *in* the kernel would be both
impossible (Java framework, GC, JIT in ring 0) and a security
disaster. EmberKen's job is to be an Android-capable kernel;
the runtime's job is everything above it. That is also exactly
how Android itself splits it.

### EmberKen checklist (verified vs gap)

In today (base config): `ANDROID_BINDER_IPC=y`,
`ANDROID_BINDERFS=y`, devices `binder,hwbinder,vndbinder`,
`MEMFD_CREATE=y` (ashmem removed upstream — memfd is the
replacement, never resurrect ashmem), `PSI=y` (+fragment turns
it on by default), user/pid/net/ipc/uts namespaces, seccomp,
cgroups incl. freezer, overlayfs (fragment `=y`), sync_file,
fanotify, BPF syscall, bridge/veth/tun/uinput/uhid as modules.

Gaps to add/decide in EmberKen:
- `SECURITY_SELINUX` **not set** — must enable for Android
  policy enforcement inside the runtime; host can stay
  permissive initially. This is the one real kernel change.
- `DMABUF_HEAPS` not set — enable for graphics buffer sharing
  (gralloc successor) with KWin/Mesa.
- cgroup v2 controller set + freezer behavior for cached apps;
  confirm `CONFIG_CGROUP_*` coverage in profile fragments.
- Optional: `ANDROID_BINDER_IPC_SELFTEST` for CI, BPF netd
  accounting, `CONFIG_NETFILTER_XT_MATCH_QTAGUID` successor
  (gone; eBPF now) — skip unless netd demands it.

## The deliverable: `android-runtime.airp`

Near-native Android runtime as an installable AirCake package,
not baked into the base image, not Waydroid:

- **Package**: `android-runtime` `.airp` (external artifact —
  hundreds of MB, GitHub Releases URL + sha256 stub in the
  Bitbucket index, per `docs/aircake.md`). System-scope install
  (needs the system-scope AirCake work in `docs/replacing-apk.md`)
  or a dedicated `/var/lib/flarium/android/` tree until then.
- **Contents**: our AOSP-based system+vendor images (built by
  us, Actions, trimmed: no GMS, F-Droid included), Rust host
  daemon `flarium-android` (container lifecycle via namespaces
  directly or LXC, session/clipboard/notification bridge,
  .desktop sync), HAL shims for KWin/Wayland + PipeWire + evdev,
  sepolicy for the container, first-run data image creation.
- **Requirements check on install**: EmberKen binder devices
  present (`/dev/binderfs` or `/dev/binder`), SELinux enabled,
  Wayland session (Mobile always; Full needs Wayland path),
  disk space. Fail loud with the missing piece named.
- **APK integration**: Store and Files register
  `application/vnd.android.package-archive`; tapping an `.apk`
  (or Store "Install APK") → `flarium-android install` →
  PackageManager inside runtime verifies signature/ABI/SDK,
  dexopts, assigns UID → icon + .desktop appear in drawer →
  launch opens a KWin/Mobile window. Uninstall from Store
  removes both sides. Permissions prompts surface as FlairiumOS
  dialogs via the bridge.
- **Updates**: runtime image updates ride AirCake (new .airp
  version, data preserved); Android security cadence is ours to
  track — pick an AOSP/LineageOS base we can rebuild monthly.
- **Not included**: Play Store/GMS/Play Integrity, ARM
  translation on x86 (separate decision), telephony on desktop
  profiles.

## Options compared

### A. Waydroid-style container (study, don't depend)

Full Android (LineageOS) in an LXC container on the host kernel,
Wayland presentation, binder devices shared. Near-native speed,
best app compatibility today. Downsides for us: it's someone
else's whole Android, updates/OTA outside our control, Android 13
image, GPLv3 host tooling, and Alyshia ruled it out as final.

### B. Our own Android container ("FlariumDroid" working name)

Same proven shape, our build: AOSP/LineageOS-based system+vendor
images built by us in GitHub Actions, minimal host daemon in Rust
(container lifecycle, session bridge, clipboard/notifications,
.desktop generation), AirCake-delivered. We own the image, the
trim, the Ember theming inside Android, and the update cadence.
This is "near-close native" realistically: apps run at native
speed on EmberKen, windows in our shell, install via our Store.

### C. Native runtime without Android system (ART + framework shim)

Embed ART + a clean-room reimplementation of `android.*` APIs on
top of FlairiumOS services (like ARC/Alien Dalvik attempts).
Years of work, compatibility always partial (every app touches
dozens of services, hidden APIs, Play Services). Not credible as
the main path; possible long-term research for simple apps.

### D. Reimplement PackageManager/zygote only, reuse AOSP framework

Middle ground that collapses into B: framework services assume
init, servicemanager, SurfaceFlinger, SELinux policy, /data
layout. Running them outside a container means recreating Android
init anyway.

**Recommendation: B**, phased, with A as the reference
implementation to study (public source) and the current wired
stopgap until B boots.

## EmberKen requirements

Already in (verified in base config): binder+binderfs built-in
(`binder,hwbinder,vndbinder`), memfd (ashmem is gone upstream —
never require it), PSI, user/net/pid/ipc/uts namespaces, seccomp,
overlayfs, cgroups, sync_file, fanotify.

Gaps to decide:
- **SELinux**: `CONFIG_SECURITY_SELINUX` is **not set** in
  EmberKen today. Android inside a container brings its own policy
  but needs kernel SELinux to enforce; Waydroid works without
  host enforcing by running permissive-ish inside. For our own
  image we must choose: enable SELinux in EmberKen (affects whole
  FlairiumOS policy story) or accept container-internal-only.
  Recommendation: enable in kernel, permissive on host initially,
  enforcing inside Android container.
- **dmabuf / dma-heap, ION successor**: graphics buffer sharing
  with KWin; check `CONFIG_DMABUF_HEAPS`.
- **cgroup v2 controllers** Android expects (cpu, memory, freezer
  for cached-app freezing).
- **BPF**: Android netd traffic accounting uses eBPF; optional.
- **ARM translation** on x86_64 (libndk-style) is proprietary-
  adjacent; separate decision, default no. aarch64 image makes
  most of it moot.

## APK install flow (what our Store/PackageManager must do)

1. Parse APK (zip): binary `AndroidManifest.xml`, `classes*.dex`,
   `resources.arsc`, `lib/<abi>/*.so`, splits.
2. Verify signature schemes v2/v3 (whole-file), v1 legacy; update
   must match installed cert (or v3 lineage).
3. Check ABI (x86_64 native; arm64 only with translation),
   min/target SDK vs our Android version.
4. Assign app UID, create private data dir, record permissions.
5. dexopt: `dex2oat` produces `.odex/.vdex/.art` (profile-guided
   later); install-time compile is partial on modern Android.
6. Register components (activities/services/receivers/providers),
   generate FlairiumOS `.desktop` entry + icon from resources.
7. Launch: zygote fork → specialize (UID, SELinux, seccomp,
   namespaces) → `ActivityThread` → app code; window via
   SurfaceFlinger→Wayland bridge into KWin/Mobile shell.

In option B steps 1–7 happen inside our Android image with our
host bridge surfacing install/launch in Flarium Store; the user
sees "tap .apk → installs → icon in drawer", which is the goal.

## Clean-room / legal rules

- Study public source (AOSP Apache-2.0, Waydroid GPLv3, LineageOS)
  and public images; **write our own host code** (Rust, MIT).
- AOSP userspace is mostly Apache-2.0, bionic BSD, kernel GPLv2 —
  building/shipping our own AOSP-based image is legal with notices;
  keep license files, publish source (OpenFiddles promise).
- No Google Mobile Services / Play Store / Play Integrity —
  proprietary, and integrity checks will fail anyway. F-Droid and
  direct APKs are the store story.
- No copying proprietary translation layers or vendor blobs.
- REA and other RE tools only on public artifacts we downloaded
  legally; findings recorded as behavior/inventory, not copied code.

## Roadmap

- **Phase 0 (done)**: kernel binder etc., Waydroid wired as stopgap,
  this breakdown of a public Android image.
- **Phase 1**: boot-test stopgap on real EmberKen hardware; record
  what breaks (GPU, audio, input, rotation).
- **Phase 2**: build our own minimal Android image (AOSP generic
  x86_64 + our vendor-ish layer for KWin/Wayland, Mesa, PipeWire)
  in GitHub Actions; boot it in a container by hand.
- **Phase 3**: Rust host daemon `flarium-android`: container
  lifecycle, session/clipboard/notification bridge, .desktop sync,
  `flarium-android install file.apk` from Store/Files.
- **Phase 4**: AirCake package + profile toggle in setup
  ("Android apps"), update channel, aarch64 image.
- **Phase 5**: polish — per-app windows on Mobile, share sheet,
  intents ↔ FlairiumOS apps, backup of Android data.

Risks: image size (several hundred MB–GB), GPU driver variance,
Android version cadence, SELinux decision, Play-Integrity apps
refusing, ARM-only apps on x86.
