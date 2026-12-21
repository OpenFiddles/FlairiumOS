#!/usr/bin/env python3
"""aircake v2 tests: stdlib only, fixture packages, no network.

    python3 scripts/test-aircake.py
"""
import hashlib, io, json, os, stat, subprocess, sys, tempfile, time, zipfile
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import aircake

FAILURES = []

def check(label, condition):
    print(f"{'ok  ' if condition else 'FAIL'} {label}")
    if not condition:
        FAILURES.append(label)

def tree_hash(files: dict) -> str:
    h = hashlib.sha256()
    for rel in sorted(files):
        h.update(rel.encode()); h.update(b"\0"); h.update(files[rel])
    return h.hexdigest()

def zip_owner_extra(uid, gid):
    """Info-ZIP Unix extra field (0x7875) carrying uid and gid."""
    data = b"\x01\x04" + uid.to_bytes(4, "little") + b"\x04" + gid.to_bytes(4, "little")
    return (0x7875).to_bytes(2, "little") + len(data).to_bytes(2, "little") + data

def make_package(name, version="1.0.0", payload=None, meta_extra=None, legacy=False,
                 file_meta=None):
    """Return (index entry, zip bytes) for a fixture package."""
    meta = {"format": 2, "name": name, "version": version, "release": 1,
            "arch": ["any"], "license": "MIT", "description": f"{name} test package",
            "requires": {}, "conflicts": [], "provides": [], "icon": ""}
    meta.update(meta_extra or {})
    files = {"package.json": (json.dumps(meta, indent=2) + "\n").encode()}
    if legacy:
        files[name] = f"#!/bin/sh\necho {name}\n".encode()
        files[f"{name}.desktop"] = (
            f"[Desktop Entry]\nType=Application\nName={name}\nExec={name}\nIcon={name}\n").encode()
        files[f"{name}.svg"] = b"<svg/>\n"
        files["aircake.sh"] = b"#!/bin/sh\necho should never run\n"
    symlink_rels = set()
    if not legacy:
        for rel, content in (payload or {f"bin/{name}": f"#!/bin/sh\necho {name}\n".encode()}).items():
            if isinstance(content, tuple) and len(content) == 2 and content[0] == "symlink":
                files[f"files/{rel}"] = str(content[1]).encode()
                symlink_rels.add(rel)
            else:
                files[f"files/{rel}"] = content if isinstance(content, bytes) else content.encode()
    entry = dict(meta)
    entry["source"] = f"bitbucket:openfiddles/flairium-packages/{name}@main"
    entry["path"] = f"packages/{name}"
    hash_files = {k: v for k, v in files.items()
                  if not (k.startswith("files/") and k[6:] in symlink_rels)}
    entry["sha256"] = tree_hash(hash_files)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for rel, content in files.items():
            info = zipfile.ZipInfo(f"repo/packages/{name}/{rel}")
            if rel.startswith("files/") and rel[6:] in symlink_rels:
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
            else:
                extra = (file_meta or {}).get(rel[len("files/"):] if rel.startswith("files/") else rel, {})
                mode = extra.get("mode", 0o755 if rel.endswith(name) or "/bin/" in rel else 0o644)
                info.external_attr = mode << 16
                if extra.get("uid") is not None:
                    info.extra = zip_owner_extra(extra["uid"], extra["gid"])
            zf.writestr(info, content)
    return entry, buf.getvalue()

TEST_SIGNER = {}

class FakeClient(aircake.ForgeClient):
    """Serves signed fixture indexes/archives; any real network call fails."""
    def __init__(self, indexes, archives, signer=None):
        self.indexes = indexes      # spec -> {name: entry}
        self.archives = archives    # source spec -> zip bytes
        self.config = {}
        self.signer = signer or TEST_SIGNER.get("secret")
        self.index_overrides = {}
        self.signature_overrides = {}

    def index_spec(self):
        return aircake.read_config().get("index") or aircake.DEFAULT_INDEX

    def fetch_index_bytes(self, spec):
        if spec in self.index_overrides:
            return self.index_overrides[spec]
        if spec not in self.indexes:
            raise ValueError(f"no fixture index for {spec}")
        data = {"format": 2, "packages": self.indexes[spec]}
        return (json.dumps(data, indent=2) + "\n").encode("utf-8")

    def fetch_index_signature(self, spec):
        if spec in self.signature_overrides:
            value = self.signature_overrides[spec]
            if value is None:
                raise FileNotFoundError(f"{spec}.minisig")
            return value
        if not self.signer:
            raise FileNotFoundError(f"{spec}.minisig")
        return aircake.sign_index_bytes(
            self.fetch_index_bytes(spec), self.signer, file_name="index.json").encode("utf-8")

    def fetch_archive(self, entry):
        return self.archives[entry["source"]], "abc1234deadbeef", f"packages/{entry['name']}"

    def _get(self, url, host="github"):
        if url in self.archives:
            return self.archives[url]
        raise ValueError(f"no fixture download for {url}")

def run(client, *argv):
    out = io.StringIO()
    try:
        with redirect_stdout(out):
            aircake.main(list(argv), client=client)
        return 0, out.getvalue()
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 1, out.getvalue() + str(e.code)

