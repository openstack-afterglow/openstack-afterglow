#!/usr/bin/env python3
"""Resolve Nova-approved GPU slots and their complete PCI function sets."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_BDF = re.compile(r"^([0-9a-fA-F]{4}):([0-9a-fA-F]{2}):([0-9a-fA-F]{2})\.([0-7])$")
_HEX_ID = re.compile(r"^[0-9a-fA-F]{1,4}$")
_GPU_BASE_CLASSES = {0x03, 0x12}
_COMPONENTS = (("domain", 4, 0xFFFF), ("bus", 2, 0xFF), ("slot", 2, 0x1F), ("function", 1, 0x7))


def _normalize_id(value, label: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"Nova PCI {label} must be a hexadecimal string")
    value = value.removeprefix("0x").removeprefix("0X")
    if not _HEX_ID.fullmatch(value):
        raise ValueError(f"Nova PCI {label} must be a hexadecimal string")
    return f"{int(value, 16):04x}"


def _address_fields(bdf: str) -> tuple[str, str, str, str]:
    match = _BDF.fullmatch(bdf)
    if match is None:
        raise ValueError(f"Unsupported PCI address reported by sysfs: {bdf}")
    return tuple(part.lower() for part in match.groups())


def _slot(bdf: str) -> str:
    return ":".join(_address_fields(bdf)[:3])


def _read_subsystem(path: Path):
    """Return (subsystem_vendor, subsystem_device), or None when sysfs does not expose them."""
    try:
        return (
            _normalize_id((path / "subsystem_vendor").read_text(encoding="ascii").strip(), "subsystem_vendor"),
            _normalize_id((path / "subsystem_device").read_text(encoding="ascii").strip(), "subsystem_device"),
        )
    except (OSError, UnicodeError, ValueError):
        return None


def _read_device(path: Path) -> dict:
    bdf = path.name.lower()
    _address_fields(bdf)
    try:
        vendor = _normalize_id((path / "vendor").read_text(encoding="ascii").strip(), "vendor_id")
        product = _normalize_id((path / "device").read_text(encoding="ascii").strip(), "product_id")
        pci_class = int((path / "class").read_text(encoding="ascii").strip(), 16)
    except (OSError, UnicodeError, ValueError) as error:
        raise ValueError(f"Cannot read PCI identity for {bdf}") from error
    return {
        "address": bdf,
        "vendor_id": vendor,
        "product_id": product,
        "subsystem": _read_subsystem(path),
        "class": f"0x{pci_class:06x}",
        "is_gpu": ((pci_class >> 16) & 0xFF) in _GPU_BASE_CLASSES,
        "slot": _slot(bdf),
    }


def _vfio_id(device: dict) -> str:
    """vfio-pci ``ids`` entry: vendor:device plus the subsystem pair when the kernel exposes it."""
    base = f"{device['vendor_id']}:{device['product_id']}"
    if device["subsystem"] is None:
        return base
    return f"{base}:{device['subsystem'][0]}:{device['subsystem'][1]}"


def _id_collides(selected: dict, other: dict) -> bool:
    """True when binding ``selected``'s vfio-pci ID would also match ``other``."""
    if (selected["vendor_id"], selected["product_id"]) != (other["vendor_id"], other["product_id"]):
        return False
    if selected["subsystem"] is None or other["subsystem"] is None:
        return True
    return selected["subsystem"] == other["subsystem"]


def _normalize_glob_component(value: str, width: int, maximum: int) -> str:
    value = value.strip()
    if not value or value == "*":
        return "*"
    if not _HEX_ID.fullmatch(value):
        raise ValueError("Nova string PCI addresses require hexadecimal fields or '*' wildcards")
    number = int(value, 16)
    if number > maximum:
        raise ValueError("Nova string PCI address field is out of range")
    return f"{number:0{width}x}"


def _string_address_patterns(address: str) -> tuple[str, str, str, str]:
    dbs, separator, function = address.partition(".")
    fields = dbs.split(":") if dbs else []
    if len(fields) > 3:
        raise ValueError("Nova string PCI address has too many fields")
    fields = ["*"] * (3 - len(fields)) + fields
    if separator and function.strip():
        fields.append(function.strip())
    else:
        fields.append("*")
    return tuple(
        _normalize_glob_component(value, width, maximum)
        for value, (_, width, maximum) in zip(fields, _COMPONENTS)
    )


