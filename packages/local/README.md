# Local .airp packages

These packages are missing from the signed public OpenFiddles indexes
(`github:OpenFiddles/Flairium-KDE` and `bitbucket:openfiddles/flairium-packages`),
or the public index carries them with an underscore version (`6.5_p20250503`,
`0.7_git20231028`, `0.18_git20231016`, `8.62_git20231124`, `4.2.1_p1`)
that AirCake rejects. They are installed through AirCake from a temporary
signed local index, together with the public indexes.

## Where the packages live

There are 194 `.airp` files and 194 `meta/<name>/package.json` folders:

- **Issue #54 packages (34 `.airp` files, desktop base):** in Git under
  `packages/local/files/`. Their `meta/` metadata is also in Git.
- **QML runner (`qt6-qml-runner.airp`):** in Git under `packages/local/files/`
  with its `meta/` folder. It carries only `/usr/lib/qt6/bin/qml` from Alpine
  `qt6-qtdeclarative-dev` 6.8.3-r0, because the full -dev package is over
  AirCake's safe-unpack limit. It is not part of the 170-package release
  bundle.
- **Issue #58 packages (eight `.airp` files, Flair apps):** in Git under `packages/local/files/` with their `meta/` folders. The five FlairiumOS
  apps (`flarium-notes`, `flarium-store`, `flarium-settings`, `flarium-shot`,
  `flarium-archive` 0.2.0), `flarium-apps-defaults` 0.2.0 and the local
  `desktop-plasma-flair` 1.0.0 profile meta package (Plasma without kate, ark
  or spectacle) are built with `scripts/package-flarium-apps.sh` using AirP.
  `xdg-desktop-portal-kde` 6.3.6 is converted from the Alpine v3.22 package
  with AirP so Flair Shot's Wayland screenshot portal works on a fresh image
  (the public index's `xdg-desktop-portal-gtk` 1.15 has no Screenshot backend).
  The image build installs the apps and defaults with AirCake from the signed
  local index; all eight also travel in `/usr/share/flarium/aircake-local/`.
  They are not in the 170-package release bundle.
- **Issue #66 packages (12 new `.airp` files, Breeze icon theme):** in Git
  under `packages/local/files/` with their `meta/` folders. Alpine
  `breeze-icons` 6.13.0 is split by context into `breeze-icons-actions`,
  `-animations`, `-applets`, `-apps`, `-categories`, `-devices`, `-emblems`,
  `-emotes`, `-mimetypes`, `-places`, `-preferences` and `-status`. The
  `breeze-icons` meta package requires all twelve context packages plus
  `libkf6breezeicons`, and ships the theme's `index.theme` and
  `breeze-icons.rcc`. `xfce4` now requires `breeze-icons`, so every Light
  install carries the theme. Built with `scripts/package-breeze-icons.sh`.
  The packages include real symlinks (8,499 of them) and the empty `24/`
  folders get a small `.keep` marker so upstream symlinks to those folders
  resolve. `breeze-dark` is not shipped: Flarium inherits `breeze`, and the
  KDE layer keeps its own Plasma icon look.
- **Issue #60 packages (`tar.airp`, `gzip.airp`, `xz.airp`):** in Git under
  `packages/local/files/` with their `meta/` folders. They are converted from
  Alpine v3.22 `main` with `apk2airp 0.1.0` and rebuilt with AirP. `tar`
  requires `acl-libs`, and `xz` requires `xz-libs`; `gzip`'s Alpine
  `less` requirement is removed because only its `zless` script uses
  `less` and the image does not ship `less`. Flair Archive requires these
  three plus the public index's `unzip`, `zip` and `7zip`, so a fresh image
  installs all its archive engines. They are not in the 170-package release
  bundle.
- **Issue #55 packages (136 `.airp` files, profiles, Waydroid, Wine):** not in
  Git because of GitHub's 100 MB file limit (`git.airp` is 225 MB and
  `wine.airp` is 131 MB), and the whole set is 706 MB. All 136 `.airp` files
  and all 170 `meta/` folders are published as one public GitHub Release asset
  on `OpenFiddles/FlairiumOS`, release tag `local-packages-v1`:

  ```text
  https://github.com/OpenFiddles/FlairiumOS/releases/download/local-packages-v1/flairium-local-packages-170.tar.gz
  ```

  `scripts/fetch-local-packages.sh` extracts the bundle with
  `tar --skip-old-files`, so updated package files tracked in Git (the Breeze
  context packages, the `breeze-icons` meta payload and the rebuilt `xfce4`
  meta) are kept instead of being replaced by the older bundle copies.
  The asset carries `files/` (all 170 local `.airp` files; the 34 Issue #54
  files are the same bytes as the ones in Git) and a `meta/` snapshot. The
  canonical metadata is the 170 `meta/` folders tracked in Git.
  `scripts/fetch-local-packages.sh` downloads the asset into
  `cache/local-packages/`, checks its SHA-256 against
  `packages/local/local-packages.tar.gz.sha256`, unpacks only `files/` into
  `packages/local/` (so the Git metadata is not overwritten), and checks every
  `.airp` against `packages/local/checksums.txt`. `scripts/kde-rootfs.sh` calls
  that script before it builds the local index. The Issue #55 `.airp` files are
  fetched from the release asset, not from one build folder.

  At image build, `scripts/kde-rootfs.sh` copies the local `.airp` files and
  `meta/` into the rootfs at `/usr/share/flarium/aircake-local/` and installs
  `/usr/local/bin/flarium-aircake-local`. That helper signs a temporary
  localhost index with a throwaway key, downloads/installs the requested
  packages together with the public indexes, and removes the local source,
  key and index cache afterwards. `flarium-setup`, `flarium-mode`,
  `flarium-runtimes` and `flarium-waydroid` use it when present.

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
- `libllvm20` was built with AirP from `libLLVM.so.20.1` extracted from
  Alpine `llvm20-libs` 20.1.8. The full package (4 files, 713 MB) exceeds
  AirCake's safe-unpack limit, and Mesa's `libgallium-25.1.9.so` (loaded by
  `libEGL.so.1`/`libGL.so.1`, which Qt6Gui needs) links against this library.
  The 61 MB `.airp` carries only the shared library.
