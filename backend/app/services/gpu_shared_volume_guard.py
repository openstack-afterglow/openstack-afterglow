"""The guard of one mounted shared volume. It runs as root on the member and needs only Python's standard library.

It reads the heartbeats of all members from the disk itself. When another member is silent for HOLD seconds and nobody
confirmed that it can never write again, the guard suspends the device under the file system of its own machine. The
kernel then cannot count that member as dead and cannot recover its journal. A confirmation, or a new heartbeat of the
silent member, resumes the device. Without either the kernel restarts this machine after 30 more minutes: a lost job, but
an intact volume. gpu_shared_volume_guest.py installs the text of this file; gpu_shared_volume_fence.py reads its reports.
"""

import ctypes
import fcntl
import json
import mmap
import os
import re
import struct
import sys
import time

EVERY = 5
DM_SUSPEND = (3 << 30) | (312 << 16) | (0xFD << 8) | 6
SUSPEND, SKIP_LOCK, NO_FLUSH = 1 << 1, 1 << 10, 1 << 11


def device(name, hold):
    """The ioctl of ``dmsetup suspend --noflush --nolockfs`` and ``resume``, without a program on a stalled disk."""
    flags = SUSPEND | SKIP_LOCK | NO_FLUSH if hold else 0
    head = struct.pack("<3I3IiIIIQ", 4, 0, 0, 312, 312, 0, 0, flags, 0, 0, 0)
    with open("/dev/mapper/control", "rb+", buffering=0) as control:
        fcntl.ioctl(control, DM_SUSPEND, bytearray(head + name.encode().ljust(264, b"\0")))


def slots(raw, size):
    """{number: (sequence, generation)} of every member that did not leave in an orderly way."""
    found = {}
    for number in range(1, min(len(raw) // size, 255)):
        sequence, _, _, generation = struct.unpack_from("<QB3xIQ", raw, number * size)
        if generation:
            found[number] = (sequence, f"{generation:016x}")
    return found


class Watch:
    """How long each heartbeat has not changed. The kernel counts the same way: only while it can read the disk."""

    def __init__(self, me, hold):
        self.me, self.hold, self.last, self.known = me, hold, None, {}

    def restore(self, state, now):
        """After a crash of this program the time goes on. Too early a stop costs a pause, too late a one the volume."""
        gap = now - state["read"]
        if gap >= 0:
            self.last = now
            self.known = {
                int(number): (None, generation, age + gap) for number, (generation, age) in state["slots"].items()
            }

    def read(self, found, now):
        step = 0 if self.last is None else min(now - self.last, 3 * EVERY)
        self.last, before = now, self.known
        self.known = {}
        for number, (sequence, generation) in found.items():
            old = before.get(number)
            same = old is not None and old[1] == generation and old[0] in (None, sequence)
            self.known[number] = (sequence, generation, old[2] + step if same else 0.0)

    def threatened(self, confirmed):
        return any(
            number != self.me and age >= self.hold and not confirmed & {f"{number}:{generation}", f"{number}:*"}
            for number, (_, generation, age) in self.known.items()
        )

    def state(self, held):
        ages = {str(number): [generation, round(age, 1)] for number, (_, generation, age) in self.known.items()}
        return {"read": self.last, "held": held, "slots": ages}


def confirmations(path):
    try:
        with open(path) as file:
            return {item for item in file.read().strip().split(",") if re.fullmatch(r"\d{1,3}:([0-9a-f]{16}|\*)", item)}
    except FileNotFoundError:
        return set()


def main(name, disk, region, me, hold, state, confirmed):
    ctypes.CDLL(None).mlockall(3)  # Current and future memory: the system disk can be away as well.

    def number(item):
        with open(f"{region}/{item}") as file:
            return int(file.read())

    size, start, count = number("block_bytes"), number("start_block"), number("blocks")
    buffer = mmap.mmap(-1, size * count)
    disk = os.open(disk, os.O_RDONLY | os.O_DIRECT)
    watch, held = Watch(int(me), int(hold)), False
    try:
        with open(state) as file:
            old = json.load(file)
        watch.restore(old, time.monotonic())
        held = old["held"] is True
    except (OSError, ValueError, KeyError, TypeError):
        pass
    while True:
        # Blocks while the storage of this machine is away. Then its own heartbeat stands still too.
        if os.preadv(disk, [buffer], size * start) == size * count:
            watch.read(slots(buffer, size), time.monotonic())
            hold_now = watch.threatened(confirmations(confirmed))
            if hold_now != held:
                with open("/dev/kmsg", "w") as log:
                    log.write(f"afterglow-shared-guard: {'hold' if hold_now else 'resume'} {name}\n")
                device(name, hold_now)
                held = hold_now
            with open(f"{state}.new", "w") as file:
                json.dump(watch.state(held), file)
            os.replace(f"{state}.new", state)
        time.sleep(EVERY)


if __name__ == "__main__":
    main(*sys.argv[1:])
