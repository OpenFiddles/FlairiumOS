# Local .airp packages

These packages are missing from the signed public OpenFiddles indexes
(`github:OpenFiddles/Flairium-KDE` and `bitbucket:openfiddles/flairium-packages`),
or the public index carries them with an underscore version (`6.5_p20250503`,
`0.7_git20231028`, `0.18_git20231016`, `8.62_git20231124`, `4.2.1_p1`)
that Rust AirCake rejects. They are installed through Rust AirCake from a
temporary signed local index, together with the public indexes.

## Issue #54 packages (desktop base)

- Source packages were fetched with `apk2airp fetch <name> --out <name>.airp
  --allow-scripts` from the Flairium package converter.
- `hwdata` and `udev-init-scripts` are AirP meta packages (their source APK is
  an empty meta package; AirP needs a non-empty `files/` payload, so each keeps
  a small marker file under `/usr/share/flarium/`).
- `libncursesw`, `libpanelw`, `ncurses` and `ncurses-terminfo-base` were
  rebuilt with the `.airp` `package.json` version normalized from
  `6.5_p20250503` to `6.5.p20250503`; `accounts-qml-module`, `signon-ui`,
  `signond` and `mpfr4` were rebuilt the same way from the public `.airp`
  files (`0.7_git20231028` to `0.7.git20231028`, and so on). The payload is
  unchanged; only the package.json `version` field is normalized.
- `qt6-qt5compat` was rebuilt from the public `.airp` with its
  `icu-data-full` requirement removed: `icu-libs` already pulls
  `icu-data-en` for the shared `icu-data` virtual, and both packages own
  `/usr/share/icu/76.1/icudt76l.dat`, so installing full as well fails the
  AirCake ownership check. The payload is unchanged and the ICU data file is
  installed by `icu-data-en`.
- `libllvm20` was built with Rust AirP from `libLLVM.so.20.1` extracted
  from Alpine `llvm20-libs` 20.1.8. The full package (4 files, 713 MB)
  exceeds AirCake's safe-unpack limit, and Mesa's `libgallium-25.1.9.so`
  (loaded by `libEGL.so.1`/`libGL.so.1`, which Qt6Gui needs) links against
  this library. The 61 MB `.airp` carries only the shared library.
- `libkf6breezeicons` was built with Rust AirP from the
  `libKF6BreezeIcons.so.6` library extracted from Alpine `breeze-icons`
  6.13.0. The full `breeze-icons` package (31,667 files, 125 MB) exceeds
  AirCake's safe-unpack limit, so the desktop gets the library that
  `libKF6IconThemes.so.6` links against; the SVG icon theme payload is not
  included (Flairium's own theme and icons are installed by the KDE layer).

## Issue #55 packages (profiles, Waydroid, Wine)

The runtime tools no longer call `apk`; they install AirCake package lists.
The packages those lists need that the public indexes do not carry are here:

- **Converted with `apk2airp`** from Alpine 3.22 (`main` and `community`,
  x86_64), 130 packages: Minimal tools (`tmux micro htop mc curl git` and
  their libraries), the Xfce/Light stack (Xfce, Thunar, Tumbler, WebKitGTK,
  GStreamer plugins, librsvg, ...), Waydroid and its container/network/Python
  dependencies, Wine and its libraries (`wine`, `libgphoto2`, `sane`,
  `opencl`, `libexif`, ...), and the Plasma Mobile Qt5 stack (`plasma-mobile`,
  `plasma-nano`, `plasma-settings`, `maliit-keyboard`, `maliit-framework`,
  `presage`, `libpinyin`, `qt5-qtbase`, `qt5-qtwayland`, ...).
- **Library requirements were restored.** Alpine `.apk` packages list shared
  libraries as `so:*` requirements; `apk2airp` records them in `provides` but
  not in `requires`. The 130 converted packages here were rebuilt with their
  `package.json` `requires` extended with the provider package names (from the
  Alpine APKINDEX) so AirCake resolves and installs every library provider when
  a profile or runtime is installed. Tool-only entries (`cmd:`, `dbus:`) and
  the base shell (`/bin/sh`) are not added as package requirements.
- **Version normalization.** Four converted packages whose Alpine version
  contained `_` were rebuilt with dots (`qt5-qtbase`,
  `qt5-qtbase-x11`, `qt5-qtwayland` `5.15.10_git20230714` →
  `5.15.10.git20230714`; `librtmp` `2.4_git20190330` → `2.4.git20190330`);
  the payload is unchanged.
- **AirP meta/stub packages** with a marker file under
  `/usr/share/flarium/`:
  - `xfce4` 4.20 requires the Xfce Light stack packages (the Alpine `xfce4`
    meta package has an empty payload).
  - `adwaita-fonts` 48.2 requires `adwaita-fonts-sans` and
    `adwaita-fonts-mono` (the Alpine meta package has an empty payload).
  - `breeze-icons` 6.13.0 requires `libkf6breezeicons`; it is a stub because
    the full 31,667-file theme is over AirCake's 10,000-file unpack limit and
    Flairium's icons come from the KDE layer.
  - `windows-runtime` 1.0.0 requires `wine`; `android-runtime` 0.1.0 and
    `macos-runtime` 0.1.0 are the stub runtime packages named by
    `flarium-runtimes`.
- **Not packaged:** `llvm19-libs` (4 files, 644 MB) exceeds AirCake's 512 MB
  safe-unpack limit and no profile or runtime needs it (only the unused
  `clang19-libs` would). `busybox-ifupdown` has an empty payload and is not
  needed. `xfce4`/`adwaita-fonts`/`breeze-icons`/`*-runtime` are covered by the
  meta packages above.

Publishing these in the signed public indexes is still open: it needs the
production index signing key, which is not in the repository.

Every `.airp` was verified with `airp verify` and indexed/signed with
`aircake index --root ... --sign`.

`meta/<name>/package.json` is the package's `.airp` metadata with its `url`
pointing at the local HTTP index; `scripts/kde-rootfs.sh` copies the files,
replaces the port with a free local port, signs the index with a temporary
key, and removes the local source and key after the install.
