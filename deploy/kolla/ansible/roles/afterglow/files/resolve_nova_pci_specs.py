#!/usr/bin/env python3
"""Resolve the effective Kolla Nova-compute PCI allow-list without exposing config."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_SECTION = re.compile(r"^\s*\[(.+)\]\s*$")
_HOST = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,254}$")
_OPTION = re.compile(r"^\s*(device_spec|passthrough_whitelist)\s*[=:]\s*(.*?)\s*$", re.IGNORECASE)


def _validate_specs(value, source: str) -> list[dict]:
    if value is None or value == "":
        return []
    if isinstance(value, dict):
        values = [value]
    elif isinstance(value, list):
        values = value
    else:
        raise ValueError(f"PCI specs in {source} must be a JSON object or list")
    if any(not isinstance(item, dict) for item in values):
        raise ValueError(f"PCI specs in {source} must contain only JSON objects")
    return values


def _decode_values(raw_values: list[str], source: str) -> list[dict]:
    result = []
    for raw in raw_values:
        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ValueError(f"invalid JSON PCI spec in {source}") from error
        result.extend(_validate_specs(decoded, source))
    return result


def _pci_options(path: Path) -> dict[str, list[dict]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise ValueError(f"cannot read Nova override file {path}") from error

    raw_options: dict[str, list[str]] = {}
    section = ""
    pending_key: str | None = None
    pending_value = ""

    def flush() -> None:
        nonlocal pending_key, pending_value
        if pending_key is not None:
            raw_options.setdefault(pending_key, []).append(pending_value)
        pending_key = None
        pending_value = ""

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";")):
            continue
        section_match = _SECTION.fullmatch(line)
        if section_match:
            flush()
            section = section_match.group(1).strip().casefold()
            continue
        if section != "pci":
            continue
        option_match = _OPTION.fullmatch(line)
        if option_match:
            flush()
            pending_key = option_match.group(1).casefold()
            pending_value = option_match.group(2)
        elif line[:1].isspace() and pending_key is not None:
            pending_value += "\n" + stripped
        else:
            flush()
    flush()
    if len(raw_options) > 1:
        raise ValueError(f"both Nova PCI list options are set in {path}")
    return {key: _decode_values(values, str(path)) for key, values in raw_options.items()}


def resolve(config_root: Path, host: str, base_specs) -> list[dict]:
    if not _HOST.fullmatch(host):
        raise ValueError("invalid compute inventory hostname")
    result = _validate_specs(base_specs, "nova_pci_passthrough_whitelist")
    sources = (
        config_root / "global.conf",
        config_root / "nova.conf",
        config_root / "nova" / "nova-compute.conf",
        config_root / "nova" / host / "nova.conf",
        config_root / "nova" / host / "nova-compute.conf",
    )
    for source in sources:
        if source.exists():
            options = _pci_options(source)
            if options:
                result = next(iter(options.values()))
    return result


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: resolve_nova_pci_specs.py CONFIG_ROOT COMPUTE_HOST", file=sys.stderr)
        return 2
    try:
        specs = json.load(sys.stdin)
        resolved = resolve(Path(sys.argv[1]).expanduser(), sys.argv[2], specs)
        print(json.dumps(resolved, separators=(",", ":")))
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"unable to resolve Nova PCI device specifications: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
