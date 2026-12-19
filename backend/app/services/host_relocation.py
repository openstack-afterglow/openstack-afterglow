"""Capacity-aware planning for whole-host Nova relocation requests."""

from __future__ import annotations

from collections.abc import Iterable


def _disk_fits(instance: dict, host: dict) -> bool:
    # None means the host has no DISK_GB Placement inventory (shared/Ceph storage):
    # Nova does not claim local disk there, so disk never constrains placement.
    return host["disk_free_gb"] is None or host["disk_free_gb"] >= instance["disk_gb"]


def _fits(instance: dict, host: dict) -> bool:
    if (
        host["vcpu_free"] < instance["vcpus"]
        or host["memory_free_mb"] < instance["memory_mb"]
        or not _disk_fits(instance, host)
    ):
        return False
    return all(host["gpu_free"].get(kind, 0) >= count for kind, count in instance["gpus"].items())


def _leftover(host: dict, item: dict, scales: dict) -> float:
    """Normalized remaining capacity after placing ``item``; smaller is a tighter (better) fit."""
    disk = 0 if host["disk_free_gb"] is None else (host["disk_free_gb"] - item["disk_gb"]) / scales["disk"]
    return (
        (host["vcpu_free"] - item["vcpus"]) / scales["vcpu"]
        + (host["memory_free_mb"] - item["memory_mb"]) / scales["memory"]
        + disk
    )


def plan_relocation(
    instances: Iterable[dict], hosts: Iterable[dict], *, mode: str, source_cpu_model: str | None = None
) -> list[dict]:
    """Reserve fresh healthy capacity for each planned workload deterministically.

    Live migration needs the target to present the guest's CPU model: a guest booted with
    ``host-model`` on one CPU generation cannot resume on a host lacking its features. Live
    candidates therefore prefer targets with the source CPU model and fall back to cold
    migration (a fresh boot) when only a different or unknown model fits.
    """
    remaining = [
        {**host, "gpu_free": dict(host["gpu_free"])} for host in hosts if host.get("healthy") and host.get("enabled")
    ]
    remaining.sort(key=lambda host: host["host"])
    scales = {
        "vcpu": max((host["vcpu_free"] for host in remaining), default=1) or 1,
        "memory": max((host["memory_free_mb"] for host in remaining), default=1) or 1,
        "disk": max((host["disk_free_gb"] for host in remaining if host["disk_free_gb"] is not None), default=1) or 1,
    }

    def normalized_footprint(item: dict) -> float:
        return max(
            item["vcpus"] / scales["vcpu"],
            item["memory_mb"] / scales["memory"],
            item["disk_gb"] / scales["disk"],
        )

    workloads = sorted(
        instances,
        key=lambda item: (
            not bool(item["gpus"]),
            item["status"] != "ACTIVE",
            normalized_footprint(item),
            sum(item["gpus"].values()),
            item["id"],
        ),
    )
    plan = []

    def same_cpu(host: dict) -> bool:
        return source_cpu_model is not None and host.get("cpu_model") == source_cpu_model

    for item in workloads:
        if item.get("unsupported"):
            plan.append(
                {
                    "id": item["id"],
                    "target_host": None,
                    "action": None,
                    "outcome": "skipped",
                    "reason": item["unsupported"],
                }
            )
            continue
        eligible = [host for host in remaining if _fits(item, host)]
        if not eligible:
            gpu_exists = not item["gpus"] or any(
                all(host["gpu_free"].get(kind, 0) >= count for kind, count in item["gpus"].items())
                for host in remaining
            )
            reason = "insufficient_capacity" if gpu_exists else "gpu_unavailable"
            plan.append({"id": item["id"], "target_host": None, "action": None, "outcome": "skipped", "reason": reason})
            continue
        live_candidate = mode == "migrate" and item["status"] == "ACTIVE" and not item["gpus"]
        target = min(
            eligible,
            key=lambda host, item=item, live=live_candidate: (
                live and not same_cpu(host),
                _leftover(host, item, scales),
                host["host"],
            ),
        )
        target["vcpu_free"] -= item["vcpus"]
        target["memory_free_mb"] -= item["memory_mb"]
        if target["disk_free_gb"] is not None:
            target["disk_free_gb"] -= item["disk_gb"]
        for kind, count in item["gpus"].items():
            target["gpu_free"][kind] -= count
        reason = None
        if mode == "evacuate":
            action = "evacuate"
        elif live_candidate and same_cpu(target):
            action = "live-migrate"
        else:
            action = "cold-migrate"
            if live_candidate:
                reason = "cpu_model_mismatch"
        plan.append(
            {"id": item["id"], "target_host": target["host"], "action": action, "outcome": "planned", "reason": reason}
        )
    return plan


