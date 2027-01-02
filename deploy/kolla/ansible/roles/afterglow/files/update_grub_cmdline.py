#!/usr/bin/env python3
"""Compute an /etc/default/grub update for the Afterglow IOMMU/VFIO kernel arguments.

Reads the current file on stdin and prints ``{"changed": bool, "content": str}``.
Nothing is written here; the playbook applies the result with a backed-up copy.

Arguments are ``key=value`` kernel parameters:

* ``vfio-pci.ids`` is *replaced*: every existing ``vfio-pci.ids=`` token in
  ``GRUB_CMDLINE_LINUX`` and ``GRUB_CMDLINE_LINUX_DEFAULT`` is removed and the
  requested one is written once. Duplicates would otherwise survive, and the
  last one on the kernel command line wins.
* every other key is *ensured*: an existing token with that key, wherever it
  is, is kept; otherwise the token is appended to ``GRUB_CMDLINE_LINUX``. An
  existing ``off`` value is refused instead of silently left in place.
"""

from __future__ import annotations

import json
import re
import sys

REPLACED_KEYS = {"vfio-pci.ids"}
_VARIABLES = ("GRUB_CMDLINE_LINUX", "GRUB_CMDLINE_LINUX_DEFAULT")
_ASSIGNMENT = re.compile(r'^(GRUB_CMDLINE_LINUX(?:_DEFAULT)?)="([^"]*)"$')
_ANY_ASSIGNMENT = re.compile(r"^\s*(GRUB_CMDLINE_LINUX(?:_DEFAULT)?)\s*=")
_REQUESTED = re.compile(r"^[A-Za-z0-9_.\-]+=[A-Za-z0-9_.,:\-]+$")


def _key(token: str) -> str:
    return token.partition("=")[0]


def _locate(lines: list[str]) -> dict[str, int]:
    found: dict[str, list[int]] = {name: [] for name in _VARIABLES}
    for number, line in enumerate(lines):
        match = _ANY_ASSIGNMENT.match(line)
        if match is None:
            continue
        if _ASSIGNMENT.match(line) is None:
            raise ValueError(
                f"{match.group(1)} is not a single double-quoted assignment; refusing to edit an unsupported GRUB file"
            )
        found[match.group(1)].append(number)
    for name, numbers in found.items():
        if len(numbers) > 1:
            raise ValueError(f"{name} is assigned {len(numbers)} times; refusing to edit an ambiguous GRUB file")
    if not found["GRUB_CMDLINE_LINUX"]:
        raise ValueError("GRUB_CMDLINE_LINUX is not assigned; refusing to edit an unsupported GRUB file")
    return {name: numbers[0] for name, numbers in found.items() if numbers}


def update(text: str, requested: list[str]) -> dict:
    if not requested:
        raise ValueError("no kernel arguments were requested")
    for token in requested:
        if _REQUESTED.fullmatch(token) is None:
            raise ValueError(f"unsupported kernel argument: {token!r}")
    lines = text.split("\n")
    where = _locate(lines)
    values = {name: _ASSIGNMENT.match(lines[number]).group(2).split() for name, number in where.items()}
    original = {name: list(tokens) for name, tokens in values.items()}

    for wanted in requested:
        key = _key(wanted)
        existing = [(name, token) for name, tokens in values.items() for token in tokens if _key(token) == key]
        if key in REPLACED_KEYS:
            if len(existing) == 1 and existing[0][1] == wanted:
                continue
            for name in values:
                values[name] = [token for token in values[name] if _key(token) != key]
            values["GRUB_CMDLINE_LINUX"].append(wanted)
            continue
        for _, token in existing:
            if token.partition("=")[2].split(",")[0] == "off":
                raise ValueError(f"existing kernel argument {token!r} disables the requested {wanted!r}")
        if not existing:
            values["GRUB_CMDLINE_LINUX"].append(wanted)

    changed = False
    for name, number in where.items():
        if values[name] == original[name]:
            continue
        changed = True
        lines[number] = f'{name}="{" ".join(values[name])}"'
    return {"changed": changed, "content": "\n".join(lines)}


def main() -> int:
    try:
        print(json.dumps(update(sys.stdin.read(), sys.argv[1:]), separators=(",", ":")))
    except ValueError as error:
        print(f"unable to compute GRUB kernel arguments: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
