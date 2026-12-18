#!/usr/bin/env python3
"""Tests for flarium-install-plan.py — plan generation only.

Nothing here touches a disk: the planner has no execute path, and one
test asserts that structurally (no subprocess/os.system in the source,
--execute refused).
"""
import importlib.util
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = importlib.util.spec_from_file_location(
    "install_plan", os.path.join(HERE, "flarium-install-plan.py"))
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)

BASE = {"disk_device": "/dev/sda", "disk_model": "Test SSD",
        "disk_size_gib": 128, "mode": "erase", "hostname": "flarium-ember",
        "username": "alyshia", "profile": "full",
        "timezone": "America/Chicago", "language": "en_US"}


def plan(**over):
    raw = dict(BASE)
    raw.update(over)
    return mod.build_plan(raw)


def argv_strings(p):
    return [" ".join(c["argv"]) for c in p["commands"]]


class TestErasePlan(unittest.TestCase):
    def test_partition_layout(self):
        p = plan()
        esp, root = p["partitions"]
        self.assertEqual((esp["role"], esp["size_mib"], esp["filesystem"],
                          esp["mountpoint"]), ("esp", 512, "fat32", "/boot/efi"))
        self.assertEqual(root["role"], "root")
        self.assertEqual(root["filesystem"], "ext4")
        self.assertEqual(root["start_mib"], 513)
        # ESP + root + alignment + backup GPT == whole disk
        self.assertEqual(1 + esp["size_mib"] + root["size_mib"] + 1, 128 * 1024)

    def test_erase_warns_data_loss(self):
        self.assertTrue(any("ERASE" in w and "destroyed" in w
                            for w in plan()["warnings"]))

    def test_command_sequence_core(self):
        cmds = argv_strings(plan())
        joined = "\n".join(cmds)
        for needle in ("sgdisk --zap-all /dev/sda", "mkfs.fat -F 32",
                       "mkfs.ext4", "grub-install --target=x86_64-efi",
                       "efibootmgr --create", "--label FlariumOS",
                       "adduser -D alyshia", "mkinitfs"):
            self.assertIn(needle, joined)
        # order: partition before format before mount before bootloader
        idx = {k: next(i for i, c in enumerate(cmds) if k in c)
               for k in ("sgdisk --zap-all", "mkfs.ext4", "mount /dev/sda2",
                         "grub-install", "efibootmgr")}
        self.assertEqual(list(idx.values()), sorted(idx.values()))

    def test_fstab_by_uuid_and_swapfile(self):
        p = plan()
        self.assertIn("UUID=<ROOT-UUID>", p["files_to_write"]["/etc/fstab"])
        self.assertIn("UUID=<ESP-UUID>", p["files_to_write"]["/etc/fstab"])
        self.assertEqual(p["swap"]["type"], "swapfile")
        self.assertIn("/swapfile", p["files_to_write"]["/etc/fstab"])

    def test_nvme_partition_naming(self):
        p = plan(disk_device="/dev/nvme0n1")
        self.assertEqual([x["device"] for x in p["partitions"]],
                         ["/dev/nvme0n1p1", "/dev/nvme0n1p2"])

    def test_profile_package_mapping(self):
        self.assertIsNone(plan(profile="full")["system"]["profile_package"])
        for profile, pkg in (("light", "desktop-xfce"),
                             ("minimal", "desktop-tui"),
                             ("mobile", "desktop-mobile")):
            p = plan(profile=profile)
            self.assertEqual(p["system"]["profile_package"], pkg)
            self.assertIn(f"aircake install --yes {pkg}",
                          "\n".join(argv_strings(p)))
            self.assertIn(f"DESKTOP_PROFILE={profile}",
                          p["files_to_write"]["/etc/flarium/setup.conf"])


class TestAlongside(unittest.TestCase):
    def test_alongside_math_reuse_esp(self):
        p = plan(mode="alongside", alongside_size_gib=48)
        root = next(x for x in p["partitions"] if x["role"] == "root")
        esp = next(x for x in p["partitions"] if x["role"] == "esp")
        self.assertEqual(esp["device"], "<existing-esp>")
        self.assertEqual(root["start_mib"], (128 - 48) * 1024)
        self.assertEqual(root["size_mib"], 48 * 1024 - 1)  # minus backup GPT
        # existing system keeps 80 GiB; no zap, no ESP format
        joined = "\n".join(argv_strings(p))
        self.assertNotIn("--zap-all", joined)
        self.assertNotIn("mkfs.fat", joined)

    def test_alongside_new_esp_math(self):
        p = plan(mode="alongside", alongside_size_gib=48, reuse_esp=False)
        esp = next(x for x in p["partitions"] if x["role"] == "esp")
        root = next(x for x in p["partitions"] if x["role"] == "root")
        self.assertEqual(esp["size_mib"], 512)
        self.assertEqual(root["size_mib"], 48 * 1024 - 512 - 1)

    def test_alongside_refusals(self):
        with self.assertRaises(mod.PlanError) as cm:
            plan(mode="alongside", alongside_size_gib=8)
        self.assertEqual(cm.exception.code, "alongside_too_small")
        with self.assertRaises(mod.PlanError) as cm:
            plan(mode="alongside", alongside_size_gib=120)  # leaves 8 GiB
        self.assertEqual(cm.exception.code, "alongside_starves_existing")
        with self.assertRaises(mod.PlanError) as cm:
            plan(mode="alongside")
        self.assertEqual(cm.exception.code, "alongside_size_missing")


