# Local .airp packages

These packages are missing from the signed public OpenFiddles indexes
(`github:OpenFiddles/Flairium-KDE` and `bitbucket:openfiddles/flairium-packages`),
or the public index carries them with an underscore version (`6.5_p20250503`,
`0.7_git20231028`, `0.18_git20231016`, `8.62_git20231124`, `4.2.1_p1`)
that Rust AirCake rejects. They are installed through Rust AirCake from a
temporary signed local index, together with the public indexes.

Regeneration (Rust tools only for the package build/sign/install path):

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
- Every `.airp` was verified with `airp verify` and indexed/signed with
  `aircake index --root ... --sign`.

`meta/<name>/package.json` is the package's `.airp` metadata with its `url`
pointing at the local HTTP index; `scripts/kde-rootfs.sh` copies the files,
replaces the port with a free local port, signs the index with a temporary
key, and removes the local source and key after the install.