def main():
    # ---- versions and ranges
    check("version compare numeric", aircake.compare_versions("1.10", "1.9") > 0)
    check("version compare equal", aircake.compare_versions("1.0.0", "1.0") == 0)
    check("scope defaults to local", aircake.normalize_meta(
        {"name": "x", "version": "1"})["scope"] == "local")
    check("range >=", aircake.satisfies("1.2", ">=1.2,<2") and not aircake.satisfies("2.0", ">=1.2,<2"))
    check("range bare ==", aircake.satisfies("1.0", "1.0") and not aircake.satisfies("1.1", "1.0"))
    check("legacy requires list", aircake.normalize_meta(
        {"name": "x", "version": "1", "requires": ["y"]})["requires"] == {"y": ""})

    with tempfile.TemporaryDirectory() as tmp:
        os.environ["AIRCAKE_ROOT"] = tmp
        os.environ.pop("AIRCAKE_INDEX", None)
        os.environ.pop("AIRCAKE_CONF", None)
        root = Path(tmp)
        usr = root / "usr/local"

        # Throwaway minisign key pair; every fixture index below is really signed.
        key_path = root / "throwaway.key"
        pub_path = root / "throwaway.pub"
        code, out = run(None, "keygen", "--secret", str(key_path), "--public", str(pub_path))
        check("keygen makes a minisign key pair", code == 0 and key_path.is_file()
              and pub_path.is_file() and (key_path.stat().st_mode & 0o077) == 0)
        trusted_dir = root / "etc/aircake/trusted-keys"
        trusted_dir.mkdir(parents=True, exist_ok=True)
        (trusted_dir / "throwaway.pub").write_text(pub_path.read_text())
        TEST_SIGNER["secret"] = aircake.load_minisign_secret_key(key_path)

        lib, lib_zip = make_package("libfoo", "1.2.0", {"share/libfoo/data.txt": "data\n"})
        app, app_zip = make_package("app", "2.0.0",
            {"bin/app": "#!/bin/sh\necho app\n",
             "share/applications/app.desktop": "[Desktop Entry]\nExec=app\nIcon=app\n",
             "share/icons/hicolor/scalable/apps/app.svg": "<svg/>\n"},
            {"requires": {"libfoo": ">=1.0"}})
        hello, hello_zip = make_package("hello", legacy=True)
        evil, evil_zip = make_package("evil", payload={"bin/app": "hijack\n"})
        main_index = {e["name"]: e for e in (lib, app, hello, evil)}
        archives = {e["source"]: z for e, z in
                    ((lib, lib_zip), (app, app_zip), (hello, hello_zip), (evil, evil_zip))}
        client = FakeClient({aircake.DEFAULT_INDEX: main_index}, archives)

        code, out = run(client, "init")
        check("init", code == 0 and (root / "var/lib/aircake/db.json").exists())
        code, out = run(client, "list")
        check("list shows packages", code == 0 and "hello" in out and "app" in out)

        # ---- install with dependency, files/ payload
        code, out = run(client, "install", "app")
        check("install app + dependency", code == 0 and (usr / "bin/app").exists()
              and (usr / "share/libfoo/data.txt").exists())
        check("desktop Exec rewritten", f"Exec={usr}/bin/app" in
              (usr / "share/applications/app.desktop").read_text())
        db = aircake.load_db()
        check("db reasons", db["app"]["reason"] == "explicit"
              and db["libfoo"]["reason"] == "dependency")
        check("db ownership + hashes", all(
            f["sha256"] == hashlib.sha256(Path(f["path"]).read_bytes()).hexdigest()
            for rec in db.values() for f in rec["files"]))
        code, out = run(client, "installed")
        check("installed lists", "app" in out and "libfoo" in out)
        code, out = run(client, "info", "app")
        check("info", code == 0 and "2.0.0" in out and "installed" in out)
        code, out = run(client, "verify")
        check("verify ok", code == 0 and "app: ok" in out)
        code, out = run(client, "verify", "--json")
        report = json.loads(out) if code == 0 else {}
        check("verify --json: clean system, empty problem lists, exit 0",
              code == 0 and report.get("checked") == 2
              and report.get("failed") == 0
              and [row.get("name") for row in report.get("packages", [])]
              == ["app", "libfoo"]
              and all(row.get("ok") is True and row.get("problems") == []
                      for row in report.get("packages", [])))
        code, out = run(client, "verify", "app", "--json")
        report = json.loads(out) if code == 0 else {}
        check("verify <pkg> --json: one clean package, exit 0",
              code == 0 and report.get("checked") == 1
              and report.get("failed") == 0
              and report.get("packages") == [{"name": "app", "ok": True,
                                              "problems": []}])

        # ---- ownership conflict refusal
        code, out = run(client, "install", "evil")
        check("ownership conflict refused", code != 0 and "owned by app" in out
              and (usr / "bin/app").read_text().startswith("#!"))

        # ---- unsigned system-scope packages are refused (docs/replacing-apk.md)
        syspkg, syspkg_zip = make_package(
            "syspkg", payload={"usr/bin/syspkg": "x\n"},
            meta_extra={"scope": "system"})
        syspkg.pop("sha256", None)  # no pinned hash from the index
        client.indexes[aircake.DEFAULT_INDEX]["syspkg"] = syspkg
        client.archives[syspkg["source"]] = syspkg_zip
        run(client, "update")
        code, out = run(client, "install", "syspkg")
        check("unsigned system-scope package refused", code != 0
              and "unsigned" in out
              and not (root / "usr/local/usr/bin/syspkg").exists()
              and not (root / "usr/bin/syspkg").exists())

        # ---- remove with dependent refusal, then clean remove
        code, out = run(client, "remove", "libfoo")
        check("remove dependent refused", code != 0 and "app" in out)
        code, out = run(client, "remove", "app")
        check("remove app", code == 0 and not (usr / "bin/app").exists())
        code, out = run(client, "remove", "libfoo")
        check("remove libfoo + prune", code == 0
              and not (usr / "share/libfoo").exists())

        # ---- legacy hello layout (aircake.sh present but never run)
        code, out = run(client, "install", "hello")
        check("legacy hello installs", code == 0 and (usr / "bin/hello").exists()
              and (usr / "share/applications/aircake-hello.desktop").exists()
              and (usr / "share/icons/hicolor/scalable/apps/hello.svg").exists())
        code, out = run(client, "remove", "hello")
        check("legacy hello removes clean", code == 0 and not (usr / "bin/hello").exists()
              and not (usr / "share/applications/aircake-hello.desktop").exists())

        # ---- tree-hash mismatch refused
        bad = dict(hello); bad["sha256"] = "0" * 64
        bad_client = FakeClient({aircake.DEFAULT_INDEX: {"hello": bad}}, archives)
        run(bad_client, "update")
        code, out = run(bad_client, "install", "hello")
        check("tree hash mismatch refused", code != 0 and "hash mismatch" in out
              and not (usr / "bin/hello").exists())

        # ---- resolver: cycle, conflict, range, arch
        a, _ = make_package("aaa", meta_extra={"requires": {"bbb": ""}})
        b, _ = make_package("bbb", meta_extra={"requires": {"aaa": ""}})
        idx = {e["name"]: aircake.normalize_meta(e) for e in (a, b)}
        try:
            aircake.resolve(["aaa"], idx, {}); check("cycle detected", False)
        except ValueError as e:
            check("cycle detected", "cycle" in str(e))
        c, _ = make_package("ccc", meta_extra={"conflicts": ["libfoo"]})
        idx = {e["name"]: aircake.normalize_meta(e) for e in (c, lib)}
        try:
            aircake.resolve(["ccc"], idx, {"libfoo": {"version": "1.2.0"}})
            check("conflict detected", False)
        except ValueError as e:
            check("conflict detected", "conflicts" in str(e))
        d, _ = make_package("ddd", meta_extra={"requires": {"libfoo": ">=9"}})
        idx = {e["name"]: aircake.normalize_meta(e) for e in (d, lib)}
        try:
            aircake.resolve(["ddd"], idx, {}); check("range enforced", False)
        except ValueError as e:
            check("range enforced", "does not satisfy" in str(e))
        e_pkg, _ = make_package("eee", meta_extra={"arch": ["riscv64"]})
        idx = {"eee": aircake.normalize_meta(e_pkg)}
        try:
            aircake.resolve(["eee"], idx, {}); check("arch enforced", False)
        except ValueError as e:
            check("arch enforced", "riscv64" in str(e))
        order = [e["name"] for e in aircake.resolve(
            ["app"], {e["name"]: aircake.normalize_meta(e) for e in (app, lib)}, {})]
        check("dependency order", order == ["libfoo", "app"])

        # ---- safe extract rejects ../ and symlinks
        for label, make in (
            ("dotdot", lambda zf: zf.writestr("repo/packages/x/../../evil", "x")),
            ("absolute", lambda zf: zf.writestr("/etc/evil", "x")),
        ):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                make(zf)
            try:
                aircake.extract_zip(buf.getvalue(), root / "stage-test", "packages/x")
                check(f"extract rejects {label}", False)
            except ValueError:
                check(f"extract rejects {label}", True)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            info = zipfile.ZipInfo("repo/packages/x/files/bin/link")
            info.external_attr = 0o120777 << 16
            zf.writestr(info, "../lib/foo")
        aircake.extract_zip(buf.getvalue(), root / "stage-test", "packages/x")
        extracted_link = root / "stage-test/files/bin/link"
        check("extract accepts symlink as symlink", extracted_link.is_symlink()
              and os.readlink(extracted_link) == "../lib/foo")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            info = zipfile.ZipInfo("repo/packages/x/files/bin/dirlink")
            info.external_attr = 0o120777 << 16
            zf.writestr(info, "../outside")
            zf.writestr("repo/packages/x/files/bin/dirlink/evil", "x")
        try:
            aircake.extract_zip(buf.getvalue(), root / "stage-test2", "packages/x")
            check("extract refuses writing through symlink", False)
        except ValueError:
            check("extract refuses writing through symlink", True)

        # ---- upgrade removes stale files
        v1, v1_zip = make_package("tool", "1.0.0",
            {"bin/tool": "v1\n", "share/tool/old.txt": "old\n"})
        v2, v2_zip = make_package("tool", "1.1.0", {"bin/tool": "v2\n"})
        up_client = FakeClient({aircake.DEFAULT_INDEX: {"tool": v1}},
                               {v1["source"]: v1_zip})
        run(up_client, "update")
        code, _ = run(up_client, "install", "tool")
        check("upgrade fixture v1", code == 0 and (usr / "share/tool/old.txt").exists())
        up_client.indexes[aircake.DEFAULT_INDEX] = {"tool": v2}
        up_client.archives[v2["source"]] = v2_zip
        run(up_client, "update")
        run(up_client, "hold", "tool", "--reason", "v1 forever")
        code, out = run(up_client, "outdated")
        check("outdated marks held tool", code == 0 and "1.0.0 -> 1.1.0 (held)" in out)
        code, out = run(up_client, "upgrade", "tool")
        check("upgrade skips held tool even when named", code == 0
              and "held (v1 forever), skipping" in out
              and aircake.load_db()["tool"]["version"] == "1.0.0")
        run(up_client, "hold", "tool", "--release")
        code, out = run(up_client, "upgrade", "tool")
        check("upgrade to v2, stale removed", code == 0
              and (usr / "bin/tool").read_text() == "v2\n"
              and not (usr / "share/tool/old.txt").exists()
              and aircake.load_db()["tool"]["version"] == "1.1.0")
        code, out = run(up_client, "upgrade")
        check("upgrade up-to-date", code == 0 and "up to date" in out)
        run(up_client, "remove", "tool")

        # ---- owner and setuid/setgid/sticky round trip (issue #49)
        test_uid = os.getuid() if os.getuid() != 0 else 1000
        test_gid = os.getgid() if os.getgid() != 0 else 1000
        owner_modes = {
            "bin/suidtool": {"mode": 0o4755, "uid": test_uid, "gid": test_gid},
            "bin/sgidtool": {"mode": 0o2755, "uid": test_uid, "gid": test_gid},
            "share/sticky/keep": {"mode": 0o1777, "uid": test_uid, "gid": test_gid},
        }
        own1, own1_zip = make_package("bitpkg", "1.0.0", {
            "bin/suidtool": "v1 suid\n", "bin/sgidtool": "v1 sgid\n",
            "share/sticky/keep": "v1 sticky\n"}, file_meta=owner_modes)
        own2, own2_zip = make_package("bitpkg", "1.1.0", {
            "bin/suidtool": "v2 suid\n", "bin/sgidtool": "v2 sgid\n",
            "share/sticky/new": "v2 sticky\n"}, file_meta={
            "bin/suidtool": {"mode": 0o4755, "uid": test_uid, "gid": test_gid},
            "bin/sgidtool": {"mode": 0o2755, "uid": test_uid, "gid": test_gid},
            "share/sticky/new": {"mode": 0o1755, "uid": test_uid, "gid": test_gid}})
        own_client = FakeClient({aircake.DEFAULT_INDEX: {"bitpkg": own1}},
                                {own1["source"]: own1_zip})
        run(own_client, "update")
        code, out = run(own_client, "install", "bitpkg")
        suid = usr / "bin/suidtool"
        sgid = usr / "bin/sgidtool"
        sticky = usr / "share/sticky/keep"
        check("install keeps setuid/setgid/sticky modes", code == 0
              and stat.S_IMODE(suid.stat().st_mode) == 0o4755
              and stat.S_IMODE(sgid.stat().st_mode) == 0o2755
              and stat.S_IMODE(sticky.stat().st_mode) == 0o1777)
        check("install sets owner uid/gid", all(
            (p.stat().st_uid, p.stat().st_gid) == (test_uid, test_gid)
            for p in (suid, sgid, sticky)))
        rec = aircake.load_db().get("bitpkg", {})
        by_path = {f["path"]: f for f in rec.get("files", [])}
        check("db records uid/gid/full mode", all(
            by_path[str(p)]["uid"] == test_uid and by_path[str(p)]["gid"] == test_gid
            and by_path[str(p)]["mode"] == mode
            for p, mode in ((suid, 0o4755), (sgid, 0o2755), (sticky, 0o1777))))
        code, out = run(own_client, "verify", "bitpkg")
        check("verify owner and special bits ok", code == 0 and "bitpkg: ok" in out)
        suid.chmod(0o755)
        code, out = run(own_client, "verify", "bitpkg")
        check("verify fails dropped special bit", code != 0 and "mode" in out)
        suid.chmod(0o4755)
        db = aircake.load_db()
        saved_uid = None
        for f in db["bitpkg"]["files"]:
            if f["path"] == str(suid):
                saved_uid, f["uid"] = f["uid"], f["uid"] + 1
        aircake.save_db(db)
        code, out = run(own_client, "verify", "bitpkg")
        check("verify fails wrong owner", code != 0 and "owner" in out)
        db = aircake.load_db()
        for f in db["bitpkg"]["files"]:
            if f["path"] == str(suid):
                f["uid"] = saved_uid
        aircake.save_db(db)
        own_client.indexes[aircake.DEFAULT_INDEX] = {"bitpkg": own2}
        own_client.archives[own2["source"]] = own2_zip
        run(own_client, "update")
        code, out = run(own_client, "upgrade", "bitpkg")
        new_sticky = usr / "share/sticky/new"
        check("upgrade keeps owner and special bits", code == 0
              and suid.read_text() == "v2 suid\n"
              and stat.S_IMODE(suid.stat().st_mode) == 0o4755
              and stat.S_IMODE(sgid.stat().st_mode) == 0o2755
              and stat.S_IMODE(new_sticky.stat().st_mode) == 0o1755
              and not sticky.exists()
              and all((p.stat().st_uid, p.stat().st_gid) == (test_uid, test_gid)
                      for p in (suid, sgid, new_sticky)))
        code, out = run(own_client, "verify", "bitpkg")
        check("verify after upgrade", code == 0 and "bitpkg: ok" in out)
        unowned = usr / "share/sticky/unowned.txt"
        unowned.write_text("keep\n")
        code, out = run(own_client, "remove", "bitpkg")
        check("remove deletes only owned files", code == 0
              and not suid.exists() and not sgid.exists() and not new_sticky.exists()
              and unowned.exists() and unowned.read_text() == "keep\n"
              and "bitpkg" not in aircake.load_db())
        unowned.unlink()

        # ---- non-regular archive entries remain refused
        for label, mode in (("device node", stat.S_IFCHR | 0o644),
                            ("fifo", stat.S_IFIFO | 0o644)):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                info = zipfile.ZipInfo("repo/packages/x/files/dev")
                info.external_attr = mode << 16
                zf.writestr(info, "")
            try:
                aircake.extract_zip(buf.getvalue(), root / "stage-refuse", "packages/x")
                check(f"extract rejects {label}", False)
            except ValueError:
                check(f"extract rejects {label}", True)

        # ---- sources: disabled by default, enable, main wins clashes
        extra_pkg, extra_zip = make_package("extra", payload={"bin/extra": "x\n"})
        clash, clash_zip = make_package("hello", "9.9.9", legacy=True)
        extra_spec = "https://example.invalid/index.json"
        src_client = FakeClient(
            {aircake.DEFAULT_INDEX: {"hello": hello},
             extra_spec: {"extra": extra_pkg, "hello": clash}},
            {**archives, extra_pkg["source"]: extra_zip, clash["source"]: clash_zip})
        code, out = run(src_client, "source", "add", extra_spec, "--name", "extras")
        check("source add disabled by default", code == 0 and "disabled" in out)
        code, out = run(src_client, "list")
        check("disabled source contributes nothing", "extra" not in out)
        code, out = run(src_client, "source", "list")
        check("source list", "extras" in out and "disabled" in out)
        code, out = run(src_client, "source", "enable", "extras")
        check("source enable warns", code == 0 and "WARNING" in out)
        run(src_client, "update")
        code, out = run(src_client, "list")
        check("enabled source listed, main wins clash",
              "extra" in out and "9.9.9" not in out and "[extras]" in out)
        code, out = run(src_client, "install", "extra")
        check("install from extra source", code == 0 and (usr / "bin/extra").exists()
              and aircake.load_db()["extra"]["source_name"] == "extras")
        run(src_client, "remove", "extra")
        code, out = run(src_client, "source", "disable", "extras")
        run(src_client, "update")
        code2, out2 = run(src_client, "list")
        check("source disable", code == 0 and "extra" not in out2)
        code, out = run(src_client, "source", "remove", "extras")
        check("source remove", code == 0 and aircake.load_sources() == [])

        # ---- change main mirror
        mirror = "github:openfiddles/flairium-packages@main"
        code, out = run(src_client, "change", mirror)
        config = (root / "etc/aircake.conf").read_text()
        check("change main mirror", code == 0 and f"index = {mirror}" in config)
        src_client.indexes[mirror] = {"hello": hello}
        code, out = run(src_client, "list")
        check("list uses new mirror", code == 0 and "hello" in out)

        # ---- QoL: cache, typo, no-args, completion, autoremove, --yes
        run(client, "change", aircake.DEFAULT_INDEX)
        run(client, "update")
        check("index cache written",
              (root / "var/lib/aircake/index-cache.json").exists())
        code, out = run(client, "install", "helo")
        check("typo suggestion", code != 0 and "Did you mean: hello" in out)
        code, out = run(client)
        check("no-args friendly", code == 0 and "package manager" in out
              and "installed" in out)
        for shell in ("bash", "zsh", "fish"):
            code, out = run(client, "completion", shell)
            check(f"completion {shell}", code == 0 and "autoremove" in out
                  and "outdated" in out)
        code, out = run(client, "--yes", "install", "app")
        check("--yes install app+dep", code == 0 and (usr / "bin/app").exists())
        run(client, "remove", "app")
        code, out = run(client, "autoremove", "--dry-run")
        check("autoremove dry-run", code == 0 and "libfoo" in out
              and (usr / "share/libfoo/data.txt").exists())
        code, out = run(client, "-y", "autoremove")
        check("autoremove removes orphan", code == 0
              and not (usr / "share/libfoo").exists()
              and "libfoo" not in aircake.load_db())
        code, out = run(client, "autoremove")
        check("autoremove nothing left", code == 0 and "Nothing" in out)
        code, out = run(client, "outdated")
        check("outdated clean", code == 0 and "up to date" in out)

        # ---- local .airp file install (docs/airp.md)
        airp_payload = {"bin/airpdemo": b"#!/bin/sh\necho airp\n"}
        airp_meta = {"format": 2, "name": "airpdemo", "version": "1.2.0",
                     "release": 1, "arch": ["any"], "license": "MIT",
                     "description": "airp test package", "requires": {},
                     "sha256": tree_hash(airp_payload)}
        airp_path = root / "airpdemo-1.2.0.airp"
        with zipfile.ZipFile(airp_path, "w") as zf:
            zf.writestr("package.json", json.dumps(airp_meta, indent=2) + "\n")
            for rel, content in airp_payload.items():
                info = zipfile.ZipInfo(f"files/{rel}")
                info.external_attr = 0o755 << 16
                zf.writestr(info, content)
        code, out = run(client, "install", str(airp_path))
        check(".airp installs", code == 0 and (usr / "bin/airpdemo").exists()
              and os.access(usr / "bin/airpdemo", os.X_OK))
        check(".airp db record", aircake.load_db()["airpdemo"]["source"]
              == f"airp:{airp_path}")
        # tampered payload hash is refused, old install kept
        bad_meta = dict(airp_meta, version="1.2.1", sha256="0" * 64)
        bad_path = root / "airpdemo-1.2.1.airp"
        with zipfile.ZipFile(bad_path, "w") as zf:
            zf.writestr("package.json", json.dumps(bad_meta) + "\n")
            zf.writestr("files/bin/airpdemo", b"#!/bin/sh\necho evil\n")
        code, out = run(client, "install", str(bad_path))
        check(".airp hash mismatch refused", code != 0 and "hash mismatch" in out
              and aircake.load_db()["airpdemo"]["version"] == "1.2.0")
        code, out = run(client, "remove", "airpdemo")
        check(".airp remove", code == 0 and not (usr / "bin/airpdemo").exists())

        # ---- system-scope .airp with a files/ symlink (issue #48)
        system_target = root / "usr/share/symdemo/data.txt"
        system_target.parent.mkdir(parents=True, exist_ok=True)
        system_target.write_text("target stays\n")
        sym_payload = {"usr/share/symdemo/note.txt": b"note\n"}
        sym_meta = {"format": 2, "name": "symdemo", "version": "1.0.0",
                    "release": 1, "arch": ["any"], "license": "MIT",
                    "description": "system symlink test package", "requires": {},
                    "scope": "system", "sha256": tree_hash(sym_payload)}
        sym_airp = root / "symdemo-1.0.0.airp"
        with zipfile.ZipFile(sym_airp, "w") as zf:
            zf.writestr("package.json", json.dumps(sym_meta, indent=2) + "\n")
            info = zipfile.ZipInfo("files/usr/share/symdemo/note.txt")
            info.external_attr = 0o644 << 16
            zf.writestr(info, sym_payload["usr/share/symdemo/note.txt"])
            link_info = zipfile.ZipInfo("files/usr/bin/symdemo")
            link_info.external_attr = 0o120777 << 16
            zf.writestr(link_info, "../share/symdemo/data.txt")
        code, out = run(client, "install", str(sym_airp))
        sym_link = root / "usr/bin/symdemo"
        check("system-scope .airp symlink installs", code == 0
              and sym_link.is_symlink()
              and os.readlink(sym_link) == "../share/symdemo/data.txt"
              and system_target.exists())
        sym_db = aircake.load_db().get("symdemo", {})
        check("symlink db record separate from files",
              sym_db.get("links") == [{"path": str(sym_link), "kind": "symlink",
                                       "target": "../share/symdemo/data.txt"}]
              and all(f["path"] != str(sym_link) for f in sym_db.get("files", []))
              and any(f["path"] == str(root / "usr/share/symdemo/note.txt")
                      for f in sym_db.get("files", [])))
        code, out = run(client, "verify", "symdemo")
        check("verify accepts recorded symlink", code == 0 and "symdemo: ok" in out)
        sym_link.unlink()
        os.symlink("../share/symdemo/other.txt", sym_link)
        code, out = run(client, "verify", "symdemo")
        check("verify fails changed symlink target", code != 0 and "changed" in out)
        sym_link.unlink()
        os.symlink("../share/symdemo/data.txt", sym_link)
        code, out = run(client, "remove", "symdemo")
        check("remove deletes only the symlink", code == 0
              and not os.path.lexists(sym_link)
              and system_target.exists()
              and system_target.read_text() == "target stays\n"
              and "symdemo" not in aircake.load_db())

        # ---- escaping archive symlinks are refused
        bad_link_meta = {"format": 2, "name": "badlink", "version": "1.0.0",
                         "release": 1, "arch": ["any"], "license": "MIT",
                         "description": "escaping symlink", "requires": {},
                         "scope": "system", "sha256": tree_hash({})}
        bad_link_airp = root / "badlink-1.0.0.airp"
        with zipfile.ZipFile(bad_link_airp, "w") as zf:
            zf.writestr("package.json", json.dumps(bad_link_meta, indent=2) + "\n")
            info = zipfile.ZipInfo("files/usr/bin/badlink")
            info.external_attr = 0o120777 << 16
            zf.writestr(info, "../../../etc/passwd")
        code, out = run(client, "install", str(bad_link_airp))
        check("archive symlink escaping root refused", code != 0
              and "escapes install root" in out
              and not os.path.lexists(root / "usr/bin/badlink")
              and "badlink" not in aircake.load_db())
        bad_abs_meta = {"format": 2, "name": "badabs", "version": "1.0.0",
                        "release": 1, "arch": ["any"], "license": "MIT",
                        "description": "absolute escaping symlink", "requires": {},
                        "scope": "local", "sha256": tree_hash({})}
        bad_abs_airp = root / "badabs-1.0.0.airp"
        with zipfile.ZipFile(bad_abs_airp, "w") as zf:
            zf.writestr("package.json", json.dumps(bad_abs_meta, indent=2) + "\n")
            info = zipfile.ZipInfo("files/bin/badabs")
            info.external_attr = 0o120777 << 16
            zf.writestr(info, "/etc/passwd")
        code, out = run(client, "install", str(bad_abs_airp))
        check("absolute symlink outside local root refused", code != 0
              and "escapes install root" in out
              and not os.path.lexists(usr / "bin/badabs")
              and "badabs" not in aircake.load_db())

        # ---- no-clobber protects unowned symlinks too
        unowned_link = usr / "bin/unowned-link"
        unowned_link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink("unowned-target", unowned_link)
        clash_link_meta = {"format": 2, "name": "clashlink", "version": "1.0.0",
                           "release": 1, "arch": ["any"], "license": "MIT",
                           "description": "unowned link clash", "requires": {},
                           "scope": "local", "sha256": tree_hash({})}
        clash_link_airp = root / "clashlink-1.0.0.airp"
        with zipfile.ZipFile(clash_link_airp, "w") as zf:
            zf.writestr("package.json", json.dumps(clash_link_meta, indent=2) + "\n")
            info = zipfile.ZipInfo("files/bin/unowned-link")
            info.external_attr = 0o120777 << 16
            zf.writestr(info, "new-target")
        code, out = run(client, "install", str(clash_link_airp))
        check("unowned symlink not clobbered", code != 0
              and "refusing to overwrite" in out
              and unowned_link.is_symlink()
              and os.readlink(unowned_link) == "unowned-target")

        # ---- external .airp url entry (index on Bitbucket, file on Releases)
        big_payload = {"bin/bigpkg": b"#!/bin/sh\necho big\n"}
        big_meta = {"format": 2, "name": "bigpkg", "version": "3.0.0",
                    "release": 1, "arch": ["any"], "license": "MIT",
                    "description": "external airp test", "requires": {},
                    "sha256": tree_hash(big_payload)}
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("package.json", json.dumps(big_meta, indent=2) + "\n")
            info = zipfile.ZipInfo("files/bin/bigpkg")
            info.external_attr = 0o755 << 16
            zf.writestr(info, big_payload["bin/bigpkg"])
        big_bytes = buf.getvalue()
        big_url = ("https://github.com/OpenFiddles/flairium-packages"
                   "/releases/download/bigpkg-3.0.0/bigpkg-3.0.0.airp")
        big_entry = {k: big_meta[k] for k in
                     ("format", "name", "version", "release", "arch",
                      "license", "description", "requires")}
        big_entry.update({"url": big_url, "size": len(big_bytes),
                          "sha256": hashlib.sha256(big_bytes).hexdigest()})
        url_client = FakeClient({aircake.DEFAULT_INDEX: {"bigpkg": big_entry}},
                                {big_url: big_bytes})
        run(url_client, "update")
        code, out = run(url_client, "install", "bigpkg")
        check("url .airp installs", code == 0 and (usr / "bin/bigpkg").exists()
              and os.access(usr / "bin/bigpkg", os.X_OK))
        check("url .airp db record", aircake.load_db()["bigpkg"]["url"] == big_url
              and aircake.load_db()["bigpkg"]["archive_sha256"]
              == hashlib.sha256(big_bytes).hexdigest())
        code, out = run(url_client, "info", "bigpkg")
        check("info shows url", code == 0 and big_url in out)
        run(url_client, "remove", "bigpkg")
        # tampered download / wrong pinned hash refused, nothing placed
        bad_entry = dict(big_entry, sha256="0" * 64)
        bad_url_client = FakeClient({aircake.DEFAULT_INDEX: {"bigpkg": bad_entry}},
                                    {big_url: big_bytes})
        run(bad_url_client, "update")
        code, out = run(bad_url_client, "install", "bigpkg")
        check("url hash mismatch refused", code != 0 and "hash mismatch" in out
              and not (usr / "bin/bigpkg").exists())
        # size mismatch refused
        size_entry = dict(big_entry, size=len(big_bytes) + 1)
        size_client = FakeClient({aircake.DEFAULT_INDEX: {"bigpkg": size_entry}},
                                 {big_url: big_bytes})
        run(size_client, "update")
        code, out = run(size_client, "install", "bigpkg")
        check("url size mismatch refused", code != 0 and "size mismatch" in out)
        # url entries must be https .airp with a pinned hash
        for label, entry in (
            ("http url refused", dict(big_entry, url="http://example.com/x.airp")),
            ("non-airp url refused", dict(big_entry, url="https://example.com/x.zip")),
            ("hashless url refused", {k: v for k, v in big_entry.items()
                                      if k != "sha256"}),
        ):
            try:
                aircake.normalize_meta(entry); check(label, False)
            except ValueError:
                check(label, True)

        # ---- index builder emits format 2 + tree hash
        repo = root / "packages-repo"
        folder = repo / "packages/hello"
        folder.mkdir(parents=True)
        (folder / "package.json").write_text(json.dumps(
            {"format": 2, "name": "hello", "version": "1.0.0", "arch": ["any"],
             "license": "MIT", "requires": {}}))
        (folder / "files/bin").mkdir(parents=True)
        (folder / "files/bin/hello").write_text("#!/bin/sh\necho hi\n")
        code, out = run(client, "index", "--root", str(repo))
        built = json.loads((repo / "index.json").read_text())
        check("index builder format 2", code == 0 and built["format"] == 2
              and built["packages"]["hello"]["sha256"] == aircake.tree_hash_dir(folder)
              and built["packages"]["hello"]["license"] == "MIT")
        stub = repo / "packages/bigpkg"
        stub.mkdir(parents=True)
        (stub / "package.json").write_text(json.dumps(
            {"format": 2, "name": "bigpkg", "version": "3.0.0", "arch": ["any"],
             "license": "MIT", "requires": {}, "url": big_url,
             "sha256": hashlib.sha256(big_bytes).hexdigest(),
             "size": len(big_bytes)}))
        code, out = run(client, "index", "--root", str(repo))
        built = json.loads((repo / "index.json").read_text())
        check("index builder url entry", code == 0
              and built["packages"]["bigpkg"]["url"] == big_url
              and built["packages"]["bigpkg"]["sha256"]
              == hashlib.sha256(big_bytes).hexdigest()
              and built["packages"]["bigpkg"]["size"] == len(big_bytes)
              and "source" not in built["packages"]["bigpkg"])

    test_real_system_scope()
    test_signed_index()
    test_lock_and_journal()
    test_receipts()
    test_why()
    test_doctor()
    test_snapshot()
    test_hold()
    test_tree()
    test_files()
    test_rdepends()
    test_twins()
    test_history()
    test_licenses()
    test_owns()
    test_find()
    test_mark()
    test_export()
    test_import()
    test_provides()
    test_conflicts()
    test_cycles()
    test_leaves()
    test_age()
    test_stats()
    test_origins()
    test_arches()
    test_rescue_card()
    test_size()
    test_free_space()
    test_dry_run()
    test_repair()
    test_downgrade()

    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILURE(S): {', '.join(FAILURES)}")
        return 1
    print("all aircake tests passed")
    return 0