class TestEncryption(unittest.TestCase):
    def test_encrypted_plan(self):
        p = plan(encryption=True, passphrase_set=True)
        root = next(x for x in p["partitions"] if x["role"] == "root")
        self.assertEqual(root["filesystem"], "luks2+ext4")
        joined = "\n".join(argv_strings(p))
        self.assertIn("cryptsetup luksFormat --type luks2", joined)
        self.assertIn("cryptsetup open /dev/sda2 flarium-root", joined)
        self.assertIn("mkfs.ext4 -L flarium-root /dev/mapper/flarium-root", joined)
        # initramfs MUST carry the cryptsetup hook or boot cannot unlock
        self.assertIn("mkinitfs -F base keymap kms cryptsetup", joined)
        self.assertEqual(p["encryption"]["initramfs_hook"], "cryptsetup")
        self.assertIn("/etc/crypttab", p["files_to_write"])
        self.assertFalse(p["encryption"]["passphrase_in_plan"])

    def test_encryption_without_passphrase_refused(self):
        with self.assertRaises(mod.PlanError) as cm:
            plan(encryption=True)
        self.assertEqual(cm.exception.code, "encryption_without_passphrase")

    def test_passphrase_value_never_accepted(self):
        with self.assertRaises(mod.PlanError) as cm:
            plan(encryption=True, passphrase_set=True, passphrase="hunter2")
        self.assertEqual(cm.exception.code, "secret_in_plan")


class TestRefusalsAndValidation(unittest.TestCase):
    def test_disk_too_small(self):
        with self.assertRaises(mod.PlanError) as cm:
            plan(disk_size_gib=8)
        self.assertEqual(cm.exception.code, "disk_too_small")
        plan(disk_size_gib=16)  # boundary: exactly 16 GiB is allowed

    def test_manual_requires_esp_and_root(self):
        for spec in ([{"role": "root", "size_gib": 64}],
                     [{"role": "esp", "size_gib": 0.5}],
                     []):
            with self.assertRaises(mod.PlanError) as cm:
                plan(mode="manual", manual_partitions=spec)
            self.assertEqual(cm.exception.code, "manual_incomplete")

    def test_manual_ok_and_overflow_refused(self):
        p = plan(mode="manual", manual_partitions=[
            {"role": "esp", "size_gib": 0.5},
            {"role": "root", "size_gib": 64},
            {"role": "home", "size_gib": 32, "format": False}])
        self.assertEqual([x["role"] for x in p["partitions"]],
                         ["esp", "root", "home"])
        with self.assertRaises(mod.PlanError) as cm:
            plan(mode="manual", manual_partitions=[
                {"role": "esp", "size_gib": 0.5},
                {"role": "root", "size_gib": 200}])
        self.assertEqual(cm.exception.code, "manual_overflow")

    def test_hostname_validation(self):
        for bad in ("-flarium", "flarium-", "fla rium", "fla_rium", "a" * 64, ""):
            with self.assertRaises(mod.PlanError, msg=bad):
                plan(hostname=bad)
        plan(hostname="flarium-ember2")  # valid

    def test_username_validation(self):
        for bad in ("Root", "root", "1alyshia", "aly shia", "a" * 33, ""):
            with self.assertRaises(mod.PlanError, msg=bad):
                plan(username=bad)
        plan(username="aly_shia-2")  # valid

    def test_other_validation(self):
        for over, code in (({"mode": "wipe"}, "bad_mode"),
                           ({"profile": "gamer"}, "bad_profile"),
                           ({"timezone": "Chicago"}, "bad_timezone"),
                           ({"language": "english"}, "bad_language"),
                           ({"disk_device": "sda"}, "bad_device")):
            with self.assertRaises(mod.PlanError) as cm:
                plan(**over)
            self.assertEqual(cm.exception.code, code)


class TestSchemaAndSafety(unittest.TestCase):
    def test_json_schema_keys(self):
        p = plan(encryption=True, passphrase_set=True, profile="light")
        self.assertEqual(set(p), {"schema_version", "dry_run", "executes",
                                  "inputs", "disk", "partitions", "swap",
                                  "encryption", "boot", "system", "commands",
                                  "files_to_write", "warnings", "notes"})
        self.assertTrue(p["dry_run"])
        self.assertFalse(p["executes"])
        for c in p["commands"]:
            self.assertEqual(set(c), {"phase", "argv", "description", "destructive"})
            self.assertIsInstance(c["argv"], list)
        json.dumps(p)  # fully JSON-serializable

    def test_no_execute_path_in_source(self):
        with open(os.path.join(HERE, "flarium-install-plan.py"),
                  encoding="utf-8") as fh:
            src = fh.read()
        # imports/calls only — the docstring may *mention* these words
        for banned in ("import subprocess", "import os", "os.system(",
                       "os.popen(", "eval(", "exec(", "Popen", "check_output"):
            self.assertNotIn(banned, src)

    def test_cli_json_and_execute_refusal(self):
        script = os.path.join(HERE, "flarium-install-plan.py")
        out = subprocess.run([sys.executable, script, "--disk-size-gib", "64",
                              "--format", "json"],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(json.loads(out.stdout)["dry_run"])
        out = subprocess.run([sys.executable, script, "--disk-size-gib", "64",
                              "--execute"],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 2)
        self.assertIn("REFUSED", out.stderr)

    def test_human_summary_mentions_plan_only(self):
        text = mod.human_summary(plan())
        self.assertIn("dry-run, nothing executed", text)
        self.assertIn("WARNING: ERASE", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
