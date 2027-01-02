"""The few bpf(2) calls the agent needs, without BCC or libbpf.

The program is compiled once at build time (build.sh) and shipped as reviewed bytecode with the
hash of its source. A node therefore needs no compiler, no kernel headers and no LLVM in memory.
"""

from __future__ import annotations

import base64
import ctypes
import errno
import json
import os
import platform
import socket
import struct

MAP_CREATE, LOOKUP, UPDATE, DELETE, PROG_LOAD, DRAIN_BATCH = 0, 1, 2, 3, 5, 25
HASH, ARRAY, PERCPU_ARRAY = 1, 2, 6
SOCKET_FILTER = 1
SO_ATTACH_BPF, SO_LOCK_FILTER = 50, 44
SYSCALL = {"x86_64": 321, "aarch64": 280}

KEY = struct.Struct("=IBBBxHxx16s")
VALUE = struct.Struct("=4Q6I")
PORT = struct.Struct("=6sxxI")
STATE = struct.Struct("=II")
DETAIL_ENTRIES = 16384
# name: type, key bytes, value bytes, entries. Must match tap_counter.bpf.c.
MAPS = {
    "detail0": (HASH, KEY.size, VALUE.size, DETAIL_ENTRIES),
    "detail1": (HASH, KEY.size, VALUE.size, DETAIL_ENTRIES),
    "ports": (HASH, 4, PORT.size, 256),
    "states": (ARRAY, 4, STATE.size, 1),
    "health": (PERCPU_ARRAY, 4, 8, 3),
}

_libc = ctypes.CDLL(None, use_errno=True)


def _bpf(command: int, attributes: bytes) -> int:
    buffer = ctypes.create_string_buffer(attributes.ljust(128, b"\0"), 128)
    result = _libc.syscall(SYSCALL[platform.machine()], command, buffer, 128)
    if result < 0:
        code = ctypes.get_errno()
        raise OSError(code, "bpf command %d: %s" % (command, os.strerror(code)))
    return result


def _pointer(buffer) -> int:
    return ctypes.addressof(buffer)


def possible_cpus() -> int:
    with open("/sys/devices/system/cpu/possible", encoding="ascii") as handle:
        return int(handle.read().strip().split("-")[-1].split(",")[-1]) + 1