def test_real_system_scope():
    """Real system-scope install/remove: hand-made .airp, scratch root, no mocks."""
    old = {k: os.environ.get(k) for k in ("AIRCAKE_ROOT", "AIRCAKE_CONF", "AIRCAKE_INDEX")}
    os.environ.pop("AIRCAKE_INDEX", None)
    os.environ.pop("AIRCAKE_CONF", None)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            root = Path(tmp)
            payload = {
                "usr/bin/sysdemo": b"#!/bin/sh\necho system demo\n",
                "usr/share/sysdemo/data.txt": b"system data\n",
            }
            meta = {
                "format": 2, "name": "sysdemo", "version": "1.0.0", "release": 1,
                "arch": ["any"], "license": "MIT",
                "description": "system scope test package",
                "requires": {}, "conflicts": [], "provides": [],
                "scope": "system", "sha256": tree_hash(payload),
            }
            airp = root / "sysdemo-1.0.0.airp"
            with zipfile.ZipFile(airp, "w") as zf:
                zf.writestr("package.json", json.dumps(meta, indent=2) + "\n")
                for rel, content in payload.items():
                    info = zipfile.ZipInfo(f"files/{rel}")
                    info.external_attr = (0o755 if rel.startswith("usr/bin/") else 0o644) << 16
                    zf.writestr(info, content)
            code, out = run(None, "init")
            check("system-scope scratch root init", code == 0)
            code, out = run(None, "install", str(airp))
            bin_path = root / "usr/bin/sysdemo"
            data_path = root / "usr/share/sysdemo/data.txt"
            check("system-scope installs under /usr", code == 0
                  and bin_path.is_file() and data_path.is_file()
                  and bin_path.read_bytes() == payload["usr/bin/sysdemo"]
                  and data_path.read_bytes() == payload["usr/share/sysdemo/data.txt"]
                  and not (root / "usr/local/usr").exists())
            check("system-scope binary is executable", os.access(bin_path, os.X_OK))
            rec = aircake.load_db().get("sysdemo", {})
            owned = {f["path"]: f for f in rec.get("files", [])}
            check("system-scope ownership recorded", rec.get("scope") == "system"
                  and set(owned) == {str(bin_path), str(data_path)}
                  and all(f["sha256"] == hashlib.sha256(Path(p).read_bytes()).hexdigest()
                          for p, f in owned.items()))
            code, out = run(None, "verify", "sysdemo")
            check("system-scope verify ok", code == 0 and "sysdemo: ok" in out)
            code, out = run(None, "remove", "sysdemo")
            check("system-scope remove cleans root", code == 0
                  and not bin_path.exists() and not data_path.exists()
                  and not (root / "usr").exists()
                  and "sysdemo" not in aircake.load_db())
            unsigned_meta = dict(meta, version="1.0.1")
            unsigned_meta.pop("sha256", None)
            unsigned_airp = root / "sysdemo-1.0.1.airp"
            with zipfile.ZipFile(unsigned_airp, "w") as zf:
                zf.writestr("package.json", json.dumps(unsigned_meta, indent=2) + "\n")
                for rel, content in payload.items():
                    info = zipfile.ZipInfo(f"files/{rel}")
                    info.external_attr = (0o755 if rel.startswith("usr/bin/") else 0o644) << 16
                    zf.writestr(info, content)
            code, out = run(None, "install", str(unsigned_airp))
            check("unsigned system-scope package refused", code != 0
                  and "unsigned" in out and not bin_path.exists()
                  and not data_path.exists())
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

def test_signed_index():
    """Real minisign signature: good index accepted, tampered/missing/other-key refused."""
    old = {k: os.environ.get(k) for k in ("AIRCAKE_ROOT", "AIRCAKE_CONF", "AIRCAKE_INDEX")}
    os.environ.pop("AIRCAKE_CONF", None)
    os.environ.pop("AIRCAKE_INDEX", None)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            root = tmp / "root"
            root.mkdir()
            os.environ["AIRCAKE_ROOT"] = str(root)
            keys = tmp / "keys"
            sec1, pub1 = keys / "one.key", keys / "one.pub"
            sec2, pub2 = keys / "two.key", keys / "two.pub"
            code, out = run(None, "keygen", "--secret", str(sec1), "--public", str(pub1))
            check("signed: keygen key 1", code == 0 and sec1.is_file() and pub1.is_file())
            code, out = run(None, "keygen", "--secret", str(sec2), "--public", str(pub2))
            check("signed: keygen key 2", code == 0 and sec2.is_file() and pub2.is_file())
            key1 = aircake.load_trusted_key_file(pub1)
            key2 = aircake.load_trusted_key_file(pub2)

            # Hand-made packages repo, index built and signed by the real command.
            repo = tmp / "repo"
            folder = repo / "packages/hello"
            folder.mkdir(parents=True)
            (folder / "package.json").write_text(json.dumps(
                {"format": 2, "name": "hello", "version": "1.0.0", "arch": ["any"],
                 "license": "MIT", "requires": {}}))
            (folder / "files/bin").mkdir(parents=True)
            (folder / "files/bin/hello").write_text("#!/bin/sh\necho hi\n")
            code, out = run(None, "index", "--root", str(repo), "--sign", "--key", str(sec1))
            index_file = repo / "index.json"
            sig_file = repo / "index.json.minisig"
            check("signed: index --sign writes .minisig", code == 0
                  and index_file.is_file() and sig_file.is_file()
                  and len(sig_file.read_text().splitlines()) == 4
                  and "Signed" in out and key1["key_id_hex"] in out)

            trusted_dir = root / "etc/aircake/trusted-keys"
            trusted_dir.mkdir(parents=True)
            pub_final = trusted_dir / "one.pub"
            pub_final.write_text(pub1.read_text())

            class FileClient(aircake.ForgeClient):
                """Reads real index/signature files from disk; no network."""
                def __init__(self, folders, main_spec):
                    self.folders = folders
                    self.main_spec = main_spec
                    self.config = {}
                def index_spec(self):
                    return self.main_spec
                def fetch_index_bytes(self, spec):
                    folder = self.folders.get(spec)
                    if folder is None:
                        raise ValueError(f"no fixture index for {spec}")
                    return (folder / "index.json").read_bytes()
                def fetch_index_signature(self, spec):
                    folder = self.folders.get(spec)
                    if folder is None:
                        raise ValueError(f"no fixture index for {spec}")
                    path = folder / "index.json.minisig"
                    if not path.exists():
                        raise FileNotFoundError(str(path))
                    return path.read_bytes()
                def _get(self, url, host="generic"):
                    raise ValueError(f"no network in test: {url}")

            spec = "https://example.invalid/index.json"
            client = FileClient({spec: repo}, spec)

            code, out = run(client, "keys")
            check("signed: keys lists the trusted key", code == 0
                  and key1["key_id_hex"] in out and str(pub_final) in out)
            code, out = run(client, "update")
            check("signed: valid signed index accepted", code == 0
                  and "1 package" in out)
            code, out = run(client, "list")
            check("signed: good index lists package", code == 0 and "hello" in out)

            # Tampered index bytes, signature left unchanged.
            original = index_file.read_bytes()
            tampered = json.loads(original)
            tampered["packages"]["hello"]["version"] = "9.9.9"
            index_file.write_text(json.dumps(tampered, indent=2) + "\n")
            code, out = run(client, "--refresh", "list")
            check("signed: tampered index refused", code != 0
                  and "source 'main'" in out and spec in out
                  and "bad Ed25519 signature" in out and "hello" not in out)
            index_file.write_bytes(original)

            # Missing signature file.
            sig_backup = sig_file.read_bytes()
            sig_file.unlink()
            code, out = run(client, "--refresh", "list")
            check("signed: missing signature refused", code != 0
                  and "source 'main'" in out and spec in out
                  and "signature is missing" in out)
            sig_file.write_bytes(sig_backup)

            # Signature made by a different key (key 2 is not trusted).
            other_secret = aircake.load_minisign_secret_key(sec2)
            sig_file.write_text(aircake.sign_index_bytes(
                original, other_secret, file_name="index.json"))
            code, out = run(client, "--refresh", "list")
            check("signed: untrusted key refused", code != 0
                  and "source 'main'" in out and "not trusted" in out
                  and key2["key_id_hex"] in out)
            sig_file.write_bytes(sig_backup)
            code, out = run(client, "--refresh", "list")
            check("signed: good index accepted again", code == 0 and "hello" in out)

            # trusted_key= in /etc/aircake.conf pins the main mirror key.
            pub_final.unlink()
            config = root / "etc/aircake.conf"
            config.parent.mkdir(parents=True, exist_ok=True)
            config.write_text(f"index = {spec}\ntrusted_key = {pub1}\n")
            code, out = run(client, "--refresh", "list")
            check("signed: config trusted_key pin accepts good index", code == 0
                  and "hello" in out)
            config.write_text(f"index = {spec}\ntrusted_key = {pub2}\n")
            code, out = run(client, "--refresh", "list")
            check("signed: config pin for wrong key refused", code != 0
                  and "source 'main'" in out and "not trusted" in out
                  and key1["key_id_hex"] in out)

            # Per-source pin: main pinned to key 1, extra source pinned to key 2.
            config.write_text(f"index = {spec}\ntrusted_key = {pub1}\n")
            repo2 = tmp / "repo2"
            folder2 = repo2 / "packages/second"
            folder2.mkdir(parents=True)
            (folder2 / "package.json").write_text(json.dumps(
                {"format": 2, "name": "second", "version": "1.0.0", "arch": ["any"],
                 "license": "MIT", "requires": {}}))
            (folder2 / "files/bin").mkdir(parents=True)
            (folder2 / "files/bin/second").write_text("#!/bin/sh\necho second\n")
            code, out = run(None, "index", "--root", str(repo2), "--sign", "--key", str(sec2))
            check("signed: second index signed by key 2", code == 0 and key2["key_id_hex"] in out)
            extra_spec = "https://example.invalid/extra/index.json"
            client.folders[extra_spec] = repo2
            code, out = run(client, "source", "add", extra_spec, "--name", "extras",
                            "--trusted-key", str(pub2), "--enable")
            check("signed: source add --trusted-key pins key", code == 0
                  and "Pinned trusted key" in out)
            code, out = run(client, "keys")
            check("signed: keys shows the per-source pin", code == 0
                  and key2["key_id_hex"] in out and "source extras" in out)
            code, out = run(client, "--refresh", "list")
            check("signed: per-source pins verify both indexes", code == 0
                  and "hello" in out and "second" in out and "[extras]" in out)
            sources_path = root / "etc/aircake/sources.json"
            sources_data = json.loads(sources_path.read_text())
            for source in sources_data["sources"]:
                if source["name"] == "extras":
                    source["trusted_key"] = str(pub1)
            sources_path.write_text(json.dumps(sources_data))
            code, out = run(client, "--refresh", "list")
            check("signed: wrong per-source pin refused (no cache fallback)", code != 0
                  and "source 'extras'" in out and "not trusted" in out
                  and "second" not in out)
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

def test_lock_and_journal():
    """Writer lock (live/stale) and crash-safe journal recovery, no mocks."""
    old = {k: os.environ.get(k) for k in ("AIRCAKE_ROOT", "AIRCAKE_CONF", "AIRCAKE_INDEX")}
    os.environ.pop("AIRCAKE_INDEX", None)
    os.environ.pop("AIRCAKE_CONF", None)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            os.environ["AIRCAKE_ROOT"] = tmp

            def make_airp(name, version, files):
                path = root / f"{name}-{version}.airp"
                meta = {"format": 2, "name": name, "version": version,
                        "release": 1, "arch": ["any"], "license": "MIT",
                        "description": f"{name} test", "requires": {}}
                with zipfile.ZipFile(path, "w") as zf:
                    zf.writestr("package.json", json.dumps(meta, indent=2) + "\n")
                    for rel, content in files.items():
                        info = zipfile.ZipInfo(f"files/{rel}")
                        info.external_attr = 0o755 << 16
                        zf.writestr(info, content if isinstance(content, bytes)
                                    else content.encode())
                return path

            code, out = run(None, "init")
            lock_path = aircake.paths()["writer_lock"]
            journal_path = aircake.paths()["journal"]
            txn_dir = aircake.paths()["transaction_dir"]
            check("lock: init releases writer lock", code == 0
                  and not lock_path.exists())

            lockdemo = make_airp("lockdemo", "1.0.0",
                                 {"bin/lockdemo": "#!/bin/sh\necho lock\n"})
            lock_target = root / "usr/local/bin/lockdemo"

            live = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
            try:
                lock_path.write_text(json.dumps(
                    {"pid": live.pid, "started_at": time.time()}) + "\n")
                code, out = run(None, "install", str(lockdemo))
                check("lock: live PID refuses second writer", code != 0
                      and "holds the writer lock" in out
                      and f"PID {live.pid}" in out
                      and lock_path.exists() and not lock_target.exists())
            finally:
                live.terminate()
                live.wait(timeout=5)

            dead = subprocess.Popen([sys.executable, "-c", "pass"])
            dead.wait(timeout=5)
            lock_path.write_text(json.dumps(
                {"pid": dead.pid, "started_at": time.time()}) + "\n")
            code, out = run(None, "install", str(lockdemo))
            check("lock: dead PID stale lock recovered", code == 0
                  and "Recovered stale writer lock" in out
                  and lock_target.exists() and not lock_path.exists())

            lock_path.write_text(json.dumps(
                {"pid": os.getpid(),
                 "started_at": time.time() - aircake.LOCK_STALE_SECONDS - 10}) + "\n")
            code, out = run(None, "remove", "lockdemo")
            check("lock: old stale lock recovered", code == 0
                  and "Recovered stale writer lock" in out
                  and not lock_target.exists() and not lock_path.exists())

            # ---- interrupted transaction journal is rolled back on next run
            jrn = make_airp("jrn", "1.0.0", {"bin/jrn": "old content\n"})
            code, out = run(None, "install", str(jrn))
            target = root / "usr/local/bin/jrn"
            db_path = aircake.paths()["db"]
            check("journal: baseline install", code == 0
                  and target.read_text() == "old content\n")
            txn_dir.mkdir(parents=True, exist_ok=True)
            backup_target = txn_dir / "backup-0"
            backup_target.write_text("old content\n")
            db_backups = []
            for i, (label, path) in enumerate((
                    ("db", db_path), ("manifest", aircake.paths()["manifest"]),
                    ("compat_lock", aircake.paths()["lock"]),
                    ("package_meta", aircake.paths()["packages"] / "jrn/package.json"))):
                if path.exists():
                    backup = txn_dir / f"db-backup-{i}-{label}"
                    backup.write_bytes(path.read_bytes())
                    db_backups.append({"path": str(path), "backup": str(backup)})
                else:
                    db_backups.append({"path": str(path), "backup": None})
            # Simulate a power cut after the destination file changed but
            # before the database committed.
            target.write_text("half new\n")
            db_data = json.loads(db_path.read_text())
            db_data["packages"]["jrn"]["version"] = "9.9.9"
            db_path.write_text(json.dumps(db_data, indent=2) + "\n")
            journal = {
                "format": 1, "id": "test-rollback", "pid": os.getpid(),
                "started_at": time.time(), "phase": "prepared", "package": "jrn",
                "actions": [{
                    "target": str(target), "kind": "file",
                    "staged": str(root / "missing-staged"), "mode": 0o755,
                    "link": None, "prune_stop": None,
                    "backup": {"kind": "file", "path": str(backup_target)},
                }],
                "created_dirs": [],
                "db_change": {"file": str(db_path), "package": "jrn",
                              "old_version": "1.0.0", "new_version": "9.9.9",
                              "record": {}},
                "db_backups": db_backups,
                "package_dir": {"path": str(aircake.paths()["packages"] / "jrn"),
                                "created": False},
            }
            journal_path.write_text(json.dumps(journal, indent=2) + "\n")
            code, out = run(None, "installed")
            check("journal: interrupted transaction rolled back on next run",
                  code == 0 and "rolled back incomplete install of jrn" in out
                  and target.read_text() == "old content\n"
                  and aircake.load_db()["jrn"]["version"] == "1.0.0"
                  and not journal_path.exists() and not txn_dir.exists()
                  and not lock_path.exists())

            # ---- committed journal is kept and cleaned up
            txn_dir.mkdir(parents=True, exist_ok=True)
            backup_target = txn_dir / "backup-0"
            backup_target.write_text("old content\n")
            target.write_text("committed new\n")
            committed = dict(journal, id="test-commit", phase="committed",
                             db_backups=[],
                             actions=[dict(journal["actions"][0],
                                           backup={"kind": "file",
                                                   "path": str(backup_target)})])
            journal_path.write_text(json.dumps(committed, indent=2) + "\n")
            code, out = run(None, "installed")
            check("journal: committed journal kept and cleaned up",
                  code == 0 and "kept committed install of jrn" in out
                  and target.read_text() == "committed new\n"
                  and not journal_path.exists() and not txn_dir.exists())

            # ---- same-process failure still rolls back files and database
            failpkg_v1 = make_airp("failpkg", "1.0.0", {"bin/failpkg": "v1\n"})
            failpkg_v2 = make_airp("failpkg", "2.0.0", {"bin/failpkg": "v2\n"})
            code, out = run(None, "install", str(failpkg_v1))
            check("rollback: baseline v1 install", code == 0)
            original_save_db = aircake.save_db

            def boom(packages):
                raise RuntimeError("simulated database write failure")

            aircake.save_db = boom
            try:
                code, out = run(None, "install", str(failpkg_v2))
            finally:
                aircake.save_db = original_save_db
            fail_target = root / "usr/local/bin/failpkg"
            check("rollback: same-process failure restores old files and db",
                  code != 0 and "simulated database write failure" in out
                  and fail_target.read_text() == "v1\n"
                  and aircake.load_db()["failpkg"]["version"] == "1.0.0"
                  and not journal_path.exists() and not txn_dir.exists()
                  and not lock_path.exists())
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

