#!/usr/bin/env python3
"""Compile tap_counter.bpf.c into tap_counter.json. Run through build.sh; nodes never run this."""

import base64
import hashlib
import json
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
SOURCE = HERE / "tap_counter.bpf.c"


def programs(data: bytes) -> dict:
    """Read program sections and their map relocations from a little-endian ELF64 object."""
    (offset,) = struct.unpack_from("<Q", data, 40)
    size, count, names_index = struct.unpack_from("<HHH", data, 58)
    sections = [struct.unpack_from("<IIQQQQIIQQ", data, offset + index * size) for index in range(count)]

    def text(section, position):
        start = sections[section][4] + position
        return data[start : data.index(b"\0", start)].decode()

    symbols = next(section for section in sections if section[1] == 2)

    def symbol(index):
        return struct.unpack_from("<IBBHQQ", data, symbols[4] + index * 24)

    functions = {}
    for index in range(symbols[5] // 24):
        name, info, _, section, _, length = symbol(index)
        if info & 15 == 2:
            functions[section] = (text(symbols[6], name), length)
    result = {}
    for section, (name, length) in functions.items():
        header = sections[section]
        if length != header[5]:
            raise SystemExit("one function per section expected (is something not inlined?)")
        relocations = []
        for relocation in sections:
            if relocation[1] == 9 and relocation[7] == section:
                for index in range(relocation[5] // 16):
                    where, info = struct.unpack_from("<QQ", data, relocation[4] + index * 16)
                    relocations.append([where // 8, text(symbols[6], symbol(info >> 32)[0])])
        code = data[header[4] : header[4] + header[5]]
        result[name] = {"instructions": base64.b64encode(code).decode(), "relocations": relocations}
    return result


def main(output, *flags):
    built = Path(output).with_suffix(".o")
    subprocess.run(
        ["clang", "-O2", "-Wall", "-Werror", "-target", "bpf", "-mcpu=v3", "-I/usr/include/x86_64-linux-gnu", *flags,
         "-c", str(SOURCE), "-o", str(built)],
        check=True,
    )  # fmt: skip
    artifact = {
        "source_sha256": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
        "compiler": subprocess.run(
            ["clang", "--version"], check=True, capture_output=True, text=True
        ).stdout.splitlines()[0],
        "license": "GPL",
        "programs": programs(built.read_bytes()),
    }
    built.unlink()
    Path(output).write_text(json.dumps(artifact, indent=1) + "\n", encoding="ascii")


if __name__ == "__main__":
    main(*sys.argv[1:])
