#!/usr/bin/env python3
"""Read-only check: can this host pass a GPU through without its audio companion alias?

Nova claims a GPU alias and an audio alias independently, so a flavor that also asks for the
audio function may receive it from another card. Dropping the audio alias is safe only when VFIO
can still open the GPU's IOMMU group, which requires every endpoint in that group to be bound to
``vfio-pci`` (or unbound) now AND after a reboot. This helper reports exactly that, per GPU and
per GPU model (``vendor:product``), without changing anything on the host.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

PCI_BRIDGE_BASE_CLASS = 0x06
_BOOT_IDS = re.compile(r"(?:^|\s)vfio-pci\.ids=(\S+)")
_HEX4 = re.compile(r"^[0-9a-f]{4}$")


def load_discovery(path: Path):
    spec = importlib.util.spec_from_file_location("discover_gpu_pci_functions", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def parse_boot_ids(cmdline: str) -> list[tuple[str, ...]]:
    """vfio-pci ids the kernel actually booted with. The last token wins, as it does for module parameters."""
    tokens = _BOOT_IDS.findall(cmdline)
    if not tokens:
        return []
    entries = []
    for raw in tokens[-1].split(","):
        parts = [part.strip().lower().removeprefix("0x") for part in raw.split(":")]
        if len(parts) >= 4 and all(_HEX4.fullmatch(part) for part in parts[:4]):
            entries.append(tuple(parts[:4]))
        elif len(parts) >= 2 and all(_HEX4.fullmatch(part) for part in parts[:2]):
            entries.append(tuple(parts[:2]))
    return entries


def _in_boot_ids(device: dict, boot_ids: list[tuple[str, ...]]) -> bool:
    for entry in boot_ids:
        if entry[:2] != (device["vendor_id"], device["product_id"]):
            continue
        if len(entry) == 2:
            return True
        if device["subsystem"] is not None and tuple(device["subsystem"]) == entry[2:]:
            return True
    return False


def _driver(device_path: Path):
    link = device_path / "driver"
    if not link.is_symlink():
        return None
    return Path(os.readlink(link)).name


def _group_members(device_path: Path):
    group = device_path / "iommu_group"
    if not group.exists():
        return None, []
    resolved = Path(os.path.realpath(group))
    try:
        members = sorted(entry.name.lower() for entry in (resolved / "devices").iterdir())
    except OSError:
        members = []
    return resolved.name, members


def _gpu_report(discovery, pci_root: Path, address: str, boot_ids) -> dict:
    gpu = discovery._read_device(pci_root / address)
    reasons: list[str] = []
    group, member_addresses = _group_members(pci_root / address)
    members = []
    if group is None:
        reasons.append("iommu_group_missing")
    for member_address in member_addresses:
        if member_address == address:
            continue
        try:
            member = discovery._read_device(pci_root / member_address)
        except ValueError:
            reasons.append(f"group_mate_unreadable:{member_address}")
            continue
        if int(member["class"], 16) >> 16 == PCI_BRIDGE_BASE_CLASS:
            continue
        driver = _driver(pci_root / member_address)
        persistent = _in_boot_ids(member, boot_ids)
        members.append(
            {
                "address": member_address,
                "id": discovery._vfio_id(member),
                "class": member["class"],
                "driver": driver,
                "in_boot_vfio_ids": persistent,
            }
        )
        if driver not in (None, "vfio-pci"):
            reasons.append(f"group_mate_host_driver:{member_address}={driver}")
        if not persistent:
            reasons.append(f"group_mate_not_in_boot_vfio_ids:{member_address}")
    return {
        "address": address,
        "model": f"{gpu['vendor_id']}:{gpu['product_id']}",
        "id": discovery._vfio_id(gpu),
        "iommu_group": group,
        "driver": _driver(pci_root / address),
        "group_mates": members,
        "ready": not reasons,
        "reasons": sorted(reasons),
    }


def evaluate(specs, *, pci_root: Path, cmdline: str, discovery, host: str = "") -> dict:
    """Return the readiness verdict for one host. ``discovery.discover`` rejects unusable Nova specs."""
    report = {
        "host": host,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "boot_vfio_ids": [":".join(entry) for entry in parse_boot_ids(cmdline)],
        "ready": None,
        "gpus": [],
        "models": {},
    }
    try:
        found = discovery.discover(specs, pci_root)
    except ValueError as error:
        if "matched no display" not in str(error):
            raise
        report["reason"] = "no_nova_gpu"
        return report
    boot_ids = parse_boot_ids(cmdline)
    report["gpus"] = [_gpu_report(discovery, pci_root, address, boot_ids) for address in found["gpu_addresses"]]
    for gpu in report["gpus"]:
        report["models"][gpu["model"]] = report["models"].get(gpu["model"], True) and gpu["ready"]
    report["ready"] = all(gpu["ready"] for gpu in report["gpus"])
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--specs", default="-", help="Nova PCI specs JSON file, or - for stdin")
    parser.add_argument("--cmdline", default="/proc/cmdline")
    parser.add_argument("--pci-root", default="/sys/bus/pci/devices")
    parser.add_argument("--discovery", default=str(Path(__file__).with_name("discover_gpu_pci_functions.py")))
    parser.add_argument("--host", default="")
    args = parser.parse_args(argv)
    try:
        specs = json.load(sys.stdin if args.specs == "-" else open(args.specs, encoding="utf-8"))
        cmdline = Path(args.cmdline).read_text(encoding="utf-8")
        report = evaluate(
            specs,
            pci_root=Path(args.pci_root),
            cmdline=cmdline,
            discovery=load_discovery(Path(args.discovery)),
            host=args.host,
        )
    except (OSError, ValueError) as error:
        print(f"gpu_group_preflight: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 3 if report["ready"] is False else 0


if __name__ == "__main__":
    sys.exit(main())
