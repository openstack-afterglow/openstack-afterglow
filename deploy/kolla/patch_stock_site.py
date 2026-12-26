#!/usr/bin/env python3
"""Install or remove exact Afterglow imports in Kolla stock playbooks."""

from __future__ import annotations

import argparse
import os
import stat
import sys
from pathlib import Path

SITE_MARKERS = ("# BEGIN openstack-afterglow plugin", "# END openstack-afterglow plugin")
SITE_IMPORT = "afterglow-site.yml"
HOST_MARKERS = (
    "# BEGIN openstack-afterglow host bootstrap",
    "# END openstack-afterglow host bootstrap",
)
HOST_IMPORT = "afterglow-host-bootstrap.yml"


def fail(message: str) -> None:
    raise RuntimeError(message)


def managed_block_bounds(original: str, begin: str, end: str) -> tuple[int, int]:
    start = original.index(begin)
    end_offset = original.index(end)
    if end_offset < start:
        fail("managed marker is malformed")
    finish = end_offset + len(end)
    if original[finish : finish + 1] == "\n":
        finish += 1
    return start, finish


def patch(path: Path, action: str, *, host_bootstrap: bool = False) -> None:
    begin, end = HOST_MARKERS if host_bootstrap else SITE_MARKERS
    import_name = HOST_IMPORT if host_bootstrap else SITE_IMPORT
    block = f"{begin}\n- import_playbook: {import_name}\n{end}\n"
    try:
        original = path.read_text(encoding="utf-8")
        original_stat = path.stat()
    except OSError as error:
        fail(f"cannot read {path}: {error}")

    begin_count = original.count(begin)
    end_count = original.count(end)
    if begin_count != end_count or begin_count > 1:
        fail(f"managed marker in {path} is malformed")

    if action == "install":
        if begin_count:
            start, finish = managed_block_bounds(original, begin, end)
            if original[start:finish] != block:
                fail(f"managed block in {path} does not match the expected content")
            return
        updated = original.rstrip() + "\n\n" + block
    else:
        if not begin_count:
            return
        start, finish = managed_block_bounds(original, begin, end)
        if original[start:finish] != block:
            fail(f"managed block in {path} does not match the expected content")
        updated = (original[:start].rstrip() + "\n" + original[finish:].lstrip("\n")).rstrip() + "\n"

    temporary = path.with_name(f".{path.name}.afterglow.tmp")
    try:
        temporary.write_text(updated, encoding="utf-8")
        os.chmod(temporary, stat.S_IMODE(original_stat.st_mode))
        os.chown(temporary, original_stat.st_uid, original_stat.st_gid)
        os.replace(temporary, path)
    except OSError as error:
        temporary.unlink(missing_ok=True)
        fail(f"cannot update {path}: {error}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("install", "remove"))
    parser.add_argument("playbook_path", type=Path)
    parser.add_argument("--host-bootstrap", action="store_true")
    args = parser.parse_args()
    try:
        patch(args.playbook_path, args.action, host_bootstrap=args.host_bootstrap)
    except RuntimeError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