def collect_host_capacities(conn, *, source_host: str) -> tuple[list[dict], dict[str, str | None]]:
    """Read healthy compute and Placement capacity; fail closed on incomplete CPU/RAM data.

    Returns the target capacities and the libvirt CPU model of every compute service host,
    including the source, so callers can tell whether live migration is CPU compatible.
    """
    from app.services.gpu_inventory import collect_placement_gpu_hosts
    from app.services.nova import extract_cpu_model
    from app.services.openstack_inventory import _fetch_hypervisors_raw

    endpoint = conn.placement.get_endpoint()
    raw_hosts = _fetch_hypervisors_raw(conn, strict=True)
    gpu_by_host = {entry["name"]: entry for entry in collect_placement_gpu_hosts(conn, strict=True)}
    capacities = []
    cpu_models: dict[str, str | None] = {}
    for hypervisor in raw_hosts:
        service = hypervisor.get("service") or {}
        name = service.get("host") or hypervisor.get("hypervisor_hostname")
        if name:
            cpu_models[name] = extract_cpu_model(hypervisor)
        if not name or name == source_host:
            continue
        if hypervisor.get("state") != "up" or service.get("state", "up") != "up":
            continue
        if hypervisor.get("status") != "enabled" or service.get("status", "enabled") != "enabled":
            continue
        provider_id = hypervisor.get("id")
        response = conn.session.get(f"{endpoint}/resource_providers/{provider_id}/inventories")
        response.raise_for_status()
        inventories = response.json().get("inventories", {})
        vcpu = inventories.get("VCPU")
        memory = inventories.get("MEMORY_MB")
        disk = inventories.get("DISK_GB")
        if not isinstance(vcpu, dict) or not isinstance(memory, dict):
            raise RuntimeError("Placement compute inventory unavailable")
        gpu_host = gpu_by_host.get(hypervisor.get("hypervisor_hostname"), {})
        gpu_free = {}
        for device in gpu_host.get("gpus", []):
            key = device.get("device_name") or f"{device.get('vendor_id')}_{device.get('device_id')}"
            gpu_free[key] = gpu_free.get(key, 0) + max(
                0, device.get("total", 0) - device.get("used", 0) - device.get("reserved", 0)
            )
        capacities.append(
            {
                "host": name,
                "healthy": True,
                "enabled": True,
                "vcpu_free": max(
                    0,
                    int((vcpu["total"] - vcpu.get("reserved", 0)) * vcpu.get("allocation_ratio", 1))
                    - int(hypervisor.get("vcpus_used", 0)),
                ),
                "memory_free_mb": max(
                    0,
                    int((memory["total"] - memory.get("reserved", 0)) * memory.get("allocation_ratio", 1))
                    - int(hypervisor.get("memory_mb_used", 0)),
                ),
                "disk_free_gb": max(
                    0,
                    int((disk["total"] - disk.get("reserved", 0)) * disk.get("allocation_ratio", 1))
                    - int(hypervisor.get("local_gb_used", 0)),
                )
                if isinstance(disk, dict)
                else None,
                "gpu_free": gpu_free,
                "cpu_model": cpu_models[name],
            }
        )
    return capacities, cpu_models
