#!/usr/bin/env python3
"""Offline tests for `flarium-update rollback` (issue #76).

Real scratch roots through FLARIUM_ROOT and AIRCAKE_ROOT, real fixture
packages at two versions, a real signed local index served over HTTP, and
real files on disk. No mocks, no root, no QEMU.

Checks:
  * apply writes a manifest at $STATE_DIR/updates/<timestamp>.json with the
    start receipt seq, outdated packages, backup path and final result, and
    keeps only the newest 10 manifests;
  * apply really moves two packages on disk;
  * rollback --dry-run prints the plan (from, to, version source) and changes
    nothing; --json prints the same plan as JSON;
  * rollback puts both real files back, `aircake verify` passes, both
    downgrades wrote receipts in reverse dependency order, config and the
    AirCake database are restored from the apply backup, a new snapshot was
    made first, and the log/state record the rollback;
  * the manifest stays and is marked rolled back, so a second rollback
    refuses and changes nothing;
  * a rollback whose old version is gone from the index and verified index
    history refuses whole, names each package and offered versions, and
    leaves the tree and database byte-identical;
  * rollback-info still lists and restores config backups as before.
"""
from __future__ import annotations

import functools
import hashlib
import http.server
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
AIRCake = REPO / "aircake.py"
UPDATER = REPO / "rootfs-kde" / "flarium-update"

passed = 0
failed = 0


def report(ok: bool, name: str, detail: str) -> None:
    global passed, failed
    print(f"{'PASS' if ok else 'FAIL'}  {name:<20} {detail}")
    if ok:
        passed += 1
    else:
        failed += 1


def tree_hash(files: dict) -> str:
    h = hashlib.sha256()
    for rel in sorted(files):
        h.update(rel.encode())
        h.update(b"\0")
        h.update(files[rel])
    return h.hexdigest()


def snapshot(base: Path) -> dict:
    snap = {}
    for path in sorted(base.rglob("*")):
        rel = path.relative_to(base).as_posix()
        if path.is_symlink():
            snap[rel] = "link:" + os.readlink(path)
        elif path.is_dir():
            snap[rel] = "dir"
        else:
            snap[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return snap


def run_aircake(env: dict, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(AIRCake), *args],
        env=env, capture_output=True, text=True, timeout=60,
    )


def run_update(env: dict, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["sh", str(UPDATER), *args],
        env=env, capture_output=True, text=True, timeout=120,
    )


