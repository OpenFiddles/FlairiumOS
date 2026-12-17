# FlairiumOS browser demo - third-party notices

The live demo page hosts and runs the components below. FlairiumOS does not
claim ownership of them and does not relicense them.

| Component | Source | Version / pin | License |
| --- | --- | --- | --- |
| QEMU x86_64 Wasm (`qemu-system-x86_64.wasm`, `out.js`, `qemu-system-x86_64.worker.js`) | [ktock/qemu-wasm](https://github.com/ktock/qemu-wasm), prebuilt in [ktock/qemu-wasm-demo](https://github.com/ktock/qemu-wasm-demo) | qemu-wasm-demo `0208c86ea45253c26c0ea6907f6db2dec89eb7b2`; images `b7c549b5e6f4c376f76483a03e983214421434ad` | GPL-2.0-only (QEMU) |
| QEMU bundled firmware (SeaBIOS and option ROMs in `load-rom.data`) | QEMU `pc-bios`; SeaBIOS | same build as above | SeaBIOS LGPL-3.0; bundled ROMs under their own licenses in QEMU |
| `xterm.js` + `xterm.css` | [xtermjs/xterm.js](https://github.com/xtermjs/xterm.js) | 5.3.0 | MIT |
| `xterm-pty` | [mame/xterm-pty](https://github.com/mame/xterm-pty) | 0.12.0 | MIT |
| `coi-serviceworker.js` | [gzuidhof/coi-serviceworker](https://github.com/gzuidhof/coi-serviceworker) | 0.1.6 | MIT |
| FlairiumOS demo image (EmberKen kernel + FlairiumOS initramfs) | this repository; EmberKen from [OpenFiddles/EmberKen](https://github.com/OpenFiddles/EmberKen) release pinned in `EMBERKEN_VERSION` | built by the workflow | FlairiumOS project; EmberKen Linux kernel GPL-2.0 |

The QEMU Wasm files, firmware package, xterm.js, xterm-pty and
coi-serviceworker.js are downloaded by the GitHub Actions workflow from the
pinned sources above and checked against pinned SHA-256 hashes before they
are staged on the Pages site. QEMU is free software under GPL-2.0; its
corresponding source is available from the upstream repositories linked above
and from the QEMU project at <https://www.qemu.org/>. xterm.js, xterm-pty and
coi-serviceworker are MIT-licensed; their license texts are in their upstream
repositories.