class Counter:
    """The loaded program and its maps. Closing the process releases all of it; nothing is pinned."""

    def __init__(self, artifact: str, program_type: int = SOCKET_FILTER, program: str = "tap_counter"):
        with open(artifact, encoding="ascii") as handle:
            built = json.load(handle)
        self.maps: dict[str, int] = {}
        self.cpus = possible_cpus()
        self.active = 0
        self.program = -1
        self._keys = ctypes.create_string_buffer(KEY.size * DETAIL_ENTRIES)
        self._values = ctypes.create_string_buffer(VALUE.size * DETAIL_ENTRIES)
        try:
            for name, (kind, key, value, entries) in MAPS.items():
                attributes = struct.pack("=7I16s", kind, key, value, entries, 0, 0, 0, b"ag_" + name.encode())
                self.maps[name] = _bpf(MAP_CREATE, attributes)
            self.program = self._load(built["programs"][program], built["license"], program_type)
        except BaseException:
            self.close()
            raise

    def _load(self, built: dict, license_name: str, program_type: int) -> int:
        code = bytearray(base64.b64decode(built["instructions"]))
        for index, name in built["relocations"]:
            offset = index * 8
            code[offset + 1] = (code[offset + 1] & 0x0F) | 0x10  # BPF_PSEUDO_MAP_FD
            struct.pack_into("=i", code, offset + 4, self.maps[name])
        instructions = ctypes.create_string_buffer(bytes(code), len(code))
        license_text = ctypes.create_string_buffer(license_name.encode())

        def load(log):
            return _bpf(
                PROG_LOAD,
                struct.pack(
                    "=IIQQIIQII16s",
                    program_type,
                    len(code) // 8,
                    _pointer(instructions),
                    _pointer(license_text),
                    1 if log else 0,
                    len(log) if log else 0,
                    _pointer(log) if log else 0,
                    0,
                    0,
                    b"ag_tap_counter",
                ),
            )

        try:
            return load(None)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EINVAL):
                raise
            # The verifier's reason describes our own program, never a packet.
            log = ctypes.create_string_buffer(1 << 20)
            try:
                return load(log)
            except OSError as again:
                tail = log.value.decode("ascii", "replace")[-400:]
                raise OSError(again.errno, "verifier: " + tail) from None

    def update(self, name: str, key: bytes, value: bytes) -> None:
        key_buffer, value_buffer = (
            ctypes.create_string_buffer(key, len(key)),
            ctypes.create_string_buffer(value, len(value)),
        )
        _bpf(UPDATE, struct.pack("=IxxxxQQQ", self.maps[name], _pointer(key_buffer), _pointer(value_buffer), 0))

    def delete(self, name: str, key: bytes) -> None:
        key_buffer = ctypes.create_string_buffer(key, len(key))
        try:
            _bpf(DELETE, struct.pack("=IxxxxQQQ", self.maps[name], _pointer(key_buffer), 0, 0))
        except OSError as exc:
            if exc.errno != errno.ENOENT:
                raise

    def set_state(self, active: int, sample_mask: int) -> None:
        self.update("states", struct.pack("=I", 0), STATE.pack(active, sample_mask))
        self.active = active

    def health(self) -> tuple[int, int, int]:
        """Cumulative (unreadable headers, counts that could not be stored, packets seen)."""
        totals = []
        for index in range(3):
            key = ctypes.create_string_buffer(struct.pack("=I", index), 4)
            value = ctypes.create_string_buffer(8 * self.cpus)
            _bpf(LOOKUP, struct.pack("=IxxxxQQQ", self.maps["health"], _pointer(key), _pointer(value), 0))
            totals.append(sum(struct.unpack("=%dQ" % self.cpus, value.raw)))
        return tuple(totals)

    def drain(self, generation: int):
        """Take and clear one generation. The program must already write to the other one."""
        descriptor = self.maps["detail%d" % generation]
        token = ctypes.create_string_buffer(8)
        first = True
        while True:
            attributes = ctypes.create_string_buffer(
                struct.pack(
                    "=QQQQIIQQ",
                    0 if first else _pointer(token),
                    _pointer(token),
                    _pointer(self._keys),
                    _pointer(self._values),
                    DETAIL_ENTRIES,
                    descriptor,
                    0,
                    0,
                ).ljust(128, b"\0"),
                128,
            )
            result = _libc.syscall(SYSCALL[platform.machine()], DRAIN_BATCH, attributes, 128)
            code = ctypes.get_errno() if result < 0 else 0
            if code not in (0, errno.ENOENT):
                raise OSError(code, "drain: " + os.strerror(code))
            count = struct.unpack_from("=I", attributes, 32)[0]
            keys, values = memoryview(self._keys), memoryview(self._values)
            for index in range(count):
                yield KEY.unpack_from(keys, index * KEY.size), VALUE.unpack_from(values, index * VALUE.size)
            if code == errno.ENOENT:
                return
            first = False

    def attach(self, interface: str) -> socket.socket:
        # Protocol 0 receives nothing until the return-zero filter is installed and locked.
        # No promiscuous mode, qdisc, route, bridge or firewall change is made.
        handle = socket.socket(socket.AF_PACKET, socket.SOCK_RAW | socket.SOCK_CLOEXEC, 0)
        try:
            handle.setsockopt(socket.SOL_SOCKET, SO_ATTACH_BPF, struct.pack("=I", self.program))
            handle.setsockopt(socket.SOL_SOCKET, SO_LOCK_FILTER, 1)
            handle.bind((interface, 3))  # ETH_P_ALL
            return handle
        except BaseException:
            handle.close()
            raise

    def close(self) -> None:
        for descriptor in [self.program, *self.maps.values()]:
            if descriptor >= 0:
                os.close(descriptor)
        self.program, self.maps = -1, {}
