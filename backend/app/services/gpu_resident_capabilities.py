"""What Afterglow can do with a resident server, decided in this one place.

The API returns the result with every resident, and the pages show only what is true there. A server outside of OpenStack
has no Nova server, Cinder disk or Neutron port, so everything that needs one of them is refused with ``UNSUPPORTED``.
"""

from fastapi import HTTPException

EXTERNAL = "external"
UNSUPPORTED = "gpu_resident_external_unsupported"
# Facts about an external server that the last connection check recorded in ``instance_request``.
GPU_SOURCE = "gpu_source"
PACKAGES = "packages"


def is_external(resident) -> bool:
    return resident.management == EXTERNAL


def capabilities(resident) -> dict[str, bool]:
    """``resident`` is a ``GpuResidentInstance``. Bookings, automatic end of access and monitoring always work."""
    external, managed = is_external(resident), resident.management == "managed"
    facts = resident.instance_request or {}
    packages = not external or bool(facts.get(PACKAGES))
    return {
        # Without a working NVIDIA driver nothing in the guest honours a choice of devices.
        "gpu_selection": resident.gpu_count > 1 and (not external or facts.get(GPU_SOURCE) == "nvidia-smi"),
        "packages": packages,
        "reboot": packages,
        "resize": managed,
        "disk_protection": managed,
        "delete_disk": managed,
        "volumes": not external,
        "shared_volumes": not external,
        "vpn": not external,
    }


def require(resident, name: str) -> None:
    """Refuse what an external server cannot do. The other kinds keep their own, more specific answers."""
    if is_external(resident) and not capabilities(resident)[name]:
        raise HTTPException(409, UNSUPPORTED)
