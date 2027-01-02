"""What Afterglow can do with a resident server, decided in this one place.

The API returns the result with every resident, and the pages show only what is true there. A server outside of OpenStack
has no Nova server, Cinder disk or Neutron port, so everything that needs one of them is refused with ``UNSUPPORTED``.
"""

from fastapi import HTTPException

EXTERNAL = "external"
UNSUPPORTED = "gpu_resident_external_unsupported"
# The management ends without deleting anything. Releases before this status existed would delete a managed server whose
# row says "removing". This word they leave alone, or they go on managing an external server; they never delete for it.
DISCONNECTING = "disconnecting"
LEAVING = frozenset({"removing", DISCONNECTING})
# Facts about an external server that the last connection check recorded in ``instance_request``.
GPU_SOURCE = "gpu_source"
PACKAGES = "packages"
# Explicit manager opt-in. An unset or malformed value must never enable guest enforcement.
GPU_DEVICE_LIMIT = "gpu_device_limit_enabled"
REBOOT_ALLOWED = "reboot_allowed"
# CPU, memory and tasks of each booking, by its share of the GPUs. 0 leaves one of them alone.
RESOURCE_LIMITS = "resource_limits"
RESOURCE_DEFAULTS = {"enabled": False, "cpu_percent": 100, "memory_percent": 90, "tasks_per_gpu": 8192}
_RESOURCE_MAXIMUM = {"cpu_percent": 100, "memory_percent": 100, "tasks_per_gpu": 99_999}


def is_external(resident) -> bool:
    return resident.management == EXTERNAL


def _facts(resident) -> dict:
    return resident.instance_request if isinstance(resident.instance_request, dict) else {}


def gpu_device_limit_enabled(resident) -> bool:
    return _facts(resident).get(GPU_DEVICE_LIMIT) is True


def resource_limits(resident) -> dict:
    """The stored choice of the manager. Anything malformed is off, with the values a manager would start from."""
    stored = _facts(resident).get(RESOURCE_LIMITS)
    if (
        not isinstance(stored, dict)
        or type(stored.get("enabled")) is not bool
        or any(
            type(stored.get(key)) is not int or not 0 <= stored[key] <= top for key, top in _RESOURCE_MAXIMUM.items()
        )
    ):
        return dict(RESOURCE_DEFAULTS)
    return {key: stored[key] for key in RESOURCE_DEFAULTS}


def reboot_allowed(resident) -> bool:
    """The stored choice of the manager of an external server. Afterglow may restart its own instances as before."""
    return not is_external(resident) or _facts(resident).get(REBOOT_ALLOWED) is True


def capabilities(resident) -> dict[str, bool]:
    """``resident`` is a ``GpuResidentInstance``. Bookings, automatic end of access and monitoring always work."""
    external, managed = is_external(resident), resident.management == "managed"
    facts = _facts(resident)
    packages = not external or bool(facts.get(PACKAGES))
    return {
        # Without a working NVIDIA driver nothing in the guest honours a choice of devices.
        "gpu_selection": resident.gpu_count > 1 and (not external or facts.get(GPU_SOURCE) == "nvidia-smi"),
        "packages": packages,
        # The only decision about restarts. Everything that restarts a guest, or makes a restart necessary, asks here.
        "reboot": packages and reboot_allowed(resident),
        "power": managed and facts.get(REBOOT_ALLOWED) is not False,
        # The sizes on offer are those that exist for the same GPUs.
        "resize": managed and resident.gpu_count > 0,
        "disk_protection": managed,
        "delete_disk": managed,
        # Another cloud's server or bare metal is never deleted, powered off or restarted for this.
        "delete_instance": managed,
        "volumes": not external,
        "shared_volumes": not external,
        "vpn": not external,
    }


def require(resident, name: str) -> None:
    """Refuse what an external server cannot do. The other kinds keep their own, more specific answers."""
    if (is_external(resident) or name == "delete_instance") and not capabilities(resident)[name]:
        raise HTTPException(409, UNSUPPORTED)