def main() -> int:
    if not UPDATER.is_file():
        print(f"FAIL  missing updater {UPDATER}", file=sys.stderr)
        return 1
    old_env = {k: os.environ.get(k) for k in (
        "AIRCAKE_ROOT", "AIRCAKE_CONF", "AIRCAKE_INDEX",
        "AIRCAKE_FREE_SPACE_BYTES", "FLARIUM_ROOT", "FLARIUM_AIRCAKE",
        "FLARIUM_UPDATE_ALLOW_NONROOT")}
    for key in ("AIRCAKE_CONF", "AIRCAKE_FREE_SPACE_BYTES"):
        os.environ.pop(key, None)
    server = None
    try:
        with tempfile.TemporaryDirectory(prefix="flarium-update-rollback-") as d:
            tmp = Path(d)
            root = tmp / "root"
            root.mkdir()
            www = tmp / "www"
            www.mkdir()
            repo = www

            class Quiet(http.server.SimpleHTTPRequestHandler):
                def log_message(self, *args):
                    pass

            handler = functools.partial(Quiet, directory=str(www))
            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{server.server_address[1]}"

            env = dict(os.environ)
            env["AIRCAKE_ROOT"] = str(root)
            env["AIRCAKE_INDEX"] = base + "/index.json"
            env["FLARIUM_ROOT"] = str(root)
            env["FLARIUM_UPDATE_ALLOW_NONROOT"] = "1"
            env.pop("AIRCAKE_CONF", None)
            env.pop("AIRCAKE_FREE_SPACE_BYTES", None)

            wrapper = tmp / "aircake-wrapper"
            wrapper.write_text(
                f"#!/bin/sh\nexec {sys.executable} {AIRCake} \"$@\"\n")
            wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            env["FLARIUM_AIRCAKE"] = str(wrapper)

            # Config and build marker in the scratch root.
            (root / "etc/flarium").mkdir(parents=True)
            (root / "etc/flarium/setup.conf").write_text(
                "DESKTOP_PROFILE=full\n")
            (root / "etc/flarium-build").write_text("NAME=Ember\nID=0.1\n")

            # Throwaway signing key; every fixture index is really signed.
            key_path = tmp / "keys/demo.key"
            pub_path = tmp / "keys/demo.pub"
            keygen = subprocess.run(
                [sys.executable, str(AIRCake), "keygen", "--secret", str(key_path),
                 "--public", str(pub_path)],
                capture_output=True, text=True, timeout=30)
            report(keygen.returncode == 0,
                   "signing-key", f"keygen exit {keygen.returncode}")
            trusted = root / "etc/aircake/trusted-keys"
            trusted.mkdir(parents=True, exist_ok=True)
            (trusted / "demo.pub").write_text(pub_path.read_text())

            def payload_for(name: str, version: str) -> dict:
                return {
                    f"bin/{name}": f"#!/bin/sh\necho {name} {version}\n".encode(),
                    f"share/{name}/version.txt": f"{version}\n".encode(),
                }

            def make_airp(name: str, version: str, requires: dict) -> Path:
                payload = payload_for(name, version)
                meta = {"format": 2, "name": name, "version": version,
                        "release": 1, "arch": ["any"], "license": "MIT",
                        "description": f"{name} {version}",
                        "requires": requires, "conflicts": [],
                        "provides": [], "sha256": tree_hash(payload)}
                path = www / f"{name}-{version}.airp"
                with zipfile.ZipFile(path, "w") as zf:
                    zf.writestr("package.json",
                                json.dumps(meta, indent=2) + "\n")
                    for rel, content in payload.items():
                        info = zipfile.ZipInfo(f"files/{rel}")
                        info.external_attr = (0o755 if "/bin/" in rel else 0o644) << 16
                        zf.writestr(info, content)
                return path

            def publish(version: str, requires: dict) -> subprocess.CompletedProcess:
                airps = {}
                for name in ("demo-lib", "plasma-desktop"):
                    airps[name] = make_airp(name, version, requires.get(name, {}))
                for name, airp in airps.items():
                    data = airp.read_bytes()
                    stub_dir = repo / "packages" / name
                    stub_dir.mkdir(parents=True, exist_ok=True)
                    (stub_dir / "package.json").write_text(json.dumps({
                        "format": 2, "name": name, "version": version,
                        "release": 1, "arch": ["any"], "license": "MIT",
                        "description": f"{name} {version}",
                        "requires": requires.get(name, {}),
                        "url": base + f"/{name}-{version}.airp",
                        "sha256": hashlib.sha256(data).hexdigest(),
                        "size": len(data),
                    }, indent=2) + "\n")
                return run_aircake(env, "index", "--root", str(repo),
                                   "--sign", "--key", str(key_path))

            requires = {"plasma-desktop": {"demo-lib": ">=1.0"}}
            result = publish("1.0.0", requires)
            report(result.returncode == 0, "signed-index-v1",
                   f"publish 1.0.0 exit {result.returncode}")
            result = run_aircake(env, "update")
            report(result.returncode == 0, "aircake-update-v1",
                   f"update exit {result.returncode}")
            result = run_aircake(env, "install", "plasma-desktop")
            report(result.returncode == 0, "install-v1",
                   f"install exit {result.returncode}")
            usr = root / "usr/local"
            report(
                (usr / "share/demo-lib/version.txt").read_text() == "1.0.0\n"
                and (usr / "share/plasma-desktop/version.txt").read_text() == "1.0.0\n",
                "files-at-v1", "both packages at 1.0.0 on disk")

            result = run_aircake(env, "outdated", "--json")
            report(result.returncode == 0 and json.loads(result.stdout)["packages"] == [],
                   "outdated-json-empty", f"exit {result.returncode}")

            receipts_before = run_aircake(env, "receipt", "--json", "-n", "0")
            start_seq_expected = len(json.loads(receipts_before.stdout))

            # Pre-create 11 old manifests to prove apply keeps the newest 10.
            updates_dir = root / "var/lib/flarium/updates"
            updates_dir.mkdir(parents=True)
            for i in range(11):
                (updates_dir / f"2000-01-01-00-00-{i:02d}.json").write_text(
                    json.dumps({"packages": [], "rolled_back": False}) + "\n")

            result = publish("1.1.0", requires)
            report(result.returncode == 0, "signed-index-v2",
                   f"publish 1.1.0 exit {result.returncode}")
            update_v2 = run_aircake(env, "update")
            outdated_check = run_aircake(env, "outdated", "--json")
            rows = (json.loads(outdated_check.stdout)["packages"]
                    if outdated_check.returncode == 0 else [])
            report(
                update_v2.returncode == 0 and outdated_check.returncode == 0
                and len(rows) == 2
                and all(r.get("name") in ("demo-lib", "plasma-desktop")
                        and r.get("from") == "1.0.0" and r.get("to") == "1.1.0"
                        for r in rows),
                "outdated-json",
                f"rows={[(r['name'], r['from'], r['to']) for r in rows]}")

            apply = run_update(env, "apply", "--yes")
            manifests = sorted(p for p in updates_dir.glob("*.json")
                               if not p.name.startswith("2000-"))
            manifest = manifests[0] if manifests else None
            manifest_data = json.loads(manifest.read_text()) if manifest else {}
            names = sorted(row.get("name") for row in manifest_data.get("packages", []))
            report(
                apply.returncode == 0 and manifest is not None
                and manifest_data.get("time")
                and manifest_data.get("start_seq") == start_seq_expected
                and names == ["demo-lib", "plasma-desktop"]
                and all(row.get("from") == "1.0.0" and row.get("to") == "1.1.0"
                        for row in manifest_data.get("packages", []))
                and manifest_data.get("backup")
                and Path(manifest_data.get("backup")).is_dir()
                and manifest_data.get("result") == "ok",
                "apply-manifest",
                f"exit {apply.returncode} seq={manifest_data.get('start_seq')} "
                f"packages={names} result={manifest_data.get('result')}")
            kept = sorted(updates_dir.glob("*.json"))
            report(
                len(kept) == 10
                and (updates_dir / "2000-01-01-00-00-00.json").exists() is False
                and (updates_dir / "2000-01-01-00-00-01.json").exists() is False,
                "manifest-trim", f"kept {len(kept)} manifests")
            for old in updates_dir.glob("2000-*.json"):
                old.unlink()

            report(
                apply.returncode == 0
                and (usr / "share/demo-lib/version.txt").read_text() == "1.1.0\n"
                and (usr / "share/plasma-desktop/version.txt").read_text() == "1.1.0\n",
                "apply-files-moved", "both packages at 1.1.0 on disk")

            # Edit config after apply so the rollback must restore the apply backup.
            (root / "etc/flarium/setup.conf").write_text("DESKTOP_PROFILE=changed\n")
            apply_backup = Path(manifest_data.get("backup"))

            before_dry = snapshot(root)
            dry = run_update(env, "rollback", "--dry-run")
            dry_json = run_update(env, "rollback", "--dry-run", "--json")
            try:
                plan = json.loads(dry_json.stdout)
            except ValueError:
                plan = {}
            plan_rows = plan.get("packages", [])
            report(
                dry.returncode == 0
                and "from=1.0.0" in dry.stdout and "to=1.1.0" in dry.stdout
                and "index history" in dry.stdout
                and "reboot" in dry.stdout.lower()
                and dry_json.returncode == 0
                and plan.get("dry_run") is True
                and len(plan_rows) == 2
                and all(r.get("from") == "1.0.0" and r.get("to") == "1.1.0"
                        and r.get("source") == "history"
                        and Path(r.get("history_file", "")).is_file()
                        for r in plan_rows)
                and [r.get("name") for r in plan_rows]
                    == ["plasma-desktop", "demo-lib"],
                "rollback-dry-run",
                f"exit {dry.returncode} order={[r.get('name') for r in plan_rows]}")
            report(snapshot(root) == before_dry, "dry-run-unchanged",
                   "tree, database, receipts and backups byte-identical")

            rollback = run_update(env, "rollback", "--yes")
            receipts_after = run_aircake(env, "receipt", "--json", "-n", "0")
            receipts = json.loads(receipts_after.stdout) if receipts_after.returncode == 0 else []
            downgrades = [r for r in receipts if r.get("action") == "downgrade"]
            verify = run_aircake(env, "verify")
            state_lines = (root / "var/lib/flarium/update-state").read_text()
            log_text = (root / "var/log/flarium-update.log").read_text()
            manifest_after = json.loads(manifest.read_text())
            report(
                rollback.returncode == 0
                and (usr / "share/demo-lib/version.txt").read_text() == "1.0.0\n"
                and (usr / "share/plasma-desktop/version.txt").read_text() == "1.0.0\n"
                and verify.returncode == 0 and "demo-lib: ok" in verify.stdout
                and "plasma-desktop: ok" in verify.stdout,
                "rollback-files",
                f"exit {rollback.returncode} verify={verify.returncode}")
            report(
                len(downgrades) == 2
                and [r.get("package") for r in downgrades]
                    == ["plasma-desktop", "demo-lib"]
                and all(r.get("from") == "1.1.0" and r.get("to") == "1.0.0"
                        for r in downgrades)
                and "chain ok" in run_aircake(env, "receipt", "--verify").stdout,
                "downgrade-receipts",
                f"order={[r.get('package') for r in downgrades]}")
            db = json.loads((root / "var/lib/aircake/db.json").read_text())["packages"]
            report(
                db["demo-lib"]["version"] == "1.0.0"
                and db["plasma-desktop"]["version"] == "1.0.0"
                and (root / "etc/flarium/setup.conf").read_text()
                    == "DESKTOP_PROFILE=full\n",
                "restored-config-db",
                "config from apply backup, database at old versions")
            report(
                manifest.exists()
                and manifest_after.get("rolled_back") is True
                and manifest_after.get("rollback_time")
                and Path(manifest_after.get("rollback_backup", "")).is_dir()
                and Path(manifest_after.get("rollback_backup", "")) != apply_backup
                and "RESULT=rolled-back" in state_lines
                and "=== flarium-update rollback" in log_text
                and "=== done: rolled-back ===" in log_text,
                "rollback-record",
                f"rolled_back={manifest_after.get('rolled_back')} "
                f"state={state_lines.splitlines()[1] if state_lines else ''}")
            report(
                "reboot is needed" in rollback.stdout
                and "never reboots" in rollback.stdout,
                "reboot-message", "Plasma moved -> reboot needed, never reboots")

            before_second = snapshot(root)
            second = run_update(env, "rollback", "--yes")
            report(
                second.returncode != 0
                and "already rolled back" in (second.stdout + second.stderr)
                and snapshot(root) == before_second,
                "second-rollback-refused",
                f"exit {second.returncode} unchanged={snapshot(root) == before_second}")

            # Second apply, then remove 1.0.0 from the current index and from
            # the verified index history (only a 1.1.0 snapshot stays).
            apply2 = run_update(env, "apply", "--yes")
            manifests = sorted(p for p in updates_dir.glob("*.json")
                               if not p.name.startswith("2000-"))
            manifest2 = manifests[-1]
            hist_dir = root / "var/lib/aircake/index-history"
            hist_files = sorted(hist_dir.glob("*.json"))
            for old in hist_files[:-1]:
                old.unlink(missing_ok=True)
                (hist_dir / (old.stem + ".sha256")).unlink(missing_ok=True)
            current = json.loads((www / "index.json").read_text())
            hist_text = hist_files[-1].read_text() if hist_files else ""
            report(
                apply2.returncode == 0
                and current["packages"]["demo-lib"]["version"] == "1.1.0"
                and '"1.0.0"' not in hist_text,
                "missing-old-setup",
                f"apply2 exit {apply2.returncode} history files={len(hist_files)}")

            before_refuse = snapshot(root)
            refused = run_update(env, "rollback", "--yes")
            after_refuse = snapshot(root)
            output = refused.stdout + refused.stderr
            report(
                refused.returncode != 0
                and "demo-lib" in output and "plasma-desktop" in output
                and "1.0.0" in output and "can offer" in output
                and "Nothing was changed" in output,
                "missing-old-refused",
                f"exit {refused.returncode}")
            report(after_refuse == before_refuse, "refusal-unchanged",
                   "tree, database and receipts byte-identical")
            report(
                json.loads(manifest2.read_text()).get("rolled_back") is False,
                "refusal-manifest-intact", "manifest not marked rolled back")

            # rollback-info still lists backups and restores config as before.
            info = run_update(env, "rollback-info")
            backup_name = apply_backup.name
            (root / "etc/flarium/setup.conf").write_text("OVERWRITE\n")
            restore = run_update(env, "rollback-info", "--config", backup_name, "--yes")
            report(
                info.returncode == 0 and "Config backups" in info.stdout
                and restore.returncode == 0
                and "restored /etc/flarium" in restore.stdout
                and (root / "etc/flarium/setup.conf").read_text()
                    == "DESKTOP_PROFILE=full\n",
                "rollback-info",
                f"list={info.returncode} restore={restore.returncode}")
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
        for key, value in old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    print(f"\n{passed} checks passed, {failed} failed")
    if failed:
        return 1
    print("OK: apply manifest, whole-update rollback, refusals and rollback-info")
    return 0


if __name__ == "__main__":
    sys.exit(main())