- `libkf6breezeicons` was built with AirP from the
  `libKF6BreezeIcons.so.6` library extracted from Alpine `breeze-icons`
  6.13.0. The library stays a separate package; the 6.13.0 icon theme itself
  is now shipped as the context packages and meta package listed under Issue
  #66, each under AirCake's 10,000-entry and 512 MB unpack limits.

## Issue #55 packages (profiles, Waydroid, Wine)

The runtime tools no longer call `apk`; they install AirCake package lists.
The Issue #55 packages are the 136 local `.airp` files published in the
`local-packages-v1` release asset:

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
- **`qt5-qtbase` ICU requirement removed.** Its metadata no longer requires
  `icu-data-full`: `icu-libs` already pulls `icu-data-en`, and both packages
  own `/usr/share/icu/76.1/icudt76l.dat`, so the full data package fails
  AirCake's ownership check on Mobile. The `.airp` was rebuilt with AirP
  to embed the corrected `package.json`; the payload files are unchanged.
- **Rebuilt for this issue:** 20 converted packages were missing from the
  original build output (`adwaita-fonts-mono`, `anthy`, `git`,
  `gst-plugins-bad`, `iptables`, `kyotocabinet`, `libpinyin`, `librsvg`,
  `mc`, `micro`, `plasma-mobile`, `presage`, `qt5-qtbase`,
  `qt5-qtbase-x11`, `qt5-qtdeclarative`, `qt5-qtquickcontrols2`,
  `qt5-qtwayland`, `webkit2gtk-4.1`, `wine`, `maliit-keyboard`). They were
  rebuilt from the Alpine 3.22 x86_64 `.apk` files with `apk2airp 0.1.0`
  (`fetch ... --allow-scripts`) and AirP (`airp make`), using the Issue #55
  metadata (`requires`, normalized versions) and no `apk` tool. Each was
  checked with `airp verify`.
- **AirP meta packages:**
  - `xfce4` 4.20 requires the Xfce Light stack packages plus `breeze-icons`
    (the Alpine `xfce4` meta package has an empty payload).
  - `adwaita-fonts` 48.2 requires `adwaita-fonts-sans` and
    `adwaita-fonts-mono` (the Alpine meta package has an empty payload).
  - `breeze-icons` 6.13.0 is a real meta package (issue #66): it requires
    `libkf6breezeicons` and all twelve `breeze-icons-<context>` packages, and
    owns `/usr/share/icons/breeze/index.theme` and `breeze-icons.rcc`. It is
    no longer a stub.
  - `windows-runtime` 1.0.0 requires `wine`; `android-runtime` 0.1.0 and
    `macos-runtime` 0.1.0 are the stub runtime packages named by
    `flarium-runtimes`.
- **Not packaged:** `llvm19-libs` (4 files, 644 MB) exceeds AirCake's 512 MB
  safe-unpack limit and no profile or runtime needs it (only the unused
  `clang19-libs` would). `busybox-ifupdown` has an empty payload and is not
  needed. `xfce4`/`adwaita-fonts`/`breeze-icons`/`*-runtime` are covered by the
  meta packages above.

Publishing these in the signed public indexes is still open: it needs the
production index signing key, which is not in the repository. The release
asset is the public home for the package bytes until then.

Every `.airp` was verified with `airp verify`; `packages/local/checksums.txt`
pins every `.airp` file and `packages/local/local-packages.tar.gz.sha256` pins
the release bundle. The local index is signed at build time and at runtime
with throwaway keys.

`meta/<name>/package.json` is the package's metadata with its `url` pointing
at the local HTTP index; `scripts/kde-rootfs.sh` and
`/usr/local/bin/flarium-aircake-local` copy the files, replace the port with a
free local port, sign the index with a temporary key, and remove the local
source and key after the install.
