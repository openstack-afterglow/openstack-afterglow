#!/usr/bin/env python3
"""Unit tests for Nova-spec to GPU-function VFIO selection."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ROOT / "deploy/kolla/ansible/roles/afterglow/files"
PLAY = ROOT / "deploy/kolla/ansible/roles/afterglow/tasks/iommu_bootstrap.yml"


def load_helper(filename):
    spec = importlib.util.spec_from_file_location(filename[:-3], FILES / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RESOLVER = load_helper("resolve_nova_pci_specs.py")
DISCOVERY = load_helper("discover_gpu_pci_functions.py")
GRUB = load_helper("update_grub_cmdline.py")


def write_device(root: Path, bdf: str, vendor: str, product: str, pci_class: str, subsystem=None) -> None:
    path = root / bdf
    path.mkdir()
    (path / "vendor").write_text(f"0x{vendor}\n", encoding="ascii")
    (path / "device").write_text(f"0x{product}\n", encoding="ascii")
    (path / "class").write_text(f"0x{pci_class}\n", encoding="ascii")
    if subsystem is not None:
        (path / "subsystem_vendor").write_text(f"0x{subsystem[0]}\n", encoding="ascii")
        (path / "subsystem_device").write_text(f"0x{subsystem[1]}\n", encoding="ascii")


def grub_file(linux: str = "", default: str | None = 'quiet splash') -> str:
    lines = ["# If you change this file, run 'update-grub' afterwards to update", "GRUB_DEFAULT=0", 'GRUB_TIMEOUT_STYLE=hidden']
    if default is not None:
        lines.append(f'GRUB_CMDLINE_LINUX_DEFAULT="{default}"')
    lines += [f'GRUB_CMDLINE_LINUX="{linux}"', "#GRUB_TERMINAL=console", ""]
    return "\n".join(lines)


def play_regexps() -> dict:
    text = PLAY.read_text(encoding="utf-8")
    found = {}
    for name, title in (("only", "Disable legacy modprobe.d lines"), ("mixed", "Remove legacy ids from modprobe.d")):
        match = re.search(re.escape(title) + r".*?regexp: '([^']*)'\s+replace: '([^']*)'", text, re.S)
        assert match, title
        found[name] = (match.group(1), match.group(2))
    return found


class NovaPciVfioTests(unittest.TestCase):
    def test_custom_nova_override_wins_in_kolla_source_order(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "nova").mkdir()
            (root / "nova.conf").write_text(
                '[pci]\npassthrough_whitelist = {"vendor_id":"10de","product_id":"2684"}\n',
                encoding="utf-8",
            )
            (root / "nova" / "compute-1").mkdir()
            (root / "nova" / "compute-1" / "nova-compute.conf").write_text(
                '[pci]\ndevice_spec = [{"vendor_id":"10de","product_id":"2704"}]\n',
                encoding="utf-8",
            )
            result = RESOLVER.resolve(
                root,
                "compute-1",
                [{"vendor_id": "10de", "product_id": "2484"}],
            )
        self.assertEqual(result, [{"vendor_id": "10de", "product_id": "2704"}])

    def test_device_spec_json_lists_and_multiline_values_are_parsed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "nova.conf").write_text(
                '[pci]\ndevice_spec = [{"vendor_id":"10de",\n'
                '                "product_id":"2684"},\n'
                '               {"vendor_id":"10de", "product_id":"2704"}]\n',
                encoding="utf-8",
            )
            result = RESOLVER.resolve(root, "compute-1", [])
        self.assertEqual(
            result,
            [
                {"vendor_id": "10de", "product_id": "2684"},
                {"vendor_id": "10de", "product_id": "2704"},
            ],
        )

    def test_vendor_product_specs_select_all_gpu_cards_and_same_slot_functions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_device(root, "0000:65:00.0", "10de", "2684", "030000")
            write_device(root, "0000:65:00.1", "10de", "22ba", "040300")
            write_device(root, "0000:65:00.2", "10de", "1ad8", "0c0330")
            write_device(root, "0000:66:00.0", "10de", "2684", "030000")
            write_device(root, "0000:66:00.1", "10de", "22ba", "040300")
            write_device(root, "0000:66:00.2", "10de", "1ad8", "0c0330")
            write_device(root, "0000:67:00.0", "10de", "2704", "030000")
            result = DISCOVERY.discover(
                [{"vendor_id": "10de", "product_id": "2684"}],
                root,
            )
        self.assertEqual(result["gpu_addresses"], ["0000:65:00.0", "0000:66:00.0"])
        self.assertEqual(
            result["functions"],
            [
                "0000:65:00.0",
                "0000:65:00.1",
                "0000:65:00.2",
                "0000:66:00.0",
                "0000:66:00.1",
                "0000:66:00.2",
            ],
        )
        self.assertEqual(result["ids"], ["10de:1ad8", "10de:22ba", "10de:2684"])

    def test_address_selected_identical_gpu_fails_closed_before_id_binding(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_device(root, "0000:65:00.0", "10de", "2684", "030000")
            write_device(root, "0000:65:00.1", "10de", "22ba", "040300")
            write_device(root, "0000:66:00.0", "10de", "2684", "030000")
            write_device(root, "0000:66:00.1", "10de", "22ba", "040300")
            with self.assertRaisesRegex(ValueError, "outside Nova-selected GPU slots"):
                DISCOVERY.discover(
                    [{"vendor_id": "10de", "product_id": "2684", "address": "0000:65:00.0"}],
                    root,
                )

    def test_nested_nova_address_regex_selects_gpu_function(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_device(root, "0000:65:00.0", "10de", "2684", "030000")
            write_device(root, "0000:65:00.1", "10de", "22ba", "040300")
            write_device(root, "0000:66:00.0", "10de", "2704", "030000")
            result = DISCOVERY.discover(
                [
                    {
                        "vendor_id": "10de",
                        "product_id": "2684",
                        "address": {"domain": ".*", "bus": "65", "slot": "00", "function": "0"},
                    }
                ],
                root,
            )
        self.assertEqual(result["gpu_addresses"], ["0000:65:00.0"])
        self.assertEqual(result["functions"], ["0000:65:00.0", "0000:65:00.1"])

    def test_non_gpu_specs_do_not_become_vfio_gpu_targets(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_device(root, "0000:65:00.0", "8086", "10fb", "020000")
            with self.assertRaisesRegex(ValueError, "matched no display or processing-accelerator"):
                DISCOVERY.discover([{"vendor_id": "8086", "product_id": "10fb"}], root)

    def test_same_id_cards_with_different_subsystems_are_told_apart(self):
        # dms-compute10: two RTX 3060 LHR (10de:2504) and audio (10de:228e); Nova approves only slot 03.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_device(root, "0000:03:00.0", "10de", "2504", "030000", ("7377", "2000"))
            write_device(root, "0000:03:00.1", "10de", "228e", "040300", ("7377", "2000"))
            write_device(root, "0000:04:00.0", "10de", "2504", "030000", ("1462", "397d"))
            write_device(root, "0000:04:00.1", "10de", "228e", "040300", ("1462", "397d"))
            result = DISCOVERY.discover(
                [
                    {"vendor_id": "10de", "product_id": "2504", "address": "0000:03:00.0"},
                    {"vendor_id": "10de", "product_id": "228e", "address": "0000:03:00.1"},
                ],
                root,
            )
        self.assertEqual(result["gpu_addresses"], ["0000:03:00.0"])
        self.assertEqual(result["functions"], ["0000:03:00.0", "0000:03:00.1"])
        self.assertEqual(result["ids"], ["10de:228e:7377:2000", "10de:2504:7377:2000"])

    def test_identical_subsystem_outside_the_approved_slot_still_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_device(root, "0000:03:00.0", "10de", "2504", "030000", ("7377", "2000"))
            write_device(root, "0000:03:00.1", "10de", "228e", "040300", ("7377", "2000"))
            write_device(root, "0000:04:00.0", "10de", "2504", "030000", ("7377", "2000"))
            write_device(root, "0000:04:00.1", "10de", "228e", "040300", ("7377", "2000"))
            with self.assertRaisesRegex(ValueError, "10de:2504:7377:2000 also exists outside.*0000:04:00.0"):
                DISCOVERY.discover([{"vendor_id": "10de", "product_id": "2504", "address": "0000:03:00.0"}], root)

    def test_unreadable_subsystem_on_the_other_card_is_treated_as_a_collision(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_device(root, "0000:03:00.0", "10de", "2504", "030000", ("7377", "2000"))
            write_device(root, "0000:04:00.0", "10de", "2504", "030000")
            with self.assertRaisesRegex(ValueError, "outside Nova-selected GPU slots"):
                DISCOVERY.discover([{"vendor_id": "10de", "product_id": "2504", "address": "0000:03:00.0"}], root)

    def test_every_selected_card_and_function_gets_its_own_subsystem_id(self):
        # dms-compute12: two RTX 3060 from different vendors, both approved by vendor/product.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_device(root, "0000:03:00.0", "10de", "2487", "030000", ("1043", "8866"))
            write_device(root, "0000:03:00.1", "10de", "228b", "040300", ("1043", "8866"))
            write_device(root, "0000:04:00.0", "10de", "2487", "030000", ("1458", "4096"))
            write_device(root, "0000:04:00.1", "10de", "228b", "040300", ("1458", "4096"))
            write_device(root, "0000:01:00.0", "10de", "0a60", "030000", ("10de", "0000"))
            result = DISCOVERY.discover([{"vendor_id": "10de", "product_id": "2487"}], root)
        self.assertEqual(
            result["ids"],
            ["10de:228b:1043:8866", "10de:228b:1458:4096", "10de:2487:1043:8866", "10de:2487:1458:4096"],
        )

    def test_the_helper_cli_prints_subsystem_ids(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "pci"
            root.mkdir()
            write_device(root, "0000:65:00.0", "10de", "2684", "030000", ("1569", "f296"))
            specs = Path(temporary) / "specs.json"
            specs.write_text(json.dumps([{"vendor_id": "10de", "product_id": "2684"}]), encoding="utf-8")
            done = subprocess.run(
                [sys.executable, str(FILES / "discover_gpu_pci_functions.py"), str(specs), str(root)],
                capture_output=True, text=True, check=False,
            )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["ids"], ["10de:2684:1569:f296"])


class GrubCmdlineTests(unittest.TestCase):
    DEFAULT_LINE = "intel_iommu=on iommu=pt vfio-pci.ids=10de:2204,10de:1aef vfio_iommu_type1.allow_unsafe_interrupts=1 modprobe.blacklist=nvidiafb,nouveau"
    WANT = ["intel_iommu=on", "iommu=pt", "vfio-pci.ids=10de:10ef:19da:1470,10de:1b06:19da:1470"]

    def run_update(self, text, wanted=None):
        return GRUB.update(text, wanted or self.WANT)

    def test_stale_ids_in_the_default_variable_are_replaced_not_duplicated(self):
        # dms-compute3: 3090 ids left over from earlier hardware in GRUB_CMDLINE_LINUX_DEFAULT.
        result = self.run_update(grub_file(default=self.DEFAULT_LINE))
        self.assertTrue(result["changed"])
        content = result["content"]
        self.assertEqual(content.count("vfio-pci.ids="), 1)
        self.assertIn("10de:10ef:19da:1470,10de:1b06:19da:1470", content)
        self.assertNotIn("2204", content)
        self.assertIn('GRUB_CMDLINE_LINUX_DEFAULT="intel_iommu=on iommu=pt vfio_iommu_type1.allow_unsafe_interrupts=1 modprobe.blacklist=nvidiafb,nouveau"', content)
        self.assertIn('GRUB_CMDLINE_LINUX="vfio-pci.ids=10de:10ef:19da:1470,10de:1b06:19da:1470"', content)
        self.assertEqual(content.count("intel_iommu=on"), 1)
        self.assertEqual(content.count("iommu=pt"), 1)

    def test_other_grub_lines_and_default_tokens_are_preserved(self):
        result = self.run_update(grub_file(default="quiet splash " + self.DEFAULT_LINE))
        content = result["content"]
        for kept in ("GRUB_DEFAULT=0", "GRUB_TIMEOUT_STYLE=hidden", "#GRUB_TERMINAL=console", "quiet splash", "modprobe.blacklist=nvidiafb,nouveau"):
            self.assertIn(kept, content)
        self.assertTrue(content.endswith("\n"))

    def test_a_second_run_changes_nothing(self):
        first = self.run_update(grub_file(default=self.DEFAULT_LINE))
        second = self.run_update(first["content"])
        self.assertFalse(second["changed"])
        self.assertEqual(second["content"], first["content"])

    def test_an_exact_existing_ids_token_stays_where_the_operator_put_it(self):
        default = "intel_iommu=on iommu=pt vfio-pci.ids=10de:10ef:19da:1470,10de:1b06:19da:1470"
        text = grub_file(default=default)
        result = self.run_update(text)
        self.assertFalse(result["changed"])
        self.assertEqual(result["content"], text)

    def test_duplicate_stale_ids_in_both_variables_collapse_to_one(self):
        text = grub_file(linux="vfio-pci.ids=10de:1b06,10de:10ef", default=self.DEFAULT_LINE)
        content = self.run_update(text)["content"]
        self.assertEqual(content.count("vfio-pci.ids="), 1)

    def test_missing_iommu_arguments_are_added_once_and_existing_ones_are_kept(self):
        content = self.run_update(grub_file(default="quiet intel_iommu=on,sm_on"))["content"]
        self.assertIn("intel_iommu=on,sm_on", content)
        self.assertNotIn("intel_iommu=on ", content.replace("intel_iommu=on,sm_on", ""))
        self.assertEqual(content.count("iommu=pt"), 1)

    def test_a_missing_default_variable_is_not_invented(self):
        content = self.run_update(grub_file(default=None))["content"]
        self.assertNotIn("GRUB_CMDLINE_LINUX_DEFAULT", content)
        self.assertIn("intel_iommu=on iommu=pt vfio-pci.ids=", content)

    def test_an_existing_off_value_is_refused(self):
        with self.assertRaisesRegex(ValueError, "disables"):
            self.run_update(grub_file(default="intel_iommu=off"))

    def test_unsupported_or_ambiguous_grub_files_are_refused(self):
        cases = {
            "two linux assignments": grub_file() + 'GRUB_CMDLINE_LINUX="x"\n',
            "no linux assignment": "GRUB_DEFAULT=0\n",
            "single quoted": "GRUB_CMDLINE_LINUX='quiet'\n",
            "unquoted default": 'GRUB_CMDLINE_LINUX=""\nGRUB_CMDLINE_LINUX_DEFAULT=quiet\n',
        }
        for name, text in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                self.run_update(text)

    def test_unsafe_requested_arguments_are_refused(self):
        for bad in ("vfio-pci.ids=10de:1b06;reboot", 'x="y"', "novalue"):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.run_update(grub_file(), [bad])

    def test_the_cli_reads_stdin_and_prints_json(self):
        done = subprocess.run(
            [sys.executable, str(FILES / "update_grub_cmdline.py"), *self.WANT],
            input=grub_file(default=self.DEFAULT_LINE), capture_output=True, text=True, check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(json.loads(done.stdout)["changed"])
        failed = subprocess.run(
            [sys.executable, str(FILES / "update_grub_cmdline.py"), *self.WANT],
            input="GRUB_DEFAULT=0\n", capture_output=True, text=True, check=False,
        )
        self.assertEqual(failed.returncode, 2)
        self.assertIn("unable to compute GRUB kernel arguments", failed.stderr)


class LegacyModprobeIdsTests(unittest.TestCase):
    def apply(self, text):
        patterns = play_regexps()
        for name in ("only", "mixed"):
            regexp, replace = patterns[name]
            text = re.sub(regexp, replace, text, flags=re.MULTILINE)
        return text

    def test_an_ids_only_line_is_commented_out(self):
        # dms-compute9: /etc/modprobe.d/gpu-vfio.conf
        text = "options vfio-pci ids=10de:1b06,10de:10ef\n"
        self.assertEqual(
            self.apply(text),
            "# disabled by Afterglow IOMMU bootstrap: options vfio-pci ids=10de:1b06,10de:10ef\n",
        )

    def test_other_vfio_options_survive_and_only_ids_is_removed(self):
        self.assertEqual(self.apply("options vfio-pci ids=10de:1b06 disable_vga=1\n"), "options vfio-pci disable_vga=1\n")
        self.assertEqual(self.apply("options vfio_pci disable_vga=1 ids=10de:1b06,10de:10ef\n"), "options vfio_pci disable_vga=1\n")

    def test_unrelated_and_already_disabled_lines_are_untouched_and_a_second_pass_is_a_no_op(self):
        text = (
            "options snd_hda_intel power_save=1\n"
            "# options vfio-pci ids=10de:1b06\n"
            "options vfio-pci ids=10de:1b06\n"
            "softdep nouveau pre: vfio-pci\n"
        )
        once = self.apply(text)
        self.assertIn("options snd_hda_intel power_save=1\n", once)
        self.assertIn("softdep nouveau pre: vfio-pci\n", once)
        self.assertIn("# disabled by Afterglow IOMMU bootstrap: options vfio-pci ids=10de:1b06\n", once)
        self.assertEqual(self.apply(once), once)

    def test_the_play_only_scans_for_other_files_and_keeps_a_backup(self):
        text = PLAY.read_text(encoding="utf-8")
        self.assertIn("- afterglow-vfio.conf", text)
        self.assertEqual(text.count("backup: true"), 3)


if __name__ == "__main__":
    unittest.main()
