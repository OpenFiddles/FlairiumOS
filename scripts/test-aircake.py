#!/usr/bin/env python3
"""aircake v2 tests: stdlib only, fixture packages, no network.

    python3 scripts/test-aircake.py
"""
import hashlib, io, json, os, sys, tempfile, zipfile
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

def make_package(name, version="1.0.0", payload=None, meta_extra=None, legacy=False):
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
    else:
        for rel, content in (payload or {f"bin/{name}": f"#!/bin/sh\necho {name}\n".encode()}).items():
            files[f"files/{rel}"] = content if isinstance(content, bytes) else content.encode()
    entry = dict(meta)
    entry["source"] = f"bitbucket:openfiddles/flairium-packages/{name}@main"
    entry["path"] = f"packages/{name}"
    entry["sha256"] = tree_hash(files)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for rel, content in files.items():
            info = zipfile.ZipInfo(f"repo/packages/{name}/{rel}")
            info.external_attr = 0o755 << 16 if rel.endswith(name) or "/bin/" in rel else 0o644 << 16
            zf.writestr(info, content)
    return entry, buf.getvalue()

class FakeClient(aircake.ForgeClient):
    """Serves fixture indexes/archives; any real network call would fail."""
    def __init__(self, indexes, archives):
        self.indexes = indexes      # spec -> {name: entry}
        self.archives = archives    # source spec -> zip bytes
        self.config = {}

    def index_spec(self):
        return aircake.read_config().get("index") or aircake.DEFAULT_INDEX

    def read_index_spec(self, spec):
        if spec not in self.indexes:
            raise ValueError(f"no fixture index for {spec}")
        return {k: dict(v) for k, v in self.indexes[spec].items()}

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
            zf.writestr(info, "/etc/passwd")
        try:
            aircake.extract_zip(buf.getvalue(), root / "stage-test", "packages/x")
            check("extract rejects symlink", False)
        except ValueError:
            check("extract rejects symlink", True)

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
        code, out = run(up_client, "outdated")
        check("outdated lists tool", code == 0 and "1.0.0 -> 1.1.0" in out)
        code, out = run(up_client, "upgrade", "tool")
        check("upgrade to v2, stale removed", code == 0
              and (usr / "bin/tool").read_text() == "v2\n"
              and not (usr / "share/tool/old.txt").exists()
              and aircake.load_db()["tool"]["version"] == "1.1.0")
        code, out = run(up_client, "upgrade")
        check("upgrade up-to-date", code == 0 and "up to date" in out)
        run(up_client, "remove", "tool")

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

if __name__ == "__main__":
    sys.exit(main())