def test_receipts():
    """Ember Receipts: install/remove append a hash chain; tampering is caught."""
    old = {k: os.environ.get(k) for k in ("AIRCAKE_ROOT", "AIRCAKE_CONF", "AIRCAKE_INDEX")}
    os.environ.pop("AIRCAKE_INDEX", None)
    os.environ.pop("AIRCAKE_CONF", None)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            root = Path(tmp)
            code, out = run(None, "receipt")
            check("receipts: empty history is friendly",
                  code == 0 and "No Ember Receipts yet" in out)
            payload = {"bin/rcptdemo": b"#!/bin/sh\necho rcpt\n"}
            meta = {"format": 2, "name": "rcptdemo", "version": "1.0.0", "release": 1,
                    "arch": ["any"], "license": "MIT", "description": "receipt demo",
                    "requires": {}, "conflicts": [], "provides": [],
                    "sha256": tree_hash(payload)}
            airp = root / "rcptdemo-1.0.0.airp"
            with zipfile.ZipFile(airp, "w") as zf:
                zf.writestr("package.json", json.dumps(meta, indent=2) + "\n")
                info = zipfile.ZipInfo("files/bin/rcptdemo")
                info.external_attr = 0o755 << 16
                zf.writestr(info, payload["bin/rcptdemo"])
            run(None, "init")
            code, out = run(None, "install", str(airp))
            check("receipts: install writes one", code == 0
                  and len(aircake.load_receipts()) == 1
                  and aircake.load_receipts()[0]["action"] == "install"
                  and aircake.load_receipts()[0]["to"] == "1.0.0")
            code, out = run(None, "remove", "rcptdemo")
            receipts = aircake.load_receipts()
            check("receipts: remove chains onto install", code == 0
                  and len(receipts) == 2 and receipts[1]["action"] == "remove"
                  and receipts[1]["from"] == "1.0.0" and receipts[1]["to"] is None
                  and receipts[1]["prev"] == receipts[0]["hash"]
                  and aircake.verify_receipts() == [])
            code, out = run(None, "receipt", "--verify")
            check("receipts: --verify ok", code == 0 and "chain ok" in out)
            code, out = run(None, "receipt", "--json", "-n", "1")
            check("receipts: --json last one", code == 0
                  and json.loads(out)[0]["action"] == "remove")
            # Tamper with history: rewrite the install version in place.
            path = aircake.paths()["receipts"]
            lines = path.read_text().splitlines()
            entry = json.loads(lines[0]); entry["to"] = "9.9.9"
            lines[0] = json.dumps(entry, sort_keys=True)
            path.write_text("\n".join(lines) + "\n")
            check("receipts: tamper detected", aircake.verify_receipts() != [])
            code, out = run(None, "receipt", "--verify")
            check("receipts: --verify refuses tampered chain",
                  code != 0 and "chain broken" in out)
            try:
                aircake.record_receipt("install", "x", None, "1.0")
                check("receipts: broken chain not extended", False)
            except ValueError:
                check("receipts: broken chain not extended", True)
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

def test_why():
    """aircake why: explicit vs dependency chains, provides, orphans."""
    old = {k: os.environ.get(k) for k in ("AIRCAKE_ROOT", "AIRCAKE_CONF", "AIRCAKE_INDEX")}
    os.environ.pop("AIRCAKE_INDEX", None)
    os.environ.pop("AIRCAKE_CONF", None)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            aircake.save_db({
                "flair-notes": {"version": "1.0.0", "reason": "explicit",
                                "requires": {"libember": ""}, "provides": []},
                "libember": {"version": "2.0.0", "reason": "dependency",
                             "requires": {"ember-core": ""}, "provides": []},
                "ember-core-pkg": {"version": "3.0.0", "reason": "dependency",
                                   "requires": {}, "provides": ["ember-core"]},
                "leftover": {"version": "0.1.0", "reason": "dependency",
                             "requires": {}, "provides": []},
            })
            code, out = run(None, "why", "flair-notes")
            check("why: explicit says you installed it",
                  code == 0 and "yourself (explicit)" in out)
            code, out = run(None, "why", "libember")
            check("why: dependency chain to explicit root",
                  code == 0 and "Required by: flair-notes" in out
                  and "flair-notes -> libember" in out)
            code, out = run(None, "why", "ember-core", "--json")
            info = json.loads(out) if code == 0 else {}
            check("why: virtual name resolves to provider with full chain",
                  info.get("package") == "ember-core-pkg"
                  and info.get("chains") == [["flair-notes", "libember", "ember-core-pkg"]]
                  and info.get("orphan") is False)
            code, out = run(None, "why", "leftover")
            check("why: orphan flagged for autoremove",
                  code == 0 and "Nothing installed requires it" in out)
            code, out = run(None, "why", "nope")
            check("why: not installed is an error",
                  code != 0 and "not installed" in out)
            check("why: in completion commands", "why" in aircake.COMMANDS)
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

