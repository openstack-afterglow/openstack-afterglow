#!/usr/bin/env python3
"""Tests for the read-only GPU IOMMU-group preflight."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ROOT / "deploy/kolla/ansible/roles/afterglow/files"


def load(filename):
    spec = importlib.util.spec_from_file_location(filename[:-3], FILES / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PREFLIGHT = load("gpu_group_preflight.py")
DISCOVERY = load("discover_gpu_pci_functions.py")
GPU_SPEC = [{"vendor_id": "10de", "product_id": "1b06"}]
GPU_ID = "10de:1b06:19da:1470"
AUDIO_ID = "10de:10ef:19da:1470"


class Host:
    """A fake /sys/bus/pci/devices tree with IOMMU groups and driver links."""

    def __init__(self, directory: Path):
        self.pci = directory / "pci"
        self.groups = directory / "groups"
        self.pci.mkdir()
        self.groups.mkdir()

    def device(self, bdf, vendor, product, pci_class, *, subsystem=("19da", "1470"), group=None, driver=None):
        path = self.pci / bdf
        path.mkdir()
        (path / "vendor").write_text(f"0x{vendor}\n")
        (path / "device").write_text(f"0x{product}\n")
        (path / "class").write_text(f"0x{pci_class}\n")
        (path / "subsystem_vendor").write_text(f"0x{subsystem[0]}\n")
        (path / "subsystem_device").write_text(f"0x{subsystem[1]}\n")
        if group is not None:
            members = self.groups / str(group) / "devices"
            members.mkdir(parents=True, exist_ok=True)
            (members / bdf).mkdir()
            (path / "iommu_group").symlink_to(self.groups / str(group))
        if driver is not None:
            (path / "driver").symlink_to(f"../../../bus/pci/drivers/{driver}")

    def card(self, slot, group, *, audio_driver="vfio-pci", gpu_driver="vfio-pci"):
        self.device(f"0000:{slot}:00.0", "10de", "1b06", "030000", group=group, driver=gpu_driver)
        self.device(f"0000:{slot}:00.1", "10de", "10ef", "040300", group=group, driver=audio_driver)

    def evaluate(self, cmdline="", specs=GPU_SPEC):
        return PREFLIGHT.evaluate(specs, pci_root=self.pci, cmdline=cmdline, discovery=DISCOVERY, host="dms-test")


def boot(*ids):
    return "BOOT_IMAGE=/vmlinuz root=/dev/sda ro intel_iommu=on vfio-pci.ids=" + ",".join(ids)


class GroupViabilityTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.host = Host(Path(self._tmp.name))

    def test_audio_on_vfio_and_in_boot_ids_is_ready(self):
        self.host.card("02", 54)
        report = self.host.evaluate(boot(GPU_ID, AUDIO_ID))
        self.assertTrue(report["ready"])
        self.assertEqual(report["models"], {"10de:1b06": True})
        self.assertEqual(report["gpus"][0]["group_mates"][0]["driver"], "vfio-pci")

    def test_audio_on_host_driver_blocks(self):
        self.host.card("02", 54, audio_driver="snd_hda_intel")
        report = self.host.evaluate(boot(GPU_ID, AUDIO_ID))
        self.assertFalse(report["ready"])
        self.assertIn("group_mate_host_driver:0000:02:00.1=snd_hda_intel", report["gpus"][0]["reasons"])

    def test_runtime_only_binding_is_not_enough(self):
        # vfio-pci now (driver_override) but absent from the kernel command line: a reboot unbinds it.
        self.host.card("02", 54)
        report = self.host.evaluate("BOOT_IMAGE=/vmlinuz ro")
        self.assertFalse(report["ready"])
        self.assertIn("group_mate_not_in_boot_vfio_ids:0000:02:00.1", report["gpus"][0]["reasons"])

    def test_unbound_audio_covered_by_boot_ids_is_ready(self):
        self.host.card("02", 54, audio_driver=None)
        self.assertTrue(self.host.evaluate(boot(AUDIO_ID))["ready"])

    def test_pci_bridges_in_the_group_are_ignored(self):
        self.host.card("02", 54)
        self.host.device("0000:00:01.0", "8086", "1901", "060400", group=54, driver="pcieport")
        report = self.host.evaluate(boot(AUDIO_ID))
        self.assertTrue(report["ready"])
        self.assertEqual([mate["address"] for mate in report["gpus"][0]["group_mates"]], ["0000:02:00.1"])

    def test_other_endpoint_in_the_group_must_also_be_persistently_vfio(self):
        self.host.card("02", 54)
        self.host.device("0000:03:00.0", "1234", "5678", "0c0330", group=54, driver="xhci_hcd")
        report = self.host.evaluate(boot(AUDIO_ID))
        self.assertFalse(report["ready"])
        self.assertIn("group_mate_host_driver:0000:03:00.0=xhci_hcd", report["gpus"][0]["reasons"])

    def test_boot_id_with_other_subsystem_does_not_cover_the_audio_function(self):
        self.host.card("02", 54)
        report = self.host.evaluate(boot("10de:10ef:10de:0000"))
        self.assertFalse(report["ready"])
        self.assertTrue(self.host.evaluate(boot("10de:10ef"))["ready"], "a two-part id matches every subsystem")

    def test_last_vfio_ids_token_wins_like_a_module_parameter(self):
        self.host.card("02", 54)
        cmdline = f"ro vfio-pci.ids={AUDIO_ID} quiet vfio-pci.ids={GPU_ID}"
        report = self.host.evaluate(cmdline)
        self.assertFalse(report["ready"])
        self.assertEqual(report["boot_vfio_ids"], [GPU_ID])

    def test_missing_iommu_group_blocks(self):
        self.host.device("0000:02:00.0", "10de", "1b06", "030000", driver="vfio-pci")
        report = self.host.evaluate(boot(GPU_ID))
        self.assertFalse(report["ready"])
        self.assertEqual(report["gpus"][0]["reasons"], ["iommu_group_missing"])

    def test_model_is_ready_only_when_every_card_of_that_model_is(self):
        self.host.card("02", 54)
        self.host.card("03", 55, audio_driver="snd_hda_intel")
        report = self.host.evaluate(boot(GPU_ID, AUDIO_ID))
        self.assertEqual([gpu["ready"] for gpu in report["gpus"]], [True, False])
        self.assertEqual(report["models"], {"10de:1b06": False})
        self.assertFalse(report["ready"])

    def test_host_without_nova_gpu_reports_no_verdict(self):
        self.host.device("0000:01:00.0", "8086", "1234", "030000", group=1, driver="i915")
        report = self.host.evaluate(boot(AUDIO_ID))
        self.assertIsNone(report["ready"])
        self.assertEqual(report["reason"], "no_nova_gpu")
        self.assertEqual(report["gpus"], [])

    def test_invalid_nova_specs_are_not_swallowed(self):
        self.host.card("02", 54)
        with self.assertRaises(ValueError):
            self.host.evaluate(boot(AUDIO_ID), specs=[])


class CommandLineTests(unittest.TestCase):
    def run_cli(self, *, audio_driver):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            host = Host(directory)
            host.card("02", 54, audio_driver=audio_driver)
            specs = directory / "specs.json"
            specs.write_text(json.dumps(GPU_SPEC))
            cmdline = directory / "cmdline"
            cmdline.write_text(boot(GPU_ID, AUDIO_ID))
            return subprocess.run(
                [sys.executable, str(FILES / "gpu_group_preflight.py"), "--specs", str(specs), "--cmdline", str(cmdline), "--pci-root", str(host.pci), "--host", "dms-test"],
                capture_output=True,
                text=True,
            )

    def test_exit_code_zero_when_ready_and_three_when_not(self):
        ready = self.run_cli(audio_driver="vfio-pci")
        self.assertEqual(ready.returncode, 0, ready.stderr)
        self.assertTrue(json.loads(ready.stdout)["ready"])
        blocked = self.run_cli(audio_driver="snd_hda_intel")
        self.assertEqual(blocked.returncode, 3, blocked.stderr)
        self.assertFalse(json.loads(blocked.stdout)["ready"])

    def test_unreadable_input_exits_two(self):
        result = subprocess.run([sys.executable, str(FILES / "gpu_group_preflight.py"), "--specs", "/nonexistent"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
