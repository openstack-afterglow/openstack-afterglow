#!/usr/bin/env python3
"""Unit tests for Nova-spec to GPU-function VFIO selection."""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ROOT / "deploy/kolla/ansible/roles/afterglow/files"


def load_helper(filename):
    spec = importlib.util.spec_from_file_location(filename[:-3], FILES / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RESOLVER = load_helper("resolve_nova_pci_specs.py")
DISCOVERY = load_helper("discover_gpu_pci_functions.py")


def write_device(root: Path, bdf: str, vendor: str, product: str, pci_class: str) -> None:
    path = root / bdf
    path.mkdir()
    (path / "vendor").write_text(f"0x{vendor}\n", encoding="ascii")
    (path / "device").write_text(f"0x{product}\n", encoding="ascii")
    (path / "class").write_text(f"0x{pci_class}\n", encoding="ascii")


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


if __name__ == "__main__":
    unittest.main()
