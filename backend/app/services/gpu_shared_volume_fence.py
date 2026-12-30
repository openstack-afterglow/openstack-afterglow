"""Cut a stalled member of a shared volume off from Ceph before anybody recovers its journal.

A multiattach image has no exclusive lock, so Ceph lets a client that was away for an hour write again. The other members
replay its journal after 30 minutes; a write of the old member that arrives later destroys the file system. Therefore:
nobody recovers the journal of a member until its RADOS client is blocked, or its machine has certainly finished.

This module holds the decisions and the Ceph calls. It needs only the standard library and ``ceph_rbd``, because
tests/guest/shared_volume_outage.py runs exactly this code against a real Ceph. The worker owns the journal.
"""

import json
from collections.abc import Iterable
from dataclasses import dataclass

from app.services.ceph_rbd import RbdClient, volume_image_name

# Seconds without a heartbeat on the disk, as another member reads it.
FENCE_AFTER = 720
# Without a confirmation by then, every member stops its own access. The kernel recovers a journal after 1,802.
HOLD_AFTER = 1500
FRESH = 60
# Until then a blocked client is only called blocked. Every OSD has the new map long before the 30 minutes are over.
SETTLE = 30
# Longer than any process lives: the client must not come back while its QEMU still runs. A nonce is not used again.
BLOCK_SECONDS = 365 * 86_400
MAX_REPORT = 32 * 1024


class FenceError(Exception):
    """A stable code. The answer of Ceph never reaches a user."""


@dataclass(frozen=True)
class Report:
    """What the guard of one member said. Ages are seconds, generations 16 hexadecimal digits."""

    mounted: bool
    guarded: bool = False
    held: bool = False
    read_age: float = float("inf")
    slots: dict[int, tuple[str, float]] | None = None

    def slot(self, number: int) -> tuple[str, float] | None:
        return (self.slots or {}).get(number)

    @property
    def sees(self) -> bool:
        """It reads the disk now, so what it says about the others is true."""
        return self.mounted and self.guarded and self.read_age < FRESH

    def well(self, number: int) -> bool:
        """Its own heartbeat arrives, or it holds still on purpose."""
        own = self.slot(number)
        return self.sees and own is not None and (self.held or own[1] < FRESH)


def parse_report(output: bytes) -> Report:
    """Strict: the text comes from a guest. Anything unexpected counts as a member without a guard."""
    try:
        data = json.loads(output)
        if data["mounted"] is False:
            return Report(mounted=False)
        if data["mounted"] is not True:
            raise ValueError
        guard = data["guard"]
        if guard is None:
            return Report(mounted=True)
        slots = {}
        for number, (generation, age) in guard["slots"].items():
            if not (1 <= int(number) <= 254 and len(generation) == 16 and int(generation, 16) and float(age) >= 0):
                raise ValueError
            slots[int(number)] = (generation, float(age))
        read_age = float(data["now"]) - float(guard["read"])
        if not (isinstance(guard["held"], bool) and read_age >= 0):
            raise ValueError
        return Report(True, True, guard["held"], read_age, slots)
    except (ValueError, KeyError, TypeError, AttributeError):
        return Report(mounted=True)


def stalled(number: int, generation: str, own: Report | None, others: Iterable[Report]) -> bool:
    """Whether another member proves that this one stopped. An SSH failure alone never does.

    When the storage of everybody is away nobody ``sees``, so nobody is fenced, and nobody can recover a journal either.
    """
    if own is not None and (not own.mounted or own.well(number)):
        return False
    return any(
        report.sees and (slot := report.slot(number)) and slot[0] == generation and slot[1] >= FENCE_AFTER
        for report in others
    )


def identify(watchers: Iterable[str], known: Iterable[str]) -> str | None:
    """The client of a member that was just attached: the only one that nobody else owns."""
    unknown = set(watchers) - set(known)
    return next(iter(unknown)) if len(unknown) == 1 else None


def confirmed_text(rows: Iterable[tuple[int, str]], free: Iterable[int] = ()) -> str:
    """What the guards accept. ``free`` numbers do not have the volume at all, so any heartbeat of theirs is a leftover."""
    items = [*sorted(rows), *((number, "*") for number in sorted(free))]
    return ",".join(f"{number}:{generation}" for number, generation in items) or "-"


class Fence:
    def __init__(self, client: RbdClient, pool: str) -> None:
        self.client, self.pool = client, pool

    def clients(self, volume_id: str) -> frozenset[str]:
        name = volume_image_name(volume_id)
        state, image = self.client.image_info_by_name(self.pool, name)
        if state != "present" or image is None:
            raise FenceError("fence_unavailable")
        state, found = self.client.watcher_addresses(self.pool, image.id)
        if state == "unknown":
            raise FenceError("fence_unavailable")
        return found

    def block(self, address: str) -> None:
        try:
            self.client.block_client(address, BLOCK_SECONDS)
        except (RuntimeError, ValueError) as exc:
            raise FenceError("fence_unavailable") from exc

    def blocked(self, volume_id: str, address: str) -> bool:
        """Ceph lists the client as blocked and it no longer has the image open."""
        try:
            listed = self.client.is_blocked(address)
        except (RuntimeError, ValueError) as exc:
            raise FenceError("fence_unavailable") from exc
        return listed and address not in self.clients(volume_id)


def available(settings) -> bool:
    return bool(settings.ceph_fence_keyring_path.strip() and settings.ceph_fence_pool.strip())


def current(settings) -> Fence:
    if not available(settings):
        raise FenceError("fence_missing")
    client = RbdClient(
        conf_path=settings.ceph_rbd_conf_path.strip() or "/etc/ceph/ceph.conf",
        keyring_path=settings.ceph_fence_keyring_path,
        client_name=settings.ceph_fence_client_name,
        timeout_seconds=settings.ceph_rbd_command_timeout_seconds,
    )
    return Fence(client, settings.ceph_fence_pool)
