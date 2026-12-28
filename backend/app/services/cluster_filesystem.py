"""Where a multiattach volume of a booking is handed to a cluster file system.

Several instances that mount ext4 or XFS from one volume destroy it, so the loan path never mounts a multiattach
volume. It hands the volume to the registered provisioner and refuses it when there is none. No provisioner is
registered yet; docs/reservation-volumes.md describes the contract and the choices behind it.
"""

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class Attachment:
    """What the caller was already proven to be allowed: this volume, in this project, for this instance."""

    principal: dict[str, Any]
    resident_id: str
    volume_id: str
    source_project_id: str
    name: str
    size_gb: int
    # Afterglow created the volume in this very request. Any other volume must never be formatted.
    new: bool


class Provisioner(Protocol):
    async def attach(self, attachment: Attachment) -> dict[str, Any]:
        """Record durable work that ends with a cluster file system mounted for the booking user.

        The provisioner owns everything after this call: membership and fencing of every node before the first mount,
        its own check on the guest that a new disk is blank, isolation from other bookers, unmount before detach, and
        the return to ``source_project_id``. It returns a row like ``gpu_resident_volume_loans.dto``.
        """
        ...


_provisioner: Provisioner | None = None


def register(provisioner: Provisioner | None) -> None:
    global _provisioner
    _provisioner = provisioner


def current() -> Provisioner | None:
    return _provisioner
