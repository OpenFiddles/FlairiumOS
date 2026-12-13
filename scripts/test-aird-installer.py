#!/usr/bin/env python3
"""Tests: .aird AirDrivers + installer essentials logic."""
import importlib.util, json, os, sys, tempfile, unittest, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
def load(name, fn):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, fn))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
aird = load("flarium_aird", "flarium-aird.py")
ess = load("flarium_ess", "flarium-installer-essentials.py")

def make_pkg(root, name="driver-wifi-intel", hw=None):
    d = os.path.join(root, name)
    os.makedirs(os.path.join(d, "files", "etc", "modprobe.d"))
    meta = {"format": 2, "kind": "driver", "name": name, "version": "1.0.0",
            "description": "test driver",
            "hardware": hw or {"category": "wifi", "vendors": ["8086"],
                               "classes": ["0280"]}}
    with open(os.path.join(d, "package.json"), "w") as fh: json.dump(meta, fh)
    with open(os.path.join(d, "files", "etc", "modprobe.d", "x.conf"), "w") as fh:
        fh.write("options iwlwifi power_save=0\n")
    return d

def fake_sysfs(root):
    dev = os.path.join(root, "bus", "pci", "devices", "0000:00:14.3")
    os.makedirs(dev)
    for f, v in [("vendor", "0x8086"), ("device", "0x51f1"),
                 ("class", "0x028000"),
                 ("modalias", "pci:v00008086d000051F1sv00008086sd00000000bc02sc80i00")]:
        with open(os.path.join(dev, f), "w") as fh: fh.write(v + "\n")
    return root

class AirdTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.pkg = make_pkg(self.tmp)
        self.out = os.path.join(self.tmp, "driver-wifi-intel.aird")
        aird.build_aird(self.pkg, self.out)
        self.sysfs = fake_sysfs(os.path.join(self.tmp, "sys"))

    def test_build_and_read_hashes(self):
        meta, files = aird.read_aird(self.out)
        self.assertEqual(meta["kind"], "driver")
        self.assertIn("etc/modprobe.d/x.conf", files)

    def test_tamper_rejected(self):
        bad = os.path.join(self.tmp, "bad.aird")
        with zipfile.ZipFile(self.out) as zin, zipfile.ZipFile(bad, "w") as zout:
            for n in zin.namelist():
                data = zin.read(n)
                if n.startswith("files/"): data = b"tampered"
                zout.writestr(n, data)
        with self.assertRaises(ValueError): aird.read_aird(bad)

    def test_detect_and_match(self):
        devices = aird.detect(self.sysfs)
        self.assertEqual(devices[0]["id"], "8086:51f1")
        rows = aird.catalog(self.tmp, devices)
        row = [r for r in rows if r["name"] == "driver-wifi-intel"][0]
        self.assertTrue(row["matched"]); self.assertTrue(row["recommended"])

    def test_no_match_graceful(self):
        rows = aird.catalog(self.tmp, aird.detect("/nonexistent"))
        self.assertFalse(rows[0]["matched"])

    def test_install_into_target(self):
        root = os.path.join(self.tmp, "target"); os.makedirs(root)
        installed = aird.install(root, [self.out])
        self.assertEqual(installed[0]["name"], "driver-wifi-intel")
        self.assertTrue(os.path.exists(
            os.path.join(root, "etc/modprobe.d/x.conf")))
        rec = json.load(open(os.path.join(root, "etc/flarium/drivers.json")))
        self.assertEqual(rec["drivers"][0]["name"], "driver-wifi-intel")

    def test_selection_deselect(self):
        rows = ess.drivers_step(self.tmp, self.sysfs, selected=[])
        self.assertFalse([r for r in rows
                          if r["name"] == "driver-wifi-intel"][0]["selected"])
        rows = ess.drivers_step(self.tmp, self.sysfs)
        self.assertTrue([r for r in rows
                         if r["name"] == "driver-wifi-intel"][0]["selected"])

class EssentialsTest(unittest.TestCase):
    def test_hardware_check(self):
        self.assertTrue(ess.hardware_check(4096, 65536, True, False)["ok"])
        self.assertFalse(ess.hardware_check(1024, 65536, True, False)["ok"])
        self.assertIn("narrator", ess.hardware_check(
            4096, 65536, True, False)["accessibility_available_on_screen_one"])

    def test_partition_plans(self):
        for t in ("clean", "keep-files"):
            plan = ess.partition_plan(t, 262144)
            roles = [p["role"] for p in plan["partitions"]]
            self.assertEqual(roles, ["efi", "system", "recovery"])
            self.assertFalse(plan["executed"])
        plan = ess.partition_plan("alongside", 262144, existing_mib=131072,
                                  bitlocker=True)
        self.assertTrue(any("BitLocker" in w for w in plan["warnings"]))
        with self.assertRaises(ValueError):
            ess.partition_plan("alongside", 32768, existing_mib=30000)

    def test_bitlocker_signature(self):
        with tempfile.NamedTemporaryFile(delete=False) as fh:
            fh.write(b"\xeb\x58\x90-FVE-FS-" + b"\0" * 500); path = fh.name
        self.assertTrue(ess.detect_bitlocker(path))
        with open(path, "wb") as fh: fh.write(b"NTFS    " + b"\0" * 500)
        self.assertFalse(ess.detect_bitlocker(path))

    def test_encryption_ask_and_key(self):
        self.assertTrue(ess.encryption_step(None)["ask"])
        on = ess.encryption_step("on")
        self.assertTrue(on["enabled"]); self.assertEqual(len(on["recovery_key"]), 29)
        self.assertIsNone(ess.encryption_step("off")["recovery_key"])

    def test_boot_order_ask(self):
        self.assertTrue(ess.boot_order_step("alongside")["ask"])
        self.assertEqual(ess.boot_order_step("alongside", "existing")["first"],
                         "existing")
        self.assertFalse(ess.boot_order_step("clean")["ask"])

    def test_windows_import_detect(self):
        root = tempfile.mkdtemp()
        os.makedirs(os.path.join(root, "Users", "alyshia", "Documents"))
        os.makedirs(os.path.join(root, "Users", "alyshia", "Pictures"))
        found = ess.detect_windows_import(root)
        self.assertEqual(found["alyshia"], ["Documents", "Pictures"])

    def test_apply_config_full_privacy(self):
        root = tempfile.mkdtemp()
        conf = ess.apply_config(root, {
            "username": "alyshia", "desktop": "full",
            "privacy": {"location": True}, "runtimes": {"windows": True},
            "accessibility": ["narrator", "bogus"]})
        self.assertEqual(set(conf["privacy"]),
                         {k for k, _ in ess.PRIVACY_TOGGLES})
        self.assertTrue(conf["runtimes"]["airpacket"])  # locked on
        self.assertEqual(conf["accessibility"], ["narrator"])
        saved = json.load(open(os.path.join(root, "etc/flarium/setup.conf")))
        self.assertEqual(saved["username"], "alyshia")

    def test_full_plan(self):
        plan = ess.full_plan({"ram_mib": 8192, "disk_mib": 262144,
                              "install_type": "alongside",
                              "existing_mib": 131072})
        self.assertTrue(plan["encryption"]["ask"])
        self.assertTrue(plan["boot_order"]["ask"])
        self.assertIn("untested", plan["proven"])

if __name__ == "__main__":
    unittest.main(verbosity=2)