def _address_matches(address, bdf: str) -> bool:
    actual = _address_fields(bdf)
    if isinstance(address, str):
        patterns = _string_address_patterns(address)
        return all(pattern == "*" or pattern == value for pattern, value in zip(patterns, actual))
    if isinstance(address, dict):
        allowed = {name for name, _, _ in _COMPONENTS}
        if not set(address) <= allowed:
            raise ValueError("Nova PCI address object has unsupported fields")
        for name, value in zip((name for name, _, _ in _COMPONENTS), actual):
            pattern = address.get(name, ".*")
            if not isinstance(pattern, str):
                raise ValueError("Nova PCI address regex fields must be strings")
            try:
                if re.match(pattern, value) is None:
                    return False
            except re.error as error:
                raise ValueError("Nova PCI address contains an invalid regular expression") from error
        return True
    raise ValueError("Nova PCI address must be a string or an object")


def _spec_matches(spec: dict, device: dict) -> bool:
    if "devname" in spec:
        # Nova's device-name selector is not a stable physical GPU identity.
        return False
    vendor = spec.get("vendor_id")
    product = spec.get("product_id")
    address = spec.get("address")
    has_identity = False
    for field, value, actual in (("vendor_id", vendor, device["vendor_id"]), ("product_id", product, device["product_id"])):
        if value is None:
            continue
        has_identity = has_identity or value != "*"
        if value != "*" and actual != _normalize_id(value, field):
            return False
    if address is not None:
        has_identity = True
        if not _address_matches(address, device["address"]):
            return False
    if not has_identity:
        raise ValueError("Nova PCI spec does not identify devices by vendor/product or address")
    return True


def discover(specs, sysfs_root: Path = Path("/sys/bus/pci/devices")) -> dict:
    if not isinstance(specs, list) or not specs or any(not isinstance(spec, dict) for spec in specs):
        raise ValueError("No Nova PCI device specifications were supplied")
    try:
        paths = sorted(sysfs_root.iterdir())
    except OSError as error:
        raise ValueError(f"Cannot enumerate PCI devices in {sysfs_root}") from error
    devices = {}
    for path in paths:
        if _BDF.fullmatch(path.name):
            devices[path.name.lower()] = _read_device(path)

    gpu_addresses = sorted(
        device["address"]
        for device in devices.values()
        if device["is_gpu"] and any(_spec_matches(spec, device) for spec in specs)
    )
    if not gpu_addresses:
        raise ValueError("Nova PCI specs matched no display or processing-accelerator devices")

    selected_slots = {_slot(address) for address in gpu_addresses}
    functions = sorted(
        (device for device in devices.values() if device["slot"] in selected_slots),
        key=lambda device: device["address"],
    )
    selected_addresses = {device["address"] for device in functions}
    outside_devices = [device for device in devices.values() if device["address"] not in selected_addresses]
    ids = sorted({_vfio_id(device) for device in functions})
    for device in functions:
        outside = sorted(other["address"] for other in outside_devices if _id_collides(device, other))
        if outside:
            raise ValueError(
                f"PCI ID {_vfio_id(device)} also exists outside Nova-selected GPU slots at {', '.join(outside)}; "
                "refusing vfio-pci.ids because it would bind unapproved devices"
            )
    return {
        "gpu_addresses": gpu_addresses,
        "functions": [device["address"] for device in functions],
        "ids": ids,
    }


def main() -> int:
    if len(sys.argv) not in (2, 3):
        print("usage: discover_gpu_pci_functions.py SPECS_JSON [SYSFS_ROOT]", file=sys.stderr)
        return 2
    root = Path(sys.argv[2]) if len(sys.argv) == 3 else Path("/sys/bus/pci/devices")
    try:
        specs = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
        result = discover(specs, root)
        print(json.dumps(result, separators=(",", ":")))
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
        print(f"unable to resolve Nova GPU PCI functions: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