def test_doctor():
    """aircake doctor: healthy, then missing file + broken dep + orphan."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            present = os.path.join(tmp, "present.txt")
            with open(present, "w") as f:
                f.write("hi")
            aircake.save_db({
                "app": {"version": "1.0", "reason": "explicit",
                        "requires": {"lib": ""}, "provides": [],
                        "files": [{"path": present}], "links": []},
                "lib": {"version": "1.0", "reason": "dependency",
                        "requires": {}, "provides": [], "files": [], "links": []},
            })
            code, out = run(None, "doctor")
            check("doctor: healthy system passes", code == 0 and "healthy" in out)
            code, out = run(None, "doctor", "--json")
            report = json.loads(out) if code == 0 else {}
            check("doctor: --json healthy", report.get("healthy") is True
                  and report.get("errors") == 0)
            aircake.save_db({
                "app": {"version": "1.0", "reason": "explicit",
                        "requires": {"gone-lib": ""}, "provides": [],
                        "files": [{"path": os.path.join(tmp, "missing.txt")}],
                        "links": []},
                "leftover": {"version": "0.1", "reason": "dependency",
                             "requires": {}, "provides": [], "files": [], "links": []},
            })
            code, out = run(None, "doctor")
            check("doctor: problems fail loudly, orphan is only a warning",
                  code != 0 and "missing" in out and "gone-lib" in out
                  and "[warn] orphans" in out and "changed nothing" in out)
            check("doctor: in completion commands", "doctor" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old

def test_snapshot():
    """aircake snapshot: save, match, then added/removed/changed diff."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            aircake.save_db({
                "app": {"version": "1.0", "reason": "explicit",
                        "requires": {}, "provides": []},
                "lib": {"version": "2.0", "reason": "dependency",
                        "requires": {}, "provides": []},
            })
            code, out = run(None, "snapshot", "--json")
            snap = json.loads(out) if code == 0 else {}
            check("snapshot: format + packages, no file paths leaked",
                  snap.get("format") == "aircake-snapshot-1"
                  and snap.get("packages", {}).get("app", {}).get("version") == "1.0"
                  and "files" not in out)
            saved = os.path.join(tmp, "mine.json")
            with open(saved, "w") as f:
                f.write(out)
            code, out = run(None, "snapshot", "--check", saved)
            check("snapshot: unchanged system matches",
                  code == 0 and "matches" in out)
            aircake.save_db({
                "app": {"version": "1.1", "reason": "explicit",
                        "requires": {}, "provides": []},
                "newpkg": {"version": "0.1", "reason": "explicit",
                           "requires": {}, "provides": []},
            })
            code, out = run(None, "snapshot", "--check", saved)
            check("snapshot: diff shows added/removed/changed and fails",
                  code != 0 and "+ newpkg" in out and "- lib" in out
                  and "~ app 1.0 -> 1.1" in out)
            code, out = run(None, "snapshot", "--check", os.path.join(tmp, "nope.json"))
            check("snapshot: unreadable file is an error",
                  code != 0 and "cannot read snapshot" in out)
            check("snapshot: in completion commands", "snapshot" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old

def test_hold():
    """aircake hold: pin with reason, list, release; errors stay honest."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            aircake.save_db({
                "app": {"version": "1.0", "reason": "explicit",
                        "requires": {}, "provides": []},
            })
            code, out = run(None, "hold")
            check("hold: empty list is friendly", code == 0 and "No packages are held" in out)
            code, out = run(None, "hold", "app", "--reason", "new one breaks my theme")
            check("hold: pinning reports version + release hint",
                  code == 0 and "app 1.0 held" in out and "--release" in out)
            code, out = run(None, "hold", "--json")
            holds = json.loads(out) if code == 0 else {}
            check("hold: --json lists pin with reason + version",
                  holds.get("app", {}).get("reason") == "new one breaks my theme"
                  and holds.get("app", {}).get("version") == "1.0")
            code, out = run(None, "hold", "ghost")
            check("hold: uninstalled package is an error",
                  code != 0 and "not installed" in out)
            code, out = run(None, "hold", "app", "--release")
            check("hold: release unpins", code == 0 and "released" in out
                  and "hold" not in aircake.load_db()["app"])
            code, out = run(None, "hold", "app", "--release")
            check("hold: releasing twice is a no-op, not an error",
                  code == 0 and "was not held" in out)
            check("hold: in completion commands", "hold" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old

def test_tree():
    """aircake tree: recursion, provides, missing, cycle, depth, roots."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            aircake.save_db({
                "app": {"version": "1.0", "reason": "explicit",
                        "requires": {"foo-api": "", "gone": ""}, "provides": []},
                "libfoo": {"version": "2.0", "reason": "dependency",
                           "requires": {"helper": ""}, "provides": ["foo-api"],
                           "hold": {"reason": "pin", "time": 1, "version": "2.0"}},
                "helper": {"version": "0.5", "reason": "dependency",
                           "requires": {"libfoo": ""}, "provides": []},
            })
            code, out = run(None, "tree", "app")
            check("tree: recursive with provides + held + missing + cycle",
                  code == 0 and "app 1.0" in out
                  and "libfoo 2.0 (provides foo-api) (held)" in out
                  and "gone (missing" in out and "(cycle" in out)
            code, out = run(None, "tree", "app", "--depth", "1")
            check("tree: --depth 1 stops with ellipsis, no grandchildren",
                  code == 0 and "…" in out and "helper" not in out)
            code, out = run(None, "tree", "--json")
            tree = json.loads(out) if code == 0 else {}
            roots = [r["package"] for r in tree.get("roots", [])]
            check("tree: no pkg roots at explicit packages only",
                  roots == ["app"])
            code, out = run(None, "tree", "ghost")
            check("tree: uninstalled package is an error",
                  code != 0 and "not installed" in out)
            check("tree: in completion commands", "tree" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old

def test_files():
    """aircake files: owned paths, link targets, missing, provides, json."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            here = os.path.join(tmp, "usr", "bin", "app")
            os.makedirs(os.path.dirname(here))
            with open(here, "w") as fh:
                fh.write("hi")
            gone = os.path.join(tmp, "usr", "share", "app.txt")
            link = os.path.join(tmp, "usr", "bin", "app-link")
            aircake.save_db({
                "app": {"version": "1.0", "reason": "explicit",
                        "requires": {}, "provides": ["app-api"],
                        "files": [{"path": gone}, {"path": here}],
                        "links": [{"path": link, "target": "app"}]},
                "bare": {"version": "0.1", "reason": "explicit",
                         "requires": {}, "provides": [], "files": []},
            })
            code, out = run(None, "files", "app")
            check("files: lists paths sorted, link target, missing marked",
                  code == 0 and "app 1.0 — 3 path(s)" in out
                  and f"{link} -> app" in out and f"{gone} (missing)" in out
                  and out.index(here) < out.index(link) < out.index(gone))
            code, out = run(None, "files", "app-api", "--json")
            report = json.loads(out) if code == 0 else {}
            check("files: virtual name resolves via provides, json shape",
                  report.get("package") == "app" and report.get("count") == 3
                  and [f["present"] for f in report.get("files", [])]
                  == [True, False, False])
            code, out = run(None, "files", "bare")
            check("files: no recorded files is friendly, not an error",
                  code == 0 and "owns no recorded files" in out)
            code, out = run(None, "files", "ghost")
            check("files: uninstalled package is an error",
                  code != 0 and "not installed" in out)
            check("files: in completion commands", "files" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old

def test_rdepends():
    """aircake rdepends: direct/transitive/explicit, provides, removable."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            aircake.save_db({
                "app": {"version": "1.0", "reason": "explicit",
                        "requires": {"mid": ""}, "provides": []},
                "mid": {"version": "1.0", "reason": "dependency",
                        "requires": {"lib-api": ""}, "provides": []},
                "libfoo": {"version": "2.0", "reason": "dependency",
                           "requires": {}, "provides": ["lib-api"]},
                "solo": {"version": "0.1", "reason": "explicit",
                         "requires": {}, "provides": []},
            })
            code, out = run(None, "rdepends", "lib-api")
            check("rdepends: provides-aware direct + transitive + explicit blocker",
                  code == 0 and "libfoo 2.0 (provided by libfoo)" in out
                  and "Required by: mid" in out
                  and "Also breaks (through them): app" in out
                  and "Apps you chose that need it: app" in out)
            code, out = run(None, "rdepends", "libfoo", "--json")
            report = json.loads(out) if code == 0 else {}
            check("rdepends: json shape, not removable",
                  report.get("direct") == ["mid"]
                  and report.get("transitive") == ["app"]
                  and report.get("explicit_blockers") == ["app"]
                  and report.get("removable") is False)
            code, out = run(None, "rdepends", "solo")
            check("rdepends: nothing requires it = removable, friendly",
                  code == 0 and "safe to remove" in out)
            code, out = run(None, "rdepends", "ghost")
            check("rdepends: uninstalled package is an error",
                  code != 0 and "not installed" in out)
            check("rdepends: in completion commands", "rdepends" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old

def test_twins():
    """aircake twins: multi-owner paths, link vs file, self-dup, clean."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            shared = os.path.join(tmp, "usr", "bin", "shared")
            own = os.path.join(tmp, "usr", "bin", "own")
            aircake.save_db({
                "app": {"version": "1.0", "reason": "explicit", "requires": {},
                        "provides": [], "files": [{"path": shared}, {"path": own}, {"path": own}]},
                "libfoo": {"version": "2.0", "reason": "dependency", "requires": {},
                           "provides": [], "files": [],
                           "links": [{"path": shared, "target": "libfoo-real"}]},
                "solo": {"version": "0.1", "reason": "explicit", "requires": {},
                         "provides": [], "files": [{"path": os.path.join(tmp, "usr", "bin", "solo")}]},
            })
            code, out = run(None, "twins")
            check("twins: file-vs-link twin named with both owners",
                  code == 0 and "1 path(s) claimed" in out and shared in out
                  and "app" in out and "libfoo (link -> libfoo-real)" in out
                  and own not in out)
            code, out = run(None, "twins", "--json")
            report = json.loads(out) if code == 0 else {}
            check("twins: json shape, packages involved, not clean",
                  report.get("clean") is False and report.get("count") == 1
                  and report.get("packages") == ["app", "libfoo"]
                  and [o["package"] for o in report["twins"][0]["owners"]] == ["app", "libfoo"])
            aircake.save_db({
                "app": {"version": "1.0", "reason": "explicit", "requires": {},
                        "provides": [], "files": [{"path": own}, {"path": own}]},
            })
            code, out = run(None, "twins")
            check("twins: clean system (self-duplicate is not a twin) is friendly",
                  code == 0 and "No twins" in out)
            check("twins: in completion commands", "twins" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old


def test_history():
    """aircake history: one package's receipt story, even after removal."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            aircake.save_db({})
            aircake.record_receipt("install", "app", None, "1.0", "explicit")
            aircake.record_receipt("install", "libfoo", None, "2.0", "dependency")
            aircake.record_receipt("upgrade", "app", "1.0", "1.1")
            aircake.record_receipt("remove", "app", "1.1", None)
            code, out = run(None, "history", "app")
            check("history: removed package still tells its story",
                  code == 0 and "3 receipt(s), not installed now" in out
                  and "install" in out and "1.0 -> 1.1" in out
                  and "libfoo" not in out)
            code, out = run(None, "history", "app", "--json")
            report = json.loads(out) if code == 0 else {}
            check("history: json shape, chain ok, events in order",
                  report.get("count") == 3 and report.get("chain_ok") is True
                  and report.get("installed") is False
                  and [e["action"] for e in report["events"]]
                  == ["install", "upgrade", "remove"])
            aircake.save_db({"seeded": {"version": "0.9", "reason": "explicit",
                                        "requires": {}, "provides": [],
                                        "files": []}})
            code, out = run(None, "history", "seeded")
            check("history: installed with no receipts says so honestly",
                  code == 0 and "installed 0.9" in out
                  and "No receipts yet" in out)
            code, out = run(None, "history", "ghost")
            check("history: unknown package is an error, not a fake story",
                  code != 0)
            path = aircake.paths()["receipts"]
            lines = path.read_text().splitlines()
            entry = json.loads(lines[0]); entry["to"] = "9.9"
            lines[0] = json.dumps(entry, sort_keys=True)
            path.write_text("\n".join(lines) + "\n")
            code, out = run(None, "history", "app", "--json")
            report = json.loads(out) if code == 0 else {}
            check("history: tampered chain is flagged, not presented as fact",
                  report.get("chain_ok") is False
                  and bool(report.get("chain_problems")))
            check("history: in completion commands",
                  "history" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old


def test_licenses():
    """aircake licenses: grouped census, unknown flagged, empty friendly."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            base = {"version": "1.0", "reason": "explicit", "requires": {},
                    "provides": [], "files": []}
            aircake.save_db({
                "app": {**base, "license": "GPL-3.0-or-later"},
                "libfoo": {**base, "license": "MIT"},
                "libbar": {**base, "license": "MIT"},
                "mystery": {**base},
                "blank": {**base, "license": "  "},
            })
            code, out = run(None, "licenses")
            check("licenses: census groups and flags unknown honestly",
                  code == 0 and "5 installed package(s), 3 license(s)" in out
                  and "MIT: 2 (libbar, libfoo)" in out
                  and "unknown: 2 (blank, mystery)" in out
                  and "not assumed free" in out)
            code, out = run(None, "licenses", "--json")
            report = json.loads(out) if code == 0 else {}
            check("licenses: json shape, biggest group first",
                  report.get("total") == 5
                  and report.get("unknown") == ["blank", "mystery"]
                  and report["licenses"][0]["count"] == 2)
            aircake.save_db({})
            code, out = run(None, "licenses")
            check("licenses: empty system is friendly",
                  code == 0 and "nothing to census" in out)
            check("licenses: in completion commands",
                  "licenses" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old


def test_owns():
    """aircake owns: reverse lookup, twins named, unowned is honest."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            base = Path(tmp) / "usr/local"
            (base / "bin").mkdir(parents=True)
            real = base / "bin" / "hello"
            real.write_text("hi\n")
            link = base / "bin" / "hello-link"
            link.symlink_to(real)
            shared = str(base / "bin" / "shared")
            gone = str(base / "bin" / "gone")
            rec = {"version": "1.0", "reason": "explicit", "requires": {},
                   "provides": []}
            aircake.save_db({
                "hello": {**rec, "files": [{"path": str(real)},
                                           {"path": shared},
                                           {"path": gone}],
                          "links": [{"path": str(link),
                                     "target": str(real)}]},
                "other": {**rec, "version": "2.0",
                          "files": [{"path": shared}], "links": []},
            })
            code, out = run(None, "owns", str(real))
            check("owns: names the owning package and version",
                  code == 0 and f"owned by hello 1.0 (file)" in out)
            code, out = run(None, "owns", str(link), "--json")
            report = json.loads(out) if code == 0 else {}
            check("owns: link owned as itself, target shown",
                  report.get("count") == 1
                  and report["owners"][0]["kind"] == "link"
                  and report["owners"][0]["target"] == str(real)
                  and report["owners"][0]["present"] is True)
            code, out = run(None, "owns", shared)
            check("owns: shared path names both owners + twins hint",
                  code == 0 and "hello 1.0" in out and "other 2.0" in out
                  and "aircake twins" in out)
            code, out = run(None, "owns", gone)
            check("owns: recorded but missing is said plainly",
                  code == 0 and "missing on disk" in out)
            code, out = run(None, "owns", str(base / "bin" / "mine.txt"))
            check("owns: unowned path is honest and exits nonzero",
                  code != 0 and "No installed package owns" in out)
            check("owns: in completion commands", "owns" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old


def test_find():
    """aircake find: path matches, glob, missing, json, limit, links, errors."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            base = Path(tmp) / "usr/local"
            (base / "bin").mkdir(parents=True)
            curl = base / "bin" / "curl"
            curl.write_text("#!/bin/sh\necho curl\n")
            libcurl = base / "lib" / "libcurl.so"
            libcurl.parent.mkdir(parents=True)
            libcurl.write_text("lib\n")
            link = base / "bin" / "curl-link"
            link.symlink_to(curl)
            gone = base / "bin" / "curl-helper"
            gone_glob = base / "share" / "CURL-ca.txt"
            rec = {"version": "1.0", "reason": "explicit", "requires": {},
                   "provides": ["curl-api"]}
            aircake.save_db({
                "curl": {**rec, "files": [{"path": str(curl)},
                                          {"path": str(gone)}],
                         "links": [{"path": str(link), "target": str(curl)}]},
                "libcurl": {**rec, "version": "2.0",
                            "files": [{"path": str(libcurl)}], "links": []},
                "bare": {**rec, "version": "0.1", "files": [], "links": []},
            })
            code, out = run(None, "find", "CuRL")
            lines = [line for line in out.splitlines() if base.as_posix() in line]
            check("find: case-insensitive substring matches files and links",
                  code == 0 and len(lines) == 4
                  and any(str(curl) in line and "curl 1.0" in line and "file  present" in line
                          for line in lines)
                  and any(str(link) in line and "curl 1.0" in line and "link  present" in line
                          for line in lines)
                  and any(str(gone) in line and "missing" in line for line in lines)
                  and any(str(libcurl) in line and "libcurl 2.0" in line for line in lines))
            code, out = run(None, "find", "*libQt6*")
            check("find: glob with no match is a clear error",
                  code != 0 and "no installed path matches" in out)
            code, out = run(None, "find", "*curl*")
            check("find: glob matches paths case-insensitively",
                  code == 0 and str(libcurl) in out and str(curl) in out)
            code, out = run(None, "find", "curl", "--missing")
            check("find: --missing shows only paths gone from disk",
                  code == 0 and str(gone) in out and "missing" in out
                  and f"{curl}  " not in out and f"{link}  " not in out
                  and str(libcurl) not in out)
            code, out = run(None, "find", "curl", "--json")
            report = json.loads(out) if code == 0 else {}
            check("find: --json shape, count, sorted paths, present booleans",
                  report.get("query") == "curl" and report.get("count") == 4
                  and set(report) == {"query", "count", "matches"}
                  and all(set(m) == {"path", "kind", "package", "version", "present"}
                          for m in report.get("matches", []))
                  and [m["path"] for m in report["matches"]]
                  == sorted(m["path"] for m in report["matches"])
                  and [m["present"] for m in report["matches"]]
                  == [True, False, True, True])
            code, out = run(None, "find", "curl", "--json", "--limit", "1")
            report = json.loads(out) if code == 0 else {}
            check("find: --json is never capped by --limit",
                  report.get("count") == 4 and len(report.get("matches", [])) == 4)
            code, out = run(None, "find", "curl", "--limit", "1")
            body = [line for line in out.splitlines() if base.as_posix() in line]
            check("find: --limit caps plain lines and says how many more",
                  code == 0 and len(body) == 1 and "and 3 more match(es)" in out)
            code, out = run(None, "find", "curl-link", "--json")
            report = json.loads(out) if code == 0 else {}
            check("find: symlink path is a link match, present true",
                  report.get("count") == 1
                  and report["matches"][0]["path"] == str(link)
                  and report["matches"][0]["kind"] == "link"
                  and report["matches"][0]["present"] is True)
            code, out = run(None, "find", str(base / "bin" / "unowned"))
            check("find: unowned path does not crash, exits nonzero",
                  code != 0 and "no installed path matches" in out)
            code, out = run(None, "find", "curl-api")
            check("find: virtual name query does not crash",
                  code != 0 and "no installed path matches" in out)
            aircake.save_db({})
            code, out = run(None, "find", "curl")
            check("find: empty ownership DB is a clear error",
                  code != 0 and "ownership database is empty" in out)
            aircake.save_db({"bare": {**rec, "files": [], "links": []}})
            code, out = run(None, "find", "curl")
            check("find: DB with no owned paths is a clear error",
                  code != 0 and "ownership database is empty" in out)
            check("find: in completion commands", "find" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old


def test_mark():
    """aircake mark: explicit protects, dependency warns orphan, alias ok."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            rec = {"version": "1.0", "requires": {}, "provides": [],
                   "files": [], "links": []}
            aircake.save_db({
                "lib": {**rec, "reason": "dependency", "provides": ["libvirt"]},
                "app": {**rec, "reason": "explicit", "requires": {"libvirt": ""}},
                "lonely": {**rec, "reason": "explicit"},
            })
            code, out = run(None, "mark", "libvirt", "--explicit", "--json")
            report = json.loads(out) if code == 0 else {}
            check("mark: virtual name marks provider explicit",
                  report.get("package") == "lib" and report.get("changed") is True
                  and report.get("old_reason") == "dependency"
                  and aircake.load_db()["lib"]["reason"] == "explicit")
            code, out = run(None, "mark", "lib", "--explicit")
            check("mark: already explicit is a no-op said plainly",
                  code == 0 and "already marked explicit" in out)
            code, out = run(None, "mark", "lonely", "--dependency")
            check("mark: dependency with no requirer warns orphan",
                  code == 0 and "autoremove" in out
                  and aircake.load_db()["lonely"]["reason"] == "dependency")
            code, out = run(None, "mark", "lib", "--dependency", "--json")
            report = json.loads(out) if code == 0 else {}
            check("mark: required dependency is not an orphan",
                  report.get("orphan") is False
                  and report.get("required_by") == ["app"])
            code, out = run(None, "mark", "nope", "--explicit")
            check("mark: unknown package errors", code != 0 and "not installed" in out)
            check("mark: in completion commands", "mark" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old


def test_export():
    """aircake export: Travel Kit = explicit only, held kept, no paths."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            rec = {"version": "1.0", "requires": {}, "provides": [],
                   "files": [{"path": "/secret/path"}], "links": []}
            aircake.save_db({
                "lib": {**rec, "reason": "dependency"},
                "app": {**rec, "reason": "explicit", "version": "2.0",
                        "hold": {"reason": "theme", "time": 1, "version": "2.0"}},
                "mystery": {**rec},
            })
            code, out = run(None, "export", "--json")
            report = json.loads(out) if code == 0 else {}
            check("export: explicit only, held + counts honest",
                  [p["name"] for p in report.get("packages", [])] == ["app"]
                  and report["packages"][0]["held"] is True
                  and report["packages"][0]["hold_reason"] == "theme"
                  and report.get("dependency_count") == 1
                  and report.get("unknown_count") == 1
                  and "/secret/path" not in out)
            code, out = run(None, "export")
            names = [l for l in out.splitlines() if l and not l.startswith("#")]
            check("export: text is install-ready names + held note",
                  code == 0 and names == ["app"] and "(held)" in out
                  and "unknown-reason" in out)
            aircake.save_db({})
            code, out = run(None, "export")
            check("export: empty kit said plainly",
                  code == 0 and "nothing marked explicit" in out)
            check("export: in completion commands", "export" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old



def test_import():
    """aircake import: Travel Kit rebuild plan, read-only, honest gaps."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            rec = {"version": "1.0", "requires": {}, "provides": [],
                   "files": [], "links": []}
            aircake.save_db({
                "app": {**rec, "reason": "explicit", "version": "2.0"},
                "lib": {**rec, "reason": "dependency"},
                "realvirt": {**rec, "reason": "explicit", "provides": ["virt"]},
            })
            kit = Path(tmp) / "kit.json"
            kit.write_text(json.dumps({"format": "aircake-travel-kit-1", "packages": [
                {"name": "app", "version": "1.0", "held": True, "hold_reason": "theme"},
                {"name": "lib", "version": "1.0", "held": False},
                {"name": "virt", "version": "1.0", "held": False},
                {"name": "gone", "version": "3.0", "held": False},
                {"name": "gone", "version": "3.0", "held": False},
            ]}))
            code, out = run(None, "import", str(kit), "--json")
            report = json.loads(out) if code == 0 else {}
            check("import: plan sorts present/missing, dedupes, provides-aware",
                  report.get("kit_count") == 4
                  and report.get("to_install") == ["gone"]
                  and report.get("to_mark_explicit") == ["lib"]
                  and report.get("version_differs") == ["app"]
                  and report.get("hold_mismatch") == ["app"]
                  and [r["installed_name"] for r in report["packages"]
                       if r["name"] == "virt"] == ["realvirt"])
            check("import: read-only, db untouched",
                  set(aircake.load_db()) == {"app", "lib", "realvirt"}
                  and aircake.load_db()["lib"]["reason"] == "dependency")
            code, out = run(None, "import", str(kit))
            check("import: text gives exact install + mark commands",
                  code == 0 and "aircake install gone" in out
                  and "aircake mark lib --explicit" in out
                  and "nothing was installed" in out)
            plain = Path(tmp) / "kit.txt"
            plain.write_text("# kit\napp\n# note\n")
            code, out = run(None, "import", str(plain))
            check("import: plain name list + already-matches said plainly",
                  code == 0 and "already matches" in out)
            bad = Path(tmp) / "bad.json"
            bad.write_text('{"format": "nope", "packages": []}')
            code, out = run(None, "import", str(bad))
            check("import: wrong format refused", code != 0 and "travel-kit-1" in out)
            bad.write_text("evil;rm\n")
            code, out = run(None, "import", str(bad))
            check("import: unsafe name refused", code != 0 and "unsafe" in out)
            code, out = run(None, "import", str(Path(tmp) / "absent.json"))
            check("import: missing file errors plainly",
                  code != 0 and "cannot read travel kit" in out)
            check("import: in completion commands", "import" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old

def test_provides():
    """aircake provides: virtual-name census, ambiguity + shadowing flags."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            rec = {"version": "1.0", "requires": {}, "provides": [],
                   "files": [], "links": []}
            aircake.save_db({
                "app": {**rec, "reason": "explicit", "version": "2.0",
                        "provides": ["app"]},
                "mailone": {**rec, "reason": "explicit",
                            "provides": ["mail-reader", "app"]},
                "mailtwo": {**rec, "reason": "dependency",
                            "provides": ["mail-reader"]},
                "lib": {**rec, "reason": "dependency"},
            })
            code, out = run(None, "provides", "--json")
            report = json.loads(out) if code == 0 else {}
            rows = {r["name"]: r for r in report.get("virtual_names", [])}
            check("provides: census flags ambiguous + shadowing, self-provide ignored",
                  code == 0 and report.get("count") == 2
                  and report.get("ambiguous") == ["mail-reader"]
                  and report.get("shadowing") == ["app"]
                  and [p["package"] for p in rows["mail-reader"]["providers"]]
                      == ["mailone", "mailtwo"]
                  and [p["package"] for p in rows["app"]["providers"]] == ["mailone"])
            code, out = run(None, "provides", "mail-reader")
            check("provides: one virtual name names providers + ambiguity",
                  code == 0 and "virtual name" in out and "mailone" in out
                  and "More than one provider" in out)
            code, out = run(None, "provides", "app", "--json")
            report = json.loads(out) if code == 0 else {}
            check("provides: real package wins over providers",
                  code == 0 and report.get("is_real_package") is True
                  and report.get("real_version") == "2.0"
                  and report.get("shadows_real_package") is True)
            code, out = run(None, "provides", "nope")
            check("provides: unknown name errors honestly",
                  code != 0 and "nothing installed answers to nope" in out)
            aircake.save_db({"lib": {**rec, "reason": "dependency"}})
            code, out = run(None, "provides")
            check("provides: empty census said plainly",
                  code == 0 and "No virtual names" in out)
            check("provides: in completion commands", "provides" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old



def test_conflicts():
    """aircake conflicts: declared clashes actually installed, via provides too."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            rec = {"version": "1.0", "requires": {}, "provides": [],
                   "conflicts": [], "files": [], "links": []}
            aircake.save_db({
                "alpha": {**rec, "reason": "explicit",
                          "conflicts": ["beta", "mail-reader", "ghost", "alpha"]},
                "beta": {**rec, "reason": "explicit", "conflicts": ["alpha"]},
                "mailone": {**rec, "reason": "dependency",
                            "provides": ["mail-reader"]},
                "calm": {**rec, "reason": "dependency", "conflicts": ["ghost"]},
            })
            code, out = run(None, "conflicts", "--json")
            report = json.loads(out) if code == 0 else {}
            pairs = {(r["package"], r["conflicts_with"], r["via"])
                     for r in report.get("active", [])}
            check("conflicts: active real + provides clashes, ghost ignored",
                  code == 0 and report.get("clean") is False
                  and pairs == {("alpha", "beta", "package"),
                                ("alpha", "mailone", "provides:mail-reader"),
                                ("beta", "alpha", "package")})
            check("conflicts: mutual flagged, one-way not",
                  {r["package"]: r["mutual"] for r in report["active"]
                   if r["via"] == "package"} == {"alpha": True, "beta": True}
                  and [r["mutual"] for r in report["active"]
                       if r["via"] != "package"] == [False])
            check("conflicts: self-conflict separate, declared kept",
                  report.get("self_conflicts") == [
                      {"package": "alpha", "declared_name": "alpha"}]
                  and {d["package"] for d in report["declared"]}
                      == {"alpha", "beta", "calm"})
            code, out = run(None, "conflicts", "mail-reader")
            check("conflicts: virtual-name focus finds the clash",
                  code == 0 and "alpha conflicts with mailone" in out
                  and "beta" not in out)
            code, out = run(None, "conflicts", "nope")
            check("conflicts: unknown name errors honestly",
                  code != 0 and "nothing installed answers to nope" in out)
            aircake.save_db({"calm": {**rec, "reason": "explicit",
                                      "conflicts": ["ghost"]}})
            code, out = run(None, "conflicts")
            check("conflicts: clean case said plainly",
                  code == 0 and "No conflicts" in out)
            check("conflicts: in completion commands",
                  "conflicts" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old

def test_cycles():
    """aircake cycles: requirement loops, via provides too, self separate."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            rec = {"version": "1.0", "requires": {}, "provides": [],
                   "conflicts": [], "files": [], "links": []}
            aircake.save_db({
                "alpha": {**rec, "reason": "explicit",
                          "requires": {"beta": ">=1.0"}},
                "beta": {**rec, "reason": "dependency",
                         "requires": {"gamma": ">=1.0"}},
                "gamma": {**rec, "reason": "dependency",
                          "requires": {"alpha": ">=1.0"}},
                "delta": {**rec, "reason": "explicit",
                          "requires": {"eps-api": ">=1.0"}},
                "epsilon": {**rec, "reason": "dependency",
                            "provides": ["eps-api"],
                            "requires": {"delta": ">=1.0"}},
                "calm": {**rec, "reason": "explicit",
                         "requires": {"alpha": ">=1.0", "ghost": ">=1.0"}},
                "selfy": {**rec, "reason": "dependency",
                          "requires": {"selfy": ">=1.0"}},
            })
            code, out = run(None, "cycles", "--json")
            report = json.loads(out) if code == 0 else {}
            groups = [tuple(loop["packages"]) for loop in report.get("loops", [])]
            check("cycles: real + provides loops found, feeder excluded",
                  code == 0 and report.get("clean") is False
                  and groups == [("alpha", "beta", "gamma"),
                                 ("delta", "epsilon")]
                  and "calm" not in report.get("packages", []))
            paths = [loop["path"] for loop in report["loops"]]
            check("cycles: concrete closed paths, virtual edge named",
                  paths == [["alpha", "beta", "gamma", "alpha"],
                            ["delta", "epsilon", "delta"]]
                  and report["loops"][1]["edges"][0]["via"] == "provides:eps-api")
            check("cycles: self-requirement separate from neighbour loops",
                  report.get("self_loops") == [
                      {"package": "selfy", "declared_name": "selfy"}])
            code, out = run(None, "cycles", "eps-api")
            check("cycles: virtual-name focus finds only its loop",
                  code == 0 and "delta" in out and "alpha" not in out)
            code, out = run(None, "cycles", "nope")
            check("cycles: unknown name errors honestly",
                  code != 0 and "nothing installed answers to nope" in out)
            aircake.save_db({"calm": {**rec, "reason": "explicit"}})
            code, out = run(None, "cycles")
            check("cycles: clean case said plainly",
                  code == 0 and "No dependency loops" in out)
            check("cycles: in completion commands",
                  "cycles" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old


def test_leaves():
    """aircake leaves: roots vs orphans, provides-aware, self not needed."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            rec = {"version": "1.0", "requires": {}, "provides": [],
                   "conflicts": [], "files": [], "links": []}
            aircake.save_db({
                "app": {**rec, "reason": "explicit",
                        "requires": {"lib": ">=1.0", "mail-api": ">=1.0"}},
                "lib": {**rec, "reason": "dependency"},
                "mailer": {**rec, "reason": "dependency",
                           "provides": ["mail-api"]},
                "spare-mailer": {**rec, "reason": "dependency",
                                 "provides": ["mail-api"]},
                "solo": {**rec, "reason": "explicit",
                         "hold": {"reason": "pinned for now"}},
                "stray": {**rec, "reason": "dependency"},
                "selfy": {**rec, "reason": "dependency",
                          "requires": {"selfy": ">=1.0"}},
            })
            code, out = run(None, "leaves", "--json")
            report = json.loads(out) if code == 0 else {}
            check("leaves: roots are explicit leaves, held marked",
                  code == 0
                  and [r["package"] for r in report.get("roots", [])]
                      == ["app", "solo"]
                  and report["roots"][1]["held"] is True)
            check("leaves: orphans incl. second provider + self-requirer",
                  [r["package"] for r in report.get("orphans", [])]
                      == ["selfy", "spare-mailer", "stray"]
                  and report.get("needed") == 2
                  and report.get("installed") == 7)
            code, out = run(None, "leaves")
            check("leaves: text names both groups, removes nothing",
                  code == 0 and "Chosen roots" in out and "Orphans" in out
                  and "removed nothing" in out)
            aircake.save_db({
                "a": {**rec, "reason": "explicit",
                      "requires": {"b": ">=1.0"}},
                "b": {**rec, "reason": "dependency",
                      "requires": {"a": ">=1.0"}},
            })
            code, out = run(None, "leaves")
            check("leaves: loop means no leaves, said plainly",
                  code == 0 and "No leaves" in out)
            check("leaves: in completion commands",
                  "leaves" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old


def test_age():
    """aircake age: oldest first, unknown/future honest, --days filter."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            rec = {"version": "1.0", "reason": "explicit", "requires": {},
                   "provides": [], "conflicts": [], "files": [], "links": []}
            pkgs = {"old-app": dict(rec),
                    "new-app": {**rec, "hold": {"reason": "pinned"}},
                    "mystery": dict(rec), "skewed": dict(rec)}
            now = 1_800_000_000
            day = 86400
            receipts = [
                {"package": "old-app", "action": "install",
                 "time": now - 100 * day},
                {"package": "old-app", "action": "upgrade",
                 "time": now - 40 * day},
                {"package": "old-app", "action": "remove",
                 "time": now - 1 * day},
                {"package": "new-app", "action": "repair",
                 "time": now - 2 * day},
                {"package": "skewed", "action": "install",
                 "time": now + 3 * day},
                {"package": "gone", "action": "install",
                 "time": now - 999 * day},
            ]
            report = aircake.age_report(pkgs, receipts, now=now)
            check("age: unknown first, then oldest, future last",
                  [r["package"] for r in report["packages"]]
                  == ["mystery", "old-app", "new-app", "skewed"]
                  and report["unknown"] == 1 and report["future"] == 1)
            by_name = {r["package"]: r for r in report["packages"]}
            check("age: last install/upgrade/repair wins, remove ignored",
                  by_name["old-app"]["age_days"] == 40
                  and by_name["old-app"]["last_action"] == "upgrade"
                  and by_name["new-app"]["age_days"] == 2
                  and by_name["new-app"]["held"] is True
                  and by_name["mystery"]["age_days"] is None
                  and by_name["skewed"]["future"] is True)
            filtered = aircake.age_report(pkgs, receipts, now=now,
                                          min_days=30)
            check("age: --days keeps old + unknown, drops young/future",
                  [r["package"] for r in filtered["packages"]]
                  == ["mystery", "old-app"])
            try:
                aircake.age_report(pkgs, receipts, now=now, min_days=-1)
                refused = False
            except ValueError:
                refused = True
            check("age: negative --days refused", refused)
            aircake.save_db({"fresh": dict(rec), "mystery": dict(rec)})
            aircake.record_receipt("install", "fresh", None, "1.0")
            code, out = run(None, "age")
            check("age: CLI text honest, upgrades nothing",
                  code == 0 and "age unknown" in out
                  and "last install today" in out
                  and "upgraded nothing" in out)
            code, out = run(None, "age", "--days", "-1")
            check("age: CLI negative --days errors", code != 0)
            check("age: in completion commands",
                  "age" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old



def test_stats():
    """aircake stats: counts-only census, paste-safe, honest unknowns."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            rec = {"version": "1.0", "requires": {}, "provides": [],
                   "conflicts": [], "files": [], "links": []}
            pkgs = {
                "app": {**rec, "reason": "explicit", "license": "GPL-3.0",
                        "requires": {"lib": ">=1.0", "mail-api": ">=1.0"},
                        "files": [{"path": "/x/app"}], "scope": "system"},
                "lib": {**rec, "reason": "dependency", "license": "MIT",
                        "files": [{"path": "/x/lib"}],
                        "links": [{"path": "/x/lib.so", "target": "lib"}]},
                "mailer": {**rec, "reason": "dependency",
                           "provides": ["mail-api", "mailer"]},
                "solo": {**rec, "reason": "explicit",
                         "hold": {"reason": "pinned"}},
                "stray": {**rec, "reason": "dependency", "license": "MIT"},
                "odd": {**rec, "reason": "seeded"},
            }
            receipts = [{"action": "install"}, {"action": "install"},
                        {"action": "upgrade"}, {"action": ""}, {}]
            report = aircake.stats_report(pkgs, receipts)
            check("stats: reason/held/root/orphan counts",
                  report["installed"] == 6 and report["explicit"] == 2
                  and report["dependency"] == 3
                  and report["other_reason"] == 1
                  and report["held"] == 1 and report["needed"] == 2
                  and report["roots"] == 2 and report["orphans"] == 2)
            check("stats: files/links/virtual/system/license counts",
                  report["files"] == 2 and report["links"] == 1
                  and report["virtual_names"] == 1
                  and report["system_scope"] == 1
                  and report["licenses"] == 2
                  and report["unknown_license"] == 3)
            check("stats: receipt tally, blank actions ignored",
                  report["receipts"] == 5
                  and report["receipt_actions"]
                      == {"install": 2, "upgrade": 1})
            check("stats: no paths leak into the report",
                  "/x/" not in json.dumps(report))
            aircake.save_db(pkgs)
            code, out = run(None, "stats", "--json")
            cli = json.loads(out) if code == 0 else {}
            check("stats: CLI json matches, no receipts yet",
                  code == 0 and cli.get("installed") == 6
                  and cli.get("receipts") == 0)
            code, out = run(None, "stats")
            check("stats: CLI text plain, changes nothing",
                  code == 0 and "6 package(s) installed" in out
                  and "never assumed free" in out
                  and "changed nothing" in out)
            aircake.save_db({})
            code, out = run(None, "stats")
            check("stats: empty install said plainly",
                  code == 0 and "No packages installed" in out)
            check("stats: in completion commands",
                  "stats" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old

def test_origins():
    """aircake origins: installed-origin census, unknown never assumed main."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            rec = {"version": "1.0", "requires": {}, "provides": [],
                   "conflicts": [], "files": [], "links": []}
            pkgs = {
                "app": {**rec, "reason": "explicit", "source_name": "main",
                        "url": "https://secret.example/app"},
                "lib": {**rec, "reason": "dependency", "source_name": " Main "},
                "extra": {**rec, "reason": "explicit",
                          "source_name": "extras"},
                "local": {**rec, "reason": "explicit", "source_name": "airp"},
                "direct": {**rec, "reason": "dependency",
                           "source_name": "direct"},
                "blank": {**rec, "reason": "dependency", "source_name": "  "},
                "missing": {**rec, "reason": "explicit"},
                "odd": {**rec, "reason": "dependency", "source_name": 7},
            }
            report = aircake.origins_report(pkgs)
            by = {g["origin"]: g for g in report["groups"]}
            check("origins: grouped biggest first, names normalised",
                  report["installed"] == 8 and report["origins"] == 4
                  and report["groups"][0]["origin"] == "unknown"
                  and by["main"]["packages"] == ["app", "lib"]
                  and by["main"]["explicit"] == 1
                  and by["extras"]["count"] == 1
                  and by["airp"]["explicit"] == 1
                  and by["direct"]["count"] == 1)
            check("origins: blank/missing/non-string are unknown, not main",
                  report["unknown"] == 3
                  and by["unknown"]["packages"] == ["blank", "missing", "odd"]
                  and by["unknown"]["explicit"] == 1)
            check("origins: no source URLs leak into the report",
                  "secret.example" not in json.dumps(report))
            aircake.save_db(pkgs)
            code, out = run(None, "origins", "--json")
            cli = json.loads(out) if code == 0 else {}
            check("origins: CLI json matches",
                  code == 0 and cli.get("installed") == 8
                  and cli.get("unknown") == 3)
            code, out = run(None, "origins")
            check("origins: CLI text labels every origin plainly",
                  code == 0 and "main mirror: 2" in out
                  and "extra source 'extras': 1" in out
                  and "local .airp file: 1" in out
                  and "direct spec: 1" in out
                  and "never assumed main" in out
                  and "changed nothing" in out)
            aircake.save_db({})
            code, out = run(None, "origins")
            check("origins: empty install said plainly",
                  code == 0 and "No packages installed" in out)
            check("origins: in completion commands",
                  "origins" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old


def test_arches():
    """aircake arches: arch census + arch/license/kind recorded at install."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            rec = {"version": "1.0", "requires": {}, "provides": [],
                   "conflicts": [], "files": [], "links": []}
            pkgs = {
                "portable": {**rec, "reason": "explicit", "arch": ["any"]},
                "native": {**rec, "reason": "explicit",
                           "arch": ["X86_64", "aarch64"]},
                "army": {**rec, "reason": "dependency", "arch": ["aarch64"]},
                "blank": {**rec, "reason": "dependency", "arch": ["  "]},
                "missing": {**rec, "reason": "explicit"},
                "odd": {**rec, "reason": "dependency", "arch": 7},
                "stringy": {**rec, "reason": "dependency", "arch": "x86_64"},
            }
            report = aircake.arches_report(pkgs, machine="x86_64")
            by = {g["arch"]: g for g in report["groups"]}
            check("arches: grouped, multi-arch counts under each, normalised",
                  report["installed"] == 7 and report["machine"] == "x86_64"
                  and by["any"]["packages"] == ["portable"]
                  and by["x86_64"]["packages"] == ["native", "stringy"]
                  and by["aarch64"]["packages"] == ["army", "native"]
                  and by["aarch64"]["explicit"] == 1)
            check("arches: any/native/foreign buckets named honestly",
                  report["any"] == ["portable"]
                  and report["native"] == ["native", "stringy"]
                  and report["foreign"] == ["army"])
            check("arches: blank/missing/non-string are unknown, not any",
                  report["unknown"] == ["blank", "missing", "odd"])
            aircake.save_db(pkgs)
            code, out = run(None, "arches", "--json")
            cli = json.loads(out) if code == 0 else {}
            check("arches: CLI json matches",
                  code == 0 and cli.get("installed") == 7
                  and cli.get("unknown") == ["blank", "missing", "odd"])
            code, out = run(None, "arches")
            check("arches: CLI text labels buckets plainly",
                  code == 0 and "any (runs anywhere): 1" in out
                  and "never assumed 'any'" in out
                  and "changed nothing" in out)
            aircake.save_db({})
            code, out = run(None, "arches")
            check("arches: empty install said plainly",
                  code == 0 and "No packages installed" in out)
            check("arches: in completion commands",
                  "arches" in aircake.COMMANDS)
            # Real fixture install records arch/license/kind (licenses
            # census used to see every real install as unknown).
            root = Path(tmp)
            key_path, pub_path = root / "arch.key", root / "arch.pub"
            run(None, "keygen", "--secret", str(key_path),
                "--public", str(pub_path))
            trusted = root / "etc/aircake/trusted-keys"
            trusted.mkdir(parents=True, exist_ok=True)
            (trusted / "arch.pub").write_text(pub_path.read_text())
            signer = aircake.load_minisign_secret_key(key_path)
            entry, blob = make_package("archdemo", "1.0.0",
                                       meta_extra={"kind": "runtime"})
            client = FakeClient({aircake.DEFAULT_INDEX: {"archdemo": entry}},
                                {entry["source"]: blob}, signer=signer)
            run(client, "update")
            code, _ = run(client, "install", "archdemo")
            saved = aircake.load_db().get("archdemo", {})
            check("arches: install records arch/license/kind",
                  code == 0 and saved.get("arch") == ["any"]
                  and saved.get("license") == "MIT"
                  and saved.get("kind") == "runtime")
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old



def test_rescue_card():
    """aircake rescue-card: paste-safe recovery page, honest gaps."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            rec = {"version": "1.0", "requires": {}, "provides": [],
                   "conflicts": [], "files": ["/secret/path"], "links": [],
                   "source": "https://example.invalid/pkg"}
            pkgs = {
                "flamer-notes": {**rec, "reason": "explicit",
                                 "hold": {"reason": "works"}},
                "libember": {**rec, "reason": "dependency"},
                "mystery": {**rec},
            }
            entry = {"seq": 1, "time": 1, "action": "install",
                     "package": "flamer-notes", "from": None, "to": "1.0",
                     "reason": None, "prev": ""}
            entry["hash"] = aircake._receipt_hash(entry)
            report = aircake.rescue_card_report(pkgs, [entry])
            check("rescue-card: explicit/held/counts, chain ok, head kept",
                  report["installed"] == 3
                  and [p["name"] for p in report["explicit"]] == ["flamer-notes"]
                  and report["held"] == ["flamer-notes"]
                  and report["dependency_count"] == 1
                  and report["unknown_count"] == 1
                  and report["chain_ok"] and report["receipt_count"] == 1
                  and report["receipt_head"] == entry["hash"]
                  and report["rollback_slot"] is None)
            text = aircake.rescue_card_text(report)
            check("rescue-card: plain steps, no paths/URLs leaked",
                  "LiveCD" in text and "BootCD" in text
                  and "aircake doctor" in text and "not a backup" in text
                  and "does not guess" in text
                  and "/secret/path" not in text
                  and "example.invalid" not in text)
            broken = dict(entry, package="tampered")
            bad = aircake.rescue_card_report(pkgs, [broken])
            check("rescue-card: tampered chain flagged, never hidden",
                  not bad["chain_ok"] and bad["chain_problems"]
                  and "CHAIN BROKEN" in aircake.rescue_card_text(bad))
            aircake.save_db(pkgs)
            code, out = run(None, "rescue-card", "--json")
            cli = json.loads(out) if code == 0 else {}
            check("rescue-card: CLI json matches",
                  code == 0 and cli.get("format") == "aircake-rescue-card-1"
                  and cli.get("held") == ["flamer-notes"])
            code, out = run(None, "rescue-card")
            check("rescue-card: CLI text is the card",
                  code == 0 and out.startswith("FlairiumOS Rescue Card")
                  and "changed nothing" in out)
            aircake.save_db({})
            code, out = run(None, "rescue-card")
            check("rescue-card: empty install still gets a card",
                  code == 0 and "(none recorded yet)" in out
                  and "head none yet" in out)
            check("rescue-card: in completion commands",
                  "rescue-card" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old


def test_size():
    """aircake size: real on-disk bytes, missing excluded, json shape."""
    old = os.environ.get("AIRCAKE_ROOT")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            base = Path(tmp) / "usr/local"
            big = base / "bin" / "big"
            small = base / "share" / "app" / "small"
            zeta_file = base / "bin" / "zeta"
            for path, content in ((big, b"0123456789"), (small, b"abcd"),
                                  (zeta_file, b"1234567")):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            gone = str(base / "share" / "gone.txt")
            before = {str(p): p.stat().st_mtime_ns for p in (big, small, zeta_file)}
            aircake.save_db({
                "app": {"version": "1.0", "reason": "explicit",
                        "requires": {}, "provides": ["app-api"],
                        "files": [{"path": gone}, {"path": str(big)},
                                  {"path": str(small)}], "links": []},
                "zeta": {"version": "2.0", "reason": "explicit",
                         "requires": {}, "provides": [],
                         "files": [{"path": str(zeta_file)}], "links": []},
            })
            code, out = run(None, "size")
            check("size: lists biggest first, grand total excludes missing",
                  code == 0
                  and out.index("app 1.0") < out.index("zeta 2.0")
                  and "14 bytes, 2 file(s)" in out
                  and "7 bytes, 1 file(s)" in out
                  and "Total: 21 bytes in 3 file(s)" in out
                  and "Missing files: 1" in out)
            code, out = run(None, "size", "--json")
            report = json.loads(out) if code == 0 else {}
            names = [p["package"] for p in report.get("packages", [])]
            app_row = next((p for p in report.get("packages", [])
                            if p["package"] == "app"), {})
            check("size: --json shape with per-package bytes, files, missing",
                  report.get("total_bytes") == 21
                  and report.get("total_files") == 3
                  and report.get("missing") == 1
                  and names == ["app", "zeta"]
                  and app_row.get("bytes") == 14
                  and app_row.get("files") == 2
                  and app_row.get("missing") == 1)
            code, out = run(None, "size", "app-api", "--json")
            one = json.loads(out) if code == 0 else {}
            largest = one.get("largest", [])
            check("size: package report resolves provides and lists largest first",
                  one.get("package") == "app" and one.get("bytes") == 14
                  and one.get("files") == 2 and one.get("missing") == 1
                  and [e["path"] for e in largest] == [str(big), str(small)]
                  and [e["bytes"] for e in largest] == [10, 4]
                  and gone not in [e["path"] for e in largest])
            code, out = run(None, "size", "app")
            check("size: single package human output shows total and largest",
                  code == 0 and "app 1.0 — 14 bytes in 2 file(s)" in out
                  and f"10 bytes  {big}" in out and f"4 bytes  {small}" in out)
            check("size: read-only leaves files and missing path untouched",
                  before == {str(p): p.stat().st_mtime_ns for p in (big, small, zeta_file)}
                  and not os.path.lexists(gone))
            code, out = run(None, "size", "ghost")
            check("size: uninstalled package is an error",
                  code != 0 and "not installed" in out)
            check("size: in completion commands", "size" in aircake.COMMANDS)
    finally:
        if old is None:
            os.environ.pop("AIRCAKE_ROOT", None)
        else:
            os.environ["AIRCAKE_ROOT"] = old

def test_free_space():
    """Install refuses before writing when free space is below the estimate."""
    old = {k: os.environ.get(k) for k in ("AIRCAKE_ROOT", "AIRCAKE_CONF",
                                          "AIRCAKE_INDEX", "AIRCAKE_FREE_SPACE_BYTES")}
    os.environ.pop("AIRCAKE_CONF", None)
    os.environ.pop("AIRCAKE_INDEX", None)
    os.environ.pop("AIRCAKE_FREE_SPACE_BYTES", None)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            root = Path(tmp)
            payload = {"bin/spacey": b"#!/bin/sh\necho spacey\n"}
            meta = {
                "format": 2, "name": "spacey", "version": "1.0.0", "release": 1,
                "arch": ["any"], "license": "MIT",
                "description": "free-space test package",
                "requires": {}, "conflicts": [], "provides": [],
            }
            airp = root / "spacey-1.0.0.airp"
            with zipfile.ZipFile(airp, "w") as zf:
                zf.writestr("package.json", json.dumps(meta, indent=2) + "\n")
                info = zipfile.ZipInfo("files/bin/spacey")
                info.external_attr = 0o755 << 16
                zf.writestr(info, payload["bin/spacey"])
            code, out = run(None, "init")
            check("free-space: scratch root init", code == 0)
            dest = root / "usr/local/bin/spacey"
            os.environ["AIRCAKE_FREE_SPACE_BYTES"] = "1"
            code, out = run(None, "install", str(airp))
            check("free-space: forced small limit refuses with package, needs, free",
                  code != 0 and "spacey" in out and "needs" in out
                  and "bytes free" in out and "not enough free disk space" in out
                  and not dest.exists() and "spacey" not in aircake.load_db()
                  and not (root / "var/lib/aircake/staging/spacey").exists())
            check("free-space: refusal wrote no transaction or journal",
                  not (root / "var/lib/aircake/journal.json").exists()
                  and not (root / "var/lib/aircake/transaction.json").exists()
                  and not (root / "var/lib/aircake/transaction").exists())
            os.environ.pop("AIRCAKE_FREE_SPACE_BYTES", None)
            code, out = run(None, "install", str(airp))
            check("free-space: real free space lets the install complete",
                  code == 0 and dest.is_file()
                  and dest.read_bytes() == payload["bin/spacey"]
                  and "spacey" in aircake.load_db())
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

def test_dry_run():
    """aircake install/remove/upgrade --dry-run: real plan, truly read-only."""
    old = {k: os.environ.get(k) for k in ("AIRCAKE_ROOT", "AIRCAKE_CONF",
                                          "AIRCAKE_INDEX", "AIRCAKE_FREE_SPACE_BYTES")}
    for key in ("AIRCAKE_CONF", "AIRCAKE_INDEX", "AIRCAKE_FREE_SPACE_BYTES"):
        os.environ.pop(key, None)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            root = Path(tmp)
            key_path = root / "dry.key"
            pub_path = root / "dry.pub"
            code, _ = run(None, "keygen", "--secret", str(key_path),
                          "--public", str(pub_path))
            check("dry-run: throwaway signing key", code == 0)
            trusted = root / "etc/aircake/trusted-keys"
            trusted.mkdir(parents=True, exist_ok=True)
            (trusted / "dry.pub").write_text(pub_path.read_text())
            signer = aircake.load_minisign_secret_key(key_path)

            lib, lib_zip = make_package("libplan", "1.0.0",
                {"share/libplan/data.txt": "libplan data\n"})
            app, app_zip = make_package("appplan", "2.0.0",
                {"bin/appplan": "#!/bin/sh\necho appplan\n",
                 "share/appplan/readme.txt": "readme\n"},
                {"requires": {"libplan": ">=1.0"}})
            badarch, badarch_zip = make_package("badarch", "1.0.0",
                payload={"bin/badarch": "x\n"},
                meta_extra={"arch": ["riscv64"]})
            clash, clash_zip = make_package("clash", "1.0.0",
                payload={"bin/clash": "x\n"},
                meta_extra={"conflicts": ["libplan"]})
            heldpkg, held_zip = make_package("heldpkg", "1.0.0",
                payload={"bin/heldpkg": "old\n"})
            gone, gone_zip = make_package("gone", "1.0.0",
                payload={"bin/gone": "gone\n"})
            fixtures = (lib, app, badarch, clash, heldpkg, gone)
            zips = (lib_zip, app_zip, badarch_zip, clash_zip, held_zip, gone_zip)
            main_index = {e["name"]: e for e in fixtures}
            archives = {e["source"]: z for e, z in zip(fixtures, zips)}
            client = FakeClient({aircake.DEFAULT_INDEX: main_index}, archives,
                                signer=signer)

            def tree_snapshot(base: Path):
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

            code, _ = run(client, "init")
            check("dry-run: scratch root init", code == 0)
            before = tree_snapshot(root)

            code, out = run(client, "install", "appplan", "--dry-run")
            check("dry-run install: direct + pulled dependency with reasons, sizes, fit",
                  code == 0 and "appplan 2.0.0 (explicit)" in out
                  and "libplan 1.0.0 (dependency)" in out
                  and "[AirCake] Total download:" in out
                  and "Estimated unpacked:" in out
                  and "Free space at" in out and "Fit: ok" in out
                  and out.rstrip().endswith("[AirCake] Dry run: nothing installed."))
            code, out = run(client, "install", "appplan", "--dry-run", "--json")
            plan = json.loads(out) if code == 0 else {}
            rows = {r["name"]: r for r in plan.get("packages", [])}
            check("dry-run install --json: same data",
                  code == 0 and plan.get("dry_run") is True
                  and plan.get("command") == "install"
                  and rows.get("appplan", {}).get("reason") == "explicit"
                  and rows.get("libplan", {}).get("reason") == "dependency"
                  and isinstance(rows.get("appplan", {}).get("download_bytes"), int)
                  and rows["appplan"]["download_bytes"] > 0
                  and rows["appplan"]["unpacked_bytes"] > 0
                  and plan.get("total_download_bytes")
                  == sum(r["download_bytes"] for r in plan["packages"])
                  and plan.get("total_unpacked_bytes")
                  == sum(r["unpacked_bytes"] for r in plan["packages"])
                  and plan.get("fit", {}).get("ok") is True
                  and plan.get("free_space"))
            check("dry-run install: writes nothing under root",
                  tree_snapshot(root) == before
                  and not (root / "usr/local/bin/appplan").exists()
                  and not (root / "var/lib/aircake/writer.lock").exists()
                  and not (root / "var/lib/aircake/index-cache.json").exists()
                  and not (root / "var/lib/aircake/receipts.jsonl").exists())
            os.environ["AIRCAKE_FREE_SPACE_BYTES"] = "1"
            code, out = run(client, "install", "appplan", "--dry-run")
            check("dry-run install: space refusal reported, nothing written",
                  code == 0 and "not enough free disk space" in out
                  and "would be refused" in out
                  and not (root / "usr/local/bin/appplan").exists()
                  and tree_snapshot(root) == before)
            os.environ.pop("AIRCAKE_FREE_SPACE_BYTES", None)
            code, out = run(client, "install", "badarch", "--dry-run")
            check("dry-run install: arch refusal reported",
                  code == 0 and "is for riscv64" in out
                  and "would be refused" in out
                  and tree_snapshot(root) == before)

            for name in ("appplan", "heldpkg", "gone"):
                code, out = run(client, "install", name)
                check(f"dry-run setup: install {name}", code == 0)
            code, out = run(client, "hold", "heldpkg", "--reason", "pin")
            check("dry-run setup: hold heldpkg", code == 0)
            snap_before_dry = tree_snapshot(root)
            db_before = (root / "var/lib/aircake/db.json").read_bytes()

            code, out = run(client, "install", "clash", "--dry-run")
            check("dry-run install: conflict refusal reported",
                  code == 0 and "clash conflicts with libplan" in out
                  and "would be refused" in out
                  and tree_snapshot(root) == snap_before_dry)

            db = aircake.load_db()
            app_bytes = sum(Path(f["path"]).lstat().st_size
                            for f in db["appplan"]["files"])
            code, out = run(client, "remove", "appplan", "--dry-run")
            check("dry-run remove: what goes, orphan, bytes freed",
                  code == 0 and "would remove" in out
                  and f"freeing {app_bytes} bytes" in out
                  and "dependents left broken: none" in out
                  and "orphaned dependencies autoremove would then offer: libplan" in out
                  and out.rstrip().endswith("[AirCake] Dry run: nothing removed."))
            code, out = run(client, "remove", "appplan", "--dry-run", "--json")
            rplan = json.loads(out) if code == 0 else {}
            check("dry-run remove --json: same data",
                  code == 0 and rplan.get("dry_run") is True
                  and rplan.get("package", {}).get("name") == "appplan"
                  and rplan.get("package", {}).get("bytes_freed") == app_bytes
                  and rplan.get("removable") is True
                  and rplan.get("dependents") == []
                  and rplan.get("orphans") == ["libplan"])
            code, out = run(client, "remove", "libplan", "--dry-run")
            check("dry-run remove: dependents left broken reported",
                  code == 0 and "dependents left broken: appplan" in out
                  and "would be refused" in out
                  and (root / "var/lib/aircake/db.json").read_bytes() == db_before)

            app_new, app_new_zip = make_package("appplan", "2.1.0",
                {"bin/appplan": "#!/bin/sh\necho appplan new\n"},
                {"requires": {"libplan": ">=1.0"}})
            held_new, held_new_zip = make_package("heldpkg", "2.0.0",
                {"bin/heldpkg": "new\n"})
            main_index["appplan"] = app_new
            main_index["heldpkg"] = held_new
            main_index.pop("gone", None)
            archives[app_new["source"]] = app_new_zip
            archives[held_new["source"]] = held_new_zip

            code, out = run(client, "--refresh", "upgrade", "--dry-run")
            check("dry-run upgrade: old -> new, held wording, missing source",
                  code == 0 and "appplan 2.0.0 -> 2.1.0" in out
                  and "heldpkg: held (pin), skipping — release with: "
                      "aircake hold heldpkg --release" in out
                  and "gone: not in any enabled source, skipping" in out
                  and "[AirCake] Total download:" in out
                  and "Estimated unpacked:" in out and "Fit: ok" in out
                  and out.rstrip().endswith("[AirCake] Dry run: nothing upgraded."))
            code, out = run(client, "--refresh", "upgrade", "appplan",
                           "--dry-run", "--json")
            uplan = json.loads(out) if code == 0 else {}
            urows = uplan.get("packages") or [{}]
            check("dry-run upgrade --json: same data",
                  code == 0 and uplan.get("dry_run") is True
                  and any(u.get("name") == "appplan"
                          and u.get("old_version") == "2.0.0"
                          and u.get("new_version") == "2.1.0"
                          for u in uplan.get("upgrades", []))
                  and urows[0].get("name") == "appplan"
                  and urows[0].get("old_version") == "2.0.0"
                  and urows[0].get("version") == "2.1.0"
                  and isinstance(urows[0].get("download_bytes"), int)
                  and uplan.get("total_download_bytes") == urows[0].get("download_bytes")
                  and uplan.get("fit", {}).get("ok") is True)
            code, out = run(client, "--refresh", "upgrade", "--dry-run", "--json")
            uall = json.loads(out) if code == 0 else {}
            check("dry-run upgrade --json: held + missing source recorded",
                  code == 0
                  and any(h.get("name") == "heldpkg" and h.get("reason") == "pin"
                          for h in uall.get("held", []))
                  and any(m.get("name") == "gone"
                          for m in uall.get("not_in_source", []))
                  and not any(r.get("name") == "heldpkg"
                              for r in uall.get("packages", [])))
            os.environ["AIRCAKE_FREE_SPACE_BYTES"] = "1"
            code, out = run(client, "--refresh", "upgrade", "appplan", "--dry-run")
            check("dry-run upgrade: space refusal reported, nothing written",
                  code == 0 and "not enough free disk space" in out
                  and "would be refused" in out)
            os.environ.pop("AIRCAKE_FREE_SPACE_BYTES", None)
            check("dry-run: root tree and DB identical after all dry runs",
                  tree_snapshot(root) == snap_before_dry
                  and (root / "var/lib/aircake/db.json").read_bytes() == db_before
                  and not (root / "var/lib/aircake/writer.lock").exists())
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

def test_repair():
    """aircake repair: real four-way damage repaired in place, honestly."""
    old = {k: os.environ.get(k) for k in ("AIRCAKE_ROOT", "AIRCAKE_CONF",
                                          "AIRCAKE_INDEX", "AIRCAKE_FREE_SPACE_BYTES")}
    for key in ("AIRCAKE_CONF", "AIRCAKE_INDEX", "AIRCAKE_FREE_SPACE_BYTES"):
        os.environ.pop(key, None)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AIRCAKE_ROOT"] = tmp
            root = Path(tmp)
            usr = root / "usr/local"
            key_path = root / "repair.key"
            pub_path = root / "repair.pub"
            code, _ = run(None, "keygen", "--secret", str(key_path),
                          "--public", str(pub_path))
            check("repair: throwaway signing key", code == 0)
            trusted = root / "etc/aircake/trusted-keys"
            trusted.mkdir(parents=True, exist_ok=True)
            (trusted / "repair.pub").write_text(pub_path.read_text())
            signer = aircake.load_minisign_secret_key(key_path)

            lib1, lib1_zip = make_package("librepair", "1.0.0", {
                "share/librepair/delete-me.txt": "delete me\n",
                "share/librepair/corrupt-me.txt": "original bytes\n",
                "share/librepair/link-me": ("symlink", "delete-me.txt"),
                "share/librepair/mode-me.sh": "#!/bin/sh\necho mode\n",
                "share/librepair/twin.txt": "twin\n",
            }, file_meta={"share/librepair/mode-me.sh": {"mode": 0o750}})
            app1, app1_zip = make_package("apprepair", "1.0.0", {
                "bin/apprepair": "#!/bin/sh\necho apprepair\n",
                "share/apprepair/data.txt": "app data\n",
            }, {"requires": {"librepair": ">=1.0"}})
            twin, twin_zip = make_package("twinowner", "1.0.0", {
                "share/twinowner/own.txt": "own\n",
            })
            main_index = {e["name"]: e for e in (lib1, app1, twin)}
            archives = {e["source"]: z for e, z in
                        ((lib1, lib1_zip), (app1, app1_zip), (twin, twin_zip))}
            client = FakeClient({aircake.DEFAULT_INDEX: main_index}, archives,
                                signer=signer)

            code, _ = run(client, "init")
            check("repair: scratch root init", code == 0)
            code, _ = run(client, "install", "apprepair")
            check("repair setup: install apprepair + librepair", code == 0)
            code, _ = run(client, "install", "twinowner")
            check("repair setup: install twinowner", code == 0)
            code, _ = run(client, "mark", "librepair", "--explicit")
            check("repair setup: librepair explicit", code == 0)
            code, _ = run(client, "hold", "librepair", "--reason", "pin repair")
            check("repair setup: hold librepair", code == 0)
            code, _ = run(client, "mark", "apprepair", "--dependency")
            check("repair setup: apprepair dependency", code == 0)
            code, _ = run(client, "hold", "apprepair", "--reason", "keep dep")
            check("repair setup: hold apprepair", code == 0)

            # Make a real twin: both records own the real file on disk.
            db = aircake.load_db()
            twin_path = (usr / "share/librepair/twin.txt")
            twin_entry = dict(next(f for f in db["librepair"]["files"]
                                   if f["path"] == str(twin_path)))
            db["twinowner"]["files"].append(twin_entry)
            aircake.save_db(db)
            code, out = run(client, "twins")
            check("repair setup: twin recorded by two packages",
                  code == 0 and str(twin_path) in out and "librepair" in out
                  and "twinowner" in out)

            del_path = usr / "share/librepair/delete-me.txt"
            bad_path = usr / "share/librepair/corrupt-me.txt"
            link_path = usr / "share/librepair/link-me"
            mode_path = usr / "share/librepair/mode-me.sh"
            app_data = usr / "share/apprepair/data.txt"

            # Break librepair four ways, and apprepair one way.
            del_path.unlink()
            bad_path.write_text("changed bytes\n")
            link_path.unlink()
            os.symlink("corrupt-me.txt", link_path)
            mode_path.chmod(0o600)
            app_data.write_text("app broken\n")
            code, out = run(client, "verify", "librepair")
            check("repair: verify reports all four kinds of damage",
                  code != 0 and "missing " + str(del_path) in out
                  and "changed " + str(bad_path) in out
                  and "changed " + str(link_path) in out
                  and f"changed {mode_path} (mode)" in out)
            code, out = run(client, "verify", "librepair", "--json")
            try:
                report, _ = json.JSONDecoder().raw_decode(out)
            except ValueError:
                report = {}
            rows = report.get("packages") or []
            problems = rows[0].get("problems", []) if rows else []
            check("verify --json: names the broken package, checks and paths",
                  code != 0 and report.get("checked") == 1
                  and report.get("failed") == 1
                  and rows == [{"name": "librepair", "ok": False,
                                "problems": problems}]
                  and {"check": "missing", "path": str(del_path)} in problems
                  and {"check": "hash", "path": str(bad_path)} in problems
                  and {"check": "symlink", "path": str(link_path)} in problems
                  and {"check": "mode", "path": str(mode_path)} in problems)

            code, out = run(client, "repair", "librepair")
            check("repair: named package repaired in place",
                  code == 0 and "Repaired librepair 1.0.0" in out)
            check("repair: deleted file restored",
                  del_path.exists() and del_path.read_text() == "delete me\n")
            check("repair: changed bytes restored",
                  bad_path.read_text() == "original bytes\n")
            check("repair: symlink target restored",
                  link_path.is_symlink() and os.readlink(link_path) == "delete-me.txt")
            check("repair: mode restored",
                  stat.S_IMODE(mode_path.stat().st_mode) == 0o750)
            check("repair: twin file not deleted",
                  twin_path.exists() and twin_path.read_text() == "twin\n")
            db = aircake.load_db()
            check("repair: reason and hold survive (explicit)",
                  db["librepair"]["reason"] == "explicit"
                  and db["librepair"].get("hold", {}).get("reason") == "pin repair"
                  and db["librepair"]["version"] == "1.0.0")
            check("repair: dependent stays installed and untouched",
                  db["apprepair"]["version"] == "1.0.0"
                  and app_data.read_text() == "app broken\n"
                  and "apprepair" in run(client, "installed")[1])
            receipts = aircake.load_receipts()
            last = receipts[-1] if receipts else {}
            check("repair: Ember Receipt action repair with version and reason",
                  last.get("action") == "repair" and last.get("package") == "librepair"
                  and last.get("from") == "1.0.0" and last.get("to") == "1.0.0"
                  and last.get("reason") == "explicit")
            code, out = run(client, "receipt", "--verify")
            check("repair: receipt chain verifies after repair",
                  code == 0 and "chain ok" in out)

            code, out = run(client, "repair")
            check("repair: no names checks all and repairs apprepair",
                  code == 0 and "Repaired apprepair 1.0.0" in out
                  and "librepair" not in out)
            check("repair: apprepair dependent file restored",
                  app_data.read_text() == "app data\n")
            db = aircake.load_db()
            check("repair: reason and hold survive (dependency)",
                  db["apprepair"]["reason"] == "dependency"
                  and db["apprepair"].get("hold", {}).get("reason") == "keep dep")
            code, out = run(client, "verify")
            check("repair: whole system verifies after repair",
                  code == 0 and "librepair: ok" in out and "apprepair: ok" in out)
            code, out = run(client, "repair")
            check("repair: healthy system says nothing to repair",
                  code == 0 and "Nothing to repair" in out)

            # Dry run of repair writes nothing.
            bad_path.write_text("dry broken\n")
            receipts_before = (root / "var/lib/aircake/receipts.jsonl").read_bytes()
            db_before = (root / "var/lib/aircake/db.json").read_bytes()
            code, out = run(client, "repair", "--dry-run")
            check("repair --dry-run: plan lists only failed package",
                  code == 0 and "[AirCake] Dry run plan: repair" in out
                  and "librepair 1.0.0 (explicit)" in out
                  and "changed " + str(bad_path) in out
                  and "Fit: ok" in out
                  and out.rstrip().endswith("[AirCake] Dry run: nothing repaired."))
            code, out = run(client, "repair", "--dry-run", "--json")
            plan = json.loads(out) if code == 0 else {}
            rows = {r["name"]: r for r in plan.get("packages", [])}
            check("repair --dry-run --json: same plan data",
                  code == 0 and plan.get("dry_run") is True
                  and plan.get("command") == "repair"
                  and rows.get("librepair", {}).get("reason") == "explicit"
                  and rows.get("librepair", {}).get("old_version") == "1.0.0"
                  and rows.get("librepair", {}).get("version") == "1.0.0"
                  and isinstance(rows.get("librepair", {}).get("download_bytes"), int)
                  and rows["librepair"]["download_bytes"] > 0
                  and rows["librepair"].get("problems")
                  and plan.get("fit", {}).get("ok") is True
                  and plan.get("total_download_bytes")
                  == sum(r["download_bytes"] for r in plan["packages"]))
            check("repair --dry-run: writes nothing",
                  bad_path.read_text() == "dry broken\n"
                  and (root / "var/lib/aircake/receipts.jsonl").read_bytes() == receipts_before
                  and (root / "var/lib/aircake/db.json").read_bytes() == db_before
                  and not (root / "var/lib/aircake/writer.lock").exists())
            code, out = run(client, "repair")
            check("repair: dry-broken file restored", code == 0
                  and bad_path.read_text() == "original bytes\n")

            # Missing recorded version is refused and leaves the system as it was.
            lib_new, lib_new_zip = make_package("librepair", "2.0.0", {
                "share/librepair/corrupt-me.txt": "new version\n",
            })
            main_index["librepair"] = lib_new
            archives[lib_new["source"]] = lib_new_zip
            bad_path.write_text("gone version broken\n")
            receipts_before = (root / "var/lib/aircake/receipts.jsonl").read_bytes()
            db_before = (root / "var/lib/aircake/db.json").read_bytes()
            code, out = run(client, "--refresh", "repair", "librepair")
            check("repair: missing recorded version refused with a clear line",
                  code != 0 and "librepair: cannot repair" in out
                  and "recorded version 1.0.0" in out
                  and "not in any enabled source" in out
                  and "System unchanged" in out)
            check("repair: missing version left system as it was",
                  bad_path.read_text() == "gone version broken\n"
                  and (root / "var/lib/aircake/receipts.jsonl").read_bytes() == receipts_before
                  and (root / "var/lib/aircake/db.json").read_bytes() == db_before
                  and app_data.read_text() == "app data\n")
            code, out = run(client, "--refresh", "repair", "librepair", "--dry-run")
            check("repair --dry-run: missing version shown as refusal",
                  code == 0 and "librepair: cannot repair" in out
                  and "would be refused" in out
                  and out.rstrip().endswith("[AirCake] Dry run: nothing repaired."))

            # --version is explicit, keeps reason/hold, and never deletes a twin.
            lib2, lib2_zip = make_package("librepair", "1.1.0", {
                "share/librepair/delete-me.txt": "delete me 1.1\n",
                "share/librepair/corrupt-me.txt": "original bytes 1.1\n",
                "share/librepair/link-me": ("symlink", "delete-me.txt"),
                "share/librepair/mode-me.sh": "#!/bin/sh\necho mode 1.1\n",
            }, file_meta={"share/librepair/mode-me.sh": {"mode": 0o750}})
            main_index["librepair"] = lib2
            archives[lib2["source"]] = lib2_zip
            code, out = run(client, "--refresh", "repair", "librepair",
                            "--version", "1.1.0")
            check("repair --version: owner-requested version repaired",
                  code == 0 and "Repaired librepair 1.1.0" in out
                  and bad_path.read_text() == "original bytes 1.1\n")
            db = aircake.load_db()
            check("repair --version: version changed only as asked, reason/hold kept",
                  db["librepair"]["version"] == "1.1.0"
                  and db["librepair"]["reason"] == "explicit"
                  and db["librepair"].get("hold", {}).get("reason") == "pin repair")
            check("repair --version: stale twin file not deleted",
                  twin_path.exists() and twin_path.read_text() == "twin\n"
                  and any(f["path"] == str(twin_path)
                          for f in db["twinowner"]["files"]))
            last = aircake.load_receipts()[-1]
            check("repair --version: receipt records repair 1.0.0 -> 1.1.0",
                  last.get("action") == "repair" and last.get("package") == "librepair"
                  and last.get("from") == "1.0.0" and last.get("to") == "1.1.0")
            code, out = run(client, "receipt", "--verify")
            check("repair: receipt chain verifies at end",
                  code == 0 and "chain ok" in out)
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def test_downgrade():
    """aircake install --version: real signed local index, real .airp files, real root."""
    import functools, http.server, threading
    old = {k: os.environ.get(k) for k in (
        "AIRCAKE_ROOT", "AIRCAKE_CONF", "AIRCAKE_INDEX", "AIRCAKE_FREE_SPACE_BYTES")}
    for key in ("AIRCAKE_CONF", "AIRCAKE_INDEX", "AIRCAKE_FREE_SPACE_BYTES"):
        os.environ.pop(key, None)
    server = None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            root = tmp / "root"
            root.mkdir()
            os.environ["AIRCAKE_ROOT"] = str(root)
            www = tmp / "www"
            www.mkdir()
            unserved = tmp / "unserved"
            unserved.mkdir()
            repo = www  # the signed index and the .airp files are served from here

            class Quiet(http.server.SimpleHTTPRequestHandler):
                def log_message(self, *args):
                    pass

            handler = functools.partial(Quiet, directory=str(www))
            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{server.server_address[1]}"
            os.environ["AIRCAKE_INDEX"] = base + "/index.json"

            key_path = tmp / "keys/demo.key"
            pub_path = tmp / "keys/demo.pub"
            code, out = run(None, "keygen", "--secret", str(key_path),
                            "--public", str(pub_path))
            check("downgrade: throwaway signing key", code == 0)
            trusted = root / "etc/aircake/trusted-keys"
            trusted.mkdir(parents=True, exist_ok=True)
            (trusted / "demo.pub").write_text(pub_path.read_text())

            payload1 = {
                "bin/demo": b"#!/bin/sh\necho demo 1.0.0\n",
                "share/demo/version.txt": b"1.0.0\n",
                "share/demo/only-v1.txt": b"v1 only\n",
            }
            payload2 = {
                "bin/demo": b"#!/bin/sh\necho demo 1.1.0\n",
                "share/demo/version.txt": b"1.1.0\n",
                "share/demo/only-v2.txt": b"v2 only\n",
            }

            def make_airp(version, payload, target_dir=www):
                meta = {"format": 2, "name": "demo", "version": version,
                        "release": 1, "arch": ["any"], "license": "MIT",
                        "description": f"demo {version}", "requires": {},
                        "conflicts": [], "provides": [],
                        "sha256": tree_hash(payload)}
                path = target_dir / f"demo-{version}.airp"
                with zipfile.ZipFile(path, "w") as zf:
                    zf.writestr("package.json",
                                json.dumps(meta, indent=2) + "\n")
                    for rel, content in payload.items():
                        info = zipfile.ZipInfo(f"files/{rel}")
                        info.external_attr = (0o755 if "/bin/" in rel else 0o644) << 16
                        zf.writestr(info, content)
                return path

            def publish_index(version, artifact_path, url):
                data = Path(artifact_path).read_bytes()
                stub_dir = repo / "packages/demo"
                stub_dir.mkdir(parents=True, exist_ok=True)
                (stub_dir / "package.json").write_text(json.dumps({
                    "format": 2, "name": "demo", "version": version,
                    "release": 1, "arch": ["any"], "license": "MIT",
                    "description": f"demo {version}", "requires": {},
                    "url": url, "sha256": hashlib.sha256(data).hexdigest(),
                    "size": len(data)}, indent=2) + "\n")
                return run(None, "index", "--root", str(repo), "--sign",
                           "--key", str(key_path))

            hist_dir = root / "var/lib/aircake/index-history"

            def history_file_with(version):
                for path in sorted(hist_dir.glob("*.json")):
                    try:
                        data = json.loads(path.read_text())
                    except ValueError:
                        continue
                    entry = data.get("packages", {}).get("demo")
                    if entry and entry.get("version") == version:
                        return path
                return None

            def tree_snapshot(base_path: Path):
                snap = {}
                for path in sorted(base_path.rglob("*")):
                    rel = path.relative_to(base_path).as_posix()
                    if path.is_symlink():
                        snap[rel] = "link:" + os.readlink(path)
                    elif path.is_dir():
                        snap[rel] = "dir"
                    else:
                        snap[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
                return snap

            airp1 = make_airp("1.0.0", payload1)
            code, out = publish_index("1.0.0", airp1, base + "/demo-1.0.0.airp")
            check("downgrade: real signed local index v1.0.0", code == 0)
            code, out = run(None, "update")
            files = sorted(hist_dir.glob("*.json"))
            sidecar = hist_dir / (files[0].stem + ".sha256") if files else None
            check("downgrade: update saves verified index history + sha256 sidecar",
                  code == 0 and len(files) == 1
                  and stat.S_IMODE(files[0].stat().st_mode) == 0o644
                  and sidecar is not None and sidecar.is_file()
                  and stat.S_IMODE(sidecar.stat().st_mode) == 0o644
                  and sidecar.read_text().split()[0]
                      == hashlib.sha256(files[0].read_bytes()).hexdigest())

            code, out = run(None, "install", "demo")
            usr = root / "usr/local"
            check("downgrade setup: install 1.0.0", code == 0
                  and (usr / "bin/demo").read_bytes() == payload1["bin/demo"]
                  and (usr / "share/demo/version.txt").read_text() == "1.0.0\n")

            airp2 = make_airp("1.1.0", payload2)
            code, out = publish_index("1.1.0", airp2, base + "/demo-1.1.0.airp")
            check("downgrade: signed local index moved to v1.1.0", code == 0)
            code, out = run(None, "update")
            check("downgrade: history keeps both verified snapshots",
                  code == 0 and len(sorted(hist_dir.glob("*.json"))) == 2)
            code, out = run(None, "upgrade", "demo")
            check("downgrade setup: upgrade to 1.1.0", code == 0
                  and (usr / "share/demo/version.txt").read_text() == "1.1.0\n"
                  and (usr / "share/demo/only-v2.txt").exists()
                  and not (usr / "share/demo/only-v1.txt").exists())

            hist1 = history_file_with("1.0.0")
            check("downgrade setup: 1.0.0 lives only in index history",
                  hist1 is not None and hist1.is_file())
            before = tree_snapshot(root)
            db_before = (root / "var/lib/aircake/db.json").read_bytes()
            code, out = run(None, "install", "demo", "--version", "1.0.0", "--dry-run")
            check("downgrade --dry-run: plan names from/to, history file, sizes, fit",
                  code == 0 and "demo 1.1.0 -> 1.0.0 (explicit, from index history " in out
                  and str(hist1) in out and "[AirCake] Total download:" in out
                  and "Estimated unpacked:" in out and "Free space at" in out
                  and "Fit: ok" in out
                  and out.rstrip().endswith("[AirCake] Dry run: nothing installed."))
            code, out = run(None, "install", "demo", "--version", "1.0.0",
                            "--dry-run", "--json")
            plan = json.loads(out) if code == 0 else {}
            rows = plan.get("packages") or [{}]
            row = rows[0]
            check("downgrade --dry-run --json: same plan data",
                  code == 0 and plan.get("dry_run") is True
                  and plan.get("command") == "install"
                  and row.get("name") == "demo"
                  and row.get("old_version") == "1.1.0"
                  and row.get("from_version") == "1.1.0"
                  and row.get("version") == "1.0.0"
                  and row.get("to_version") == "1.0.0"
                  and isinstance(row.get("download_bytes"), int)
                  and row.get("download_bytes") > 0
                  and isinstance(row.get("unpacked_bytes"), int)
                  and row.get("unpacked_bytes") > 0
                  and row.get("history_file") == str(hist1)
                  and row.get("index_source") == "history"
                  and plan.get("fit", {}).get("ok") is True
                  and plan.get("free_space"))
            check("downgrade --dry-run: tree and DB byte-identical",
                  tree_snapshot(root) == before
                  and (root / "var/lib/aircake/db.json").read_bytes() == db_before)

            code, out = run(None, "install", "demo", "--version", "1.0.0")
            check("downgrade: install --version restores the older files",
                  code == 0 and "Downgraded demo 1.1.0 -> 1.0.0" in out
                  and (usr / "bin/demo").read_bytes() == payload1["bin/demo"]
                  and (usr / "share/demo/version.txt").read_text() == "1.0.0\n"
                  and (usr / "share/demo/only-v1.txt").exists()
                  and not (usr / "share/demo/only-v2.txt").exists())
            code, out = run(None, "verify")
            check("downgrade: verify passes on the older files",
                  code == 0 and "demo: ok" in out)
            db = aircake.load_db()
            check("downgrade: reason kept, default hold reason set",
                  db["demo"]["version"] == "1.0.0"
                  and db["demo"]["reason"] == "explicit"
                  and db["demo"].get("hold", {}).get("reason")
                      == "downgraded to 1.0.0")
            last = aircake.load_receipts()[-1]
            check("downgrade: receipt action downgrade with both versions",
                  last.get("action") == "downgrade" and last.get("package") == "demo"
                  and last.get("from") == "1.1.0" and last.get("to") == "1.0.0")
            code, out = run(None, "receipt", "--verify")
            check("downgrade: receipt chain verifies",
                  code == 0 and "chain ok" in out)
            code, out = run(None, "outdated")
            check("downgrade: outdated shows the package as (held)",
                  code == 0 and "1.0.0 -> 1.1.0 (held)" in out)
            code, out = run(None, "upgrade")
            check("downgrade: upgrade skips the held package",
                  code == 0 and "held (downgraded to 1.0.0), skipping" in out
                  and aircake.load_db()["demo"]["version"] == "1.0.0"
                  and (usr / "share/demo/version.txt").read_text() == "1.0.0\n")

            code, out = run(None, "hold", "demo", "--release")
            code, out = run(None, "upgrade", "demo")
            check("downgrade setup: release and upgrade back to 1.1.0",
                  code == 0 and aircake.load_db()["demo"]["version"] == "1.1.0")
            code, out = run(None, "install", "demo", "--version", "1.0.0", "--no-hold")
            db = aircake.load_db()
            check("downgrade --no-hold: skips the automatic hold",
                  code == 0 and db["demo"]["version"] == "1.0.0"
                  and "hold" not in db["demo"]
                  and aircake.load_receipts()[-1].get("action") == "downgrade")
            code, out = run(None, "outdated")
            check("downgrade --no-hold: outdated does not show (held)",
                  code == 0 and "1.0.0 -> 1.1.0" in out and "(held)" not in out)

            snap = tree_snapshot(root)
            db_before = (root / "var/lib/aircake/db.json").read_bytes()
            rec_before = (root / "var/lib/aircake/receipts.jsonl").read_bytes()
            code, out = run(None, "install", "demo", "--version", "9.9.9")
            check("downgrade: unknown version refused whole, offers versions",
                  code != 0 and "demo: no version 9.9.9" in out
                  and "can offer" in out and "1.1.0" in out
                  and "System unchanged" in out)
            check("downgrade: unknown version changed nothing",
                  tree_snapshot(root) == snap
                  and (root / "var/lib/aircake/db.json").read_bytes() == db_before
                  and (root / "var/lib/aircake/receipts.jsonl").read_bytes() == rec_before)

            airp3 = make_airp("1.2.0", {"bin/demo": b"#!/bin/sh\necho 1.2\n"},
                              target_dir=unserved)
            code, out = publish_index("1.2.0", airp3, base + "/demo-1.2.0.airp")
            check("downgrade setup: signed index lists 1.2.0", code == 0)
            code, out = run(None, "update")
            check("downgrade setup: history saved the 1.2.0 entry",
                  code == 0 and history_file_with("1.2.0") is not None)
            code, out = publish_index("1.1.0", airp2, base + "/demo-1.1.0.airp")
            check("downgrade setup: signed index back on 1.1.0", code == 0)
            code, out = run(None, "update")
            check("downgrade setup: current index no longer has 1.2.0",
                  code == 0 and json.loads((www / "index.json").read_text())
                      ["packages"]["demo"]["version"] == "1.1.0")
            snap = tree_snapshot(root)
            db_before = (root / "var/lib/aircake/db.json").read_bytes()
            rec_before = (root / "var/lib/aircake/receipts.jsonl").read_bytes()
            code, out = run(None, "install", "demo", "--version", "1.2.0")
            check("downgrade: missing artifact (404) refused whole with reason",
                  code != 0 and "demo: cannot install version 1.2.0" in out
                  and "unavailable" in out and "System unchanged" in out)
            check("downgrade: missing artifact changed nothing",
                  tree_snapshot(root) == snap
                  and (root / "var/lib/aircake/db.json").read_bytes() == db_before
                  and (root / "var/lib/aircake/receipts.jsonl").read_bytes() == rec_before
                  and aircake.load_db()["demo"]["version"] == "1.0.0")

            h1 = history_file_with("1.0.0")
            good_bytes = h1.read_bytes()
            h1.write_bytes(good_bytes + b" ")
            snap = tree_snapshot(root)
            code, out = run(None, "install", "demo", "--version", "1.0.0")
            check("downgrade: tampered history copy refused (sha256 sidecar)",
                  code != 0 and "demo: no version 1.0.0" in out
                  and "System unchanged" in out)
            check("downgrade: tampered history changed nothing",
                  tree_snapshot(root) == snap)
            h1.write_bytes(good_bytes)

            for _ in range(10):
                code, out = run(None, "update")
                if code != 0:
                    break
            files = sorted(hist_dir.glob("*.json"))
            sidecars = sorted(hist_dir.glob("*.sha256"))
            check("downgrade: index history keeps the newest 10 only",
                  code == 0 and len(files) == 10 and len(sidecars) == 10
                  and all((hist_dir / (p.stem + ".sha256")).read_text().split()[0]
                          == hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in files))

            count_before = len(sorted(hist_dir.glob("*.json")))
            index_path = www / "index.json"
            good_index = index_path.read_bytes()
            bad_index = json.loads(good_index)
            bad_index["packages"]["demo"]["version"] = "9.9.9"
            index_path.write_text(json.dumps(bad_index, indent=2) + "\n")
            code, out = run(None, "update")
            check("downgrade: bad signature index refused and never saved",
                  code != 0 and "bad Ed25519 signature" in out
                  and len(sorted(hist_dir.glob("*.json"))) == count_before)
            index_path.write_bytes(good_index)
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


if __name__ == "__main__":
    sys.exit(main())
