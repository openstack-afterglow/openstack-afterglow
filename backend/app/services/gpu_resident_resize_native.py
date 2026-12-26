"""Read-only identity checks and narrowly scoped provider requests for resident resize."""

import time
from collections import Counter
from dataclasses import replace
from uuid import UUID

from openstack.exceptions import ResourceNotFound, raise_from_response

from app.services import flavor_capacity as capacity
from app.services import flavor_eligibility, gpu_audio, instance_resize, manila, nova

RESIDENT = "afterglow_gpu_resident_id"
ATTEMPT = "afterglow_gpu_resident_resize_attempt"
BOUND_METADATA = (manila.INSTANCE_STORAGE_GRANT_PREFIX, "afterglow_data_share_ids", "union_")


class Unsafe(RuntimeError):
    """Only static error codes, never provider error bodies."""


def optional(call, *args, **kwargs):
    try:
        return call(*args, **kwargs)
    except ResourceNotFound:
        return None


def _id(value):
    try:
        return str(UUID(value)) == value
    except (ValueError, AttributeError, TypeError):
        return False


def owned_server(server, resident, server_id):
    if (
        server.id != server_id
        or server.project_id != resident.project_id
        or not isinstance(server.metadata, dict)
        or server.metadata.get(RESIDENT) != resident.resident_id
    ):
        raise Unsafe("server_identity")


def _labels(server):
    return {key: value for key, value in server.metadata.items() if key != ATTEMPT}


def attachments(conn, server_id):
    # 2.79 is the first Nova attachment API version that returns the delete flag.
    # A missing or null flag is never interpreted as False.
    response = conn.compute.get(f"/servers/{server_id}/os-volume_attachments", microversion="2.79")
    raise_from_response(response)
    return response.json()["volumeAttachments"]


def volume(conn, project, volume_id):
    v = conn.block_storage.get_volume(volume_id)
    if not _id(volume_id) or v.id != volume_id or v.is_multiattach is not False:
        raise Unsafe("volume_identity")
    if v.project_id is None:
        if not any(item.id == volume_id for item in conn.block_storage.volumes(all_projects=False)):
            raise Unsafe("volume_identity")
    elif v.project_id != project:
        raise Unsafe("volume_identity")
    return v


def disks(conn, resident, server, *, expected=None):
    """Return the proven boot volume and the sorted data volume IDs, or refuse."""
    # The SDK turns Nova's empty image string into an empty (truthy) Image object.
    if getattr(server.image, "id", None) or server.image_id:
        raise Unsafe("boot_identity")
    found, root = {}, None
    for item in attachments(conn, server.id):
        vid = item.get("volumeId")
        if item.get("serverId") != server.id or vid in found:
            raise Unsafe("volume_identity")
        if item.get("delete_on_termination") is not False:
            raise Unsafe("delete_on_termination")
        v = volume(conn, resident.project_id, vid)
        if v.status in {"backing-up", "creating-snapshot"}:
            # Cinder would keep the disk from the new server until the copy ends, which can take hours.
            raise Unsafe("backup_running")
        if (
            v.status != "in-use"
            or not isinstance(v.attachments, list)
            or len(v.attachments) != 1
            or v.attachments[0].get("server_id") != server.id
            or v.attachments[0].get("volume_id", vid) != vid
        ):
            raise Unsafe("volume_identity")
        found[vid] = v
        if item.get("device") == "/dev/vda":
            if root is not None:
                raise Unsafe("boot_identity")
            root = v
    if root is None or str(root.is_bootable).lower() != "true":
        raise Unsafe("boot_identity")
    data = sorted(set(found) - {root.id})
    if expected and root.id != expected["boot_volume"]:
        raise Unsafe("boot_identity")
    if expected and data != expected["volume_ids"]:
        raise Unsafe("volume_identity")
    return root, data


def detached(conn, resident, facts):
    """Every recorded disk exists, belongs to the project and is attached to nothing."""
    rows = [volume(conn, resident.project_id, vid) for vid in (facts["boot_volume"], *facts["volume_ids"])]
    return all(row.status == "available" and not row.attachments for row in rows)


def snapshot(conn, resident, facts):
    """Everything needed to build the same server again, read while the existing one still runs."""
    server = conn.compute.get_server(facts["old_server"])
    owned_server(server, resident, facts["old_server"])
    if server.status != "ACTIVE" or server.task_state or not server.availability_zone:
        raise Unsafe("not_ready")
    if any(key.startswith(BOUND_METADATA) for key in server.metadata):
        # Share access rules name the server ID; they would silently stay with the deleted server.
        raise Unsafe("storage_attached")
    root, data = disks(conn, resident, server)
    if not set(facts["recorded_volumes"]) <= set(data):
        raise Unsafe("volume_identity")
    manifest = resident.instance_request
    # The image lineage and size saved when Afterglow created the disk. A disk may have grown since.
    lineage = (root.volume_image_metadata or {}).get("image_id")
    if (lineage and manifest.get("image_id") and lineage != manifest["image_id"]) or root.size < (
        manifest.get("boot_volume_size_gb") or 0
    ):
        raise Unsafe("boot_identity")
    rows = sorted(conn.network.ports(device_id=server.id), key=lambda port: (str(port.created_at or ""), port.id))
    if not rows:
        raise Unsafe("network_unsupported")
    ports = [_port_facts(conn, resident, port) for port in rows]
    addresses = {item["ip_address"] for port in ports for item in port["fixed_ips"]}
    addresses |= {item["address"] for port in ports for item in port["floating_ips"]}
    if resident.floating_ip not in addresses:
        raise Unsafe("network_identity")
    return {
        "boot_volume": root.id,
        "boot_size": root.size,
        "volume_ids": data,
        "name": server.name,
        "zone": server.availability_zone,
        "key_name": server.key_name,
        "metadata": _labels(server),
        "ports": ports,
    }


def _fixed(port):
    return [{"subnet_id": item["subnet_id"], "ip_address": item["ip_address"]} for item in port.fixed_ips or []]


def _floating(conn, port_id):
    rows = [
        {"id": item.id, "address": item.floating_ip_address, "fixed_ip": item.fixed_ip_address}
        for item in conn.network.ips(port_id=port_id)
    ]
    return sorted(rows, key=lambda item: item["id"])


def _port_facts(conn, resident, port):
    if port.project_id != resident.project_id or not port.mac_address or not _id(port.id):
        raise Unsafe("network_identity")
    if (
        port.trunk_details
        or port.binding_vnic_type not in (None, "normal")
        or not str(port.device_owner or "").startswith("compute:")
        or not port.fixed_ips
    ):
        raise Unsafe("network_unsupported")
    return {
        "id": port.id,
        "network": port.network_id,
        "mac": port.mac_address,
        "fixed_ips": _fixed(port),
        "floating_ips": _floating(conn, port.id),
        "groups": sorted(port.security_group_ids or []),
        "owner": port.device_owner,
    }


def ports(conn, resident, facts, *devices):
    """The recorded ports, unchanged and used by nothing but ``devices`` ("" means unbound), or refuse."""
    rows = []
    for known in facts["ports"]:
        port = optional(conn.network.get_port, known["id"])
        if port is None:
            raise Unsafe("port_missing")
        if (
            port.project_id != resident.project_id
            or port.network_id != known["network"]
            or port.mac_address != known["mac"]
            or _fixed(port) != known["fixed_ips"]
            or sorted(port.security_group_ids or []) != known["groups"]
            or _floating(conn, port.id) != known["floating_ips"]
        ):
            raise Unsafe("network_identity")
        if (port.device_id or "") not in devices:
            raise Unsafe("port_in_use")
        rows.append(port)
    return rows


def release_ports(conn, resident, facts):
    """Unbind the ports so that deleting the server cannot delete them.

    Nova deletes every port it created itself, and finds them by ``device_id`` when the server is deleted. A port
    without one is not touched, keeps its addresses, floating IPs and security groups, and can be given to a server.
    """
    server = conn.compute.get_server(facts["old_server"])
    owned_server(server, resident, facts["old_server"])
    if server.status != "SHUTOFF" or server.task_state:
        raise Unsafe("not_ready")
    disks(conn, resident, server, expected=facts)
    for port in ports(conn, resident, facts, "", server.id):
        if port.device_id:
            conn.network.update_port(port.id, device_id="", device_owner="")
    ports(conn, resident, facts, "")


def restore_ports(conn, resident, facts):
    owner = {known["id"]: known["owner"] for known in facts["ports"]}
    for port in ports(conn, resident, facts, "", facts["old_server"]):
        if not port.device_id:
            conn.network.update_port(port.id, device_id=facts["old_server"], device_owner=owner[port.id])
    ports(conn, resident, facts, facts["old_server"])


def assert_deletable(conn, resident, facts):
    """Last check before the only step that cannot be undone: every disk and port outlives the old server."""
    server = conn.compute.get_server(facts["old_server"])
    owned_server(server, resident, facts["old_server"])
    if server.status != "SHUTOFF" or server.task_state:
        raise Unsafe("not_ready")
    if _labels(server) != facts["metadata"]:
        raise Unsafe("changed")  # The new server would get the old labels, for example an earlier expiry.
    disks(conn, resident, server, expected=facts)
    ports(conn, resident, facts, "")
    if list(conn.network.ports(device_id=server.id)):
        raise Unsafe("network_identity")


def released(conn, resident, facts):
    """No server holds the recorded disks and ports. Missing or foreign resources refuse; busy ones wait."""
    free = detached(conn, resident, facts)
    try:
        ports(conn, resident, facts, "")
    except Unsafe as exc:
        if str(exc) != "port_in_use":
            raise
        return False
    return free


def servers(conn, resident, facts):
    """Replacement servers of this resident; one that this operation did not request is never used."""
    rows = []
    for server in conn.compute.servers(details=True):
        metadata = server.metadata if isinstance(server.metadata, dict) else {}
        if server.id == facts["old_server"] or metadata.get(RESIDENT) != resident.resident_id:
            continue
        if server.project_id != resident.project_id or metadata.get(ATTEMPT) not in facts.get("attempts", []):
            raise Unsafe("server_identity")
        rows.append(server)
    if len(rows) > 1:
        raise Unsafe("duplicate_servers")
    return rows[0] if rows else None


def assert_disks_outlive(conn, server_id):
    """No disk that is still attached goes with the server; an unfinished deletion may have detached some."""
    if any(item.get("delete_on_termination") is not False for item in attachments(conn, server_id)):
        raise Unsafe("delete_on_termination")


def delete_again(conn, resident, facts):
    """Repeat a deletion without a visible result, for the same server ID and after the same proof."""
    assert_disks_outlive(conn, facts["old_server"])
    ports(conn, resident, facts, "")
    nova.delete_server(conn, facts["old_server"])


def delete_failed(conn, resident, facts, server):
    """Delete a failed server of this operation after proving that no disk goes with it."""
    owned_server(server, resident, server.id)
    if server.id == facts["old_server"] or server.metadata.get(ATTEMPT) not in facts.get("attempts", []):
        raise Unsafe("server_identity")
    assert_disks_outlive(conn, server.id)
    # Nova only unbinds ports that were passed to it; unbinding them first does not depend on that.
    for port in ports(conn, resident, facts, "", server.id):
        if port.device_id:
            conn.network.update_port(port.id, device_id="", device_owner="")
    nova.delete_server(conn, server.id)


def create_server(conn, facts, flavor_id, attempt):
    # Every data volume is present before the first boot, so the guest's own UUID fstab entries mount them.
    blocks = [
        {
            "uuid": vid,
            "source_type": "volume",
            "destination_type": "volume",
            "boot_index": index,
            "delete_on_termination": False,
        }
        for vid, index in [(facts["boot_volume"], 0), *((vid, -1) for vid in facts["volume_ids"])]
    ]
    body = {
        "name": facts["name"],
        "flavorRef": flavor_id,
        "networks": [{"port": port["id"]} for port in facts["ports"]],
        "block_device_mapping_v2": blocks,
        "config_drive": True,
        "availability_zone": facts["zone"],
        "metadata": {**facts["metadata"], ATTEMPT: attempt},
    }
    # The key is already in the guest; a key pair its owner deleted since must not block recovery.
    if facts["key_name"] and conn.compute.find_keypair(facts["key_name"], ignore_missing=True):
        body["key_name"] = facts["key_name"]
    return conn.compute.create_server(**body)


def assert_new_server(conn, resident, facts, flavor_id):
    """The new server is this operation's, has the requested size and holds exactly the recorded disks and ports."""
    server = conn.compute.get_server(facts["new_server"])
    owned_server(server, resident, facts["new_server"])
    if server.metadata.get(ATTEMPT) not in facts["attempts"]:
        raise Unsafe("server_identity")
    flavor = nova.find_project_flavor(conn, flavor_id)
    actual = instance_resize.current_flavor(nova.get_server(conn, server.id), [flavor] if flavor else [])
    if flavor and (actual.vcpus, actual.ram) != (flavor.vcpus, flavor.ram):
        raise Unsafe("server_identity")
    disks(conn, resident, server, expected=facts)
    ports(conn, resident, facts, server.id)


def _gpu_shape(flavor):
    """GPU and other PCI aliases, audio aliases, and Placement requests."""
    specs = flavor.extra_specs or {}
    aliases, audio = Counter(), Counter()
    for entry in str(specs.get("pci_passthrough:alias", "")).split(","):
        name, _, count = entry.strip().partition(":")
        if name:
            kind = audio if gpu_audio.is_audio(name) else aliases
            kind[name] += int(count) if count.strip().isdigit() else 1
    return aliases, audio, {key: str(value) for key, value in specs.items() if key.startswith(("resources", "trait"))}


def same_gpu(left, right):
    """The same PCI aliases with the same counts and the same Placement requests.

    ``right`` may lack the audio function that ``left`` has, but never adds one (see ``gpu_audio``).
    """
    (gpus, audio, requests), (other_gpus, other_audio, other_requests) = _gpu_shape(left), _gpu_shape(right)
    return (
        bool(flavor_eligibility.parse_gpu_demand(left))
        and (gpus, requests) == (other_gpus, other_requests)
        and (not other_audio or audio == other_audio)
    )


def _same_devices(old, target, before, after):
    """The Placement shapes agree, apart from the audio functions that ``target`` no longer requests."""
    return before == after or (
        same_gpu(old, target)
        and replace(before, pci_groups=()) == replace(after, pci_groups=())
        and not Counter(after.pci_groups) - Counter(before.pci_groups)
    )


def disk_fits(flavor, current, boot_size):
    """The boot volume holds the system, so Nova ignores the flavor's root disk; never offer a smaller one anyway."""
    return flavor.disk == 0 or flavor.disk >= min(current.disk, boot_size)


def local_disk_flavors(conn):
    """Flavors with ephemeral or swap disks. Those live on the compute host and are lost with the server."""
    return {str(row.id) for row in conn.compute.flavors() if int(row.ephemeral or 0) or int(row.swap or 0)}


def _inventory_fits(inventory, used, returned, wanted):
    fields = ("total", "reserved", "min_unit", "max_unit", "step_size")
    if any(type(inventory.get(k)) is not int for k in fields) or any(type(v) is not int for v in (used, returned)):
        return False
    total, reserved, minimum, maximum, step = (inventory[k] for k in fields)
    ratio = inventory.get("allocation_ratio")
    return (
        type(ratio) in (float, int)
        and 0 < ratio < 1000
        and 0 <= returned <= used
        and 0 <= reserved <= total
        and step > 0
        and minimum <= wanted <= maximum
        and wanted % step == 0
        and used - returned + wanted <= int((total - reserved) * ratio)
    )


def _own_host(resident, server_id, old, target, policy, zone):
    """Conservative credit only on the resident's proven provider tree.

    Returns the root provider, the demand of ``target`` and, for CPU and then memory, the inventory, its use and
    what the resident gives back; or None when any of it is not proven.

    The old realized GPU groups are reused, never added to another host or
    assumed from a flavor name. Placement isn't a hold; Nova remains authoritative.
    """
    client = capacity._operator_session().client
    deadline = time.monotonic() + 15
    profiles = [p for p in policy["gpu_profiles"] if p["enabled"]]
    demands, _ = capacity._parse_all([old, target], profiles)
    before, after = demands[old.id], demands[target.id]
    if (
        not before
        or not after
        or not _same_devices(old, target, before.shape, after.shape)
        or before.numa_unverified
        or after.numa_unverified
    ):
        return None
    host_facts = capacity._HostFacts.fetch(client, deadline)
    hosts = host_facts.classify(project_id=resident.project_id, availability_zone=zone)
    alloc = client.placement(f"/allocations/{server_id}", None, deadline) or {}
    if alloc.get("project_id") != resident.project_id:
        return None
    allocations = alloc["allocations"]
    cpu, ram = before.shape.cpu_class, "MEMORY_MB"
    # No sharing/multi-root credit; every credited unit must be observed on its own supplier.
    totals = Counter()
    roots = set()
    sizes = {}
    fits = True
    for provider, allocation in allocations.items():
        if not _id(provider):
            return None
        path = f"/resource_providers/{provider}"
        rp = client.placement(path, None, deadline)
        inv = client.placement(path + "/inventories", None, deadline)
        usage = client.placement(path + "/usages", None, deadline)
        if rp is None or inv is None or usage is None:
            return None
        if inv.get("resource_provider_generation") != usage.get("resource_provider_generation"):
            return None
        root = rp.get("root_provider_uuid")
        roots.add(root)
        for rc, amount in allocation["resources"].items():
            if type(amount) is not int or amount <= 0 or (rc in (cpu, ram) and provider != root):
                return None
            totals[rc] += amount
            supply = inv["inventories"].get(rc, {}), usage["usages"].get(rc), amount
            if rc in (cpu, ram):
                sizes[rc] = supply
            else:
                fits &= _inventory_fits(*supply, amount)
    required = before.shape.expected()
    required[cpu], required[ram] = before.cpu, before.ram
    if not fits or totals != required or len(roots) != 1:
        return None
    (root,) = roots
    if capacity._admits(hosts.get(root), after) != "eligible":
        return None
    # Re-read the consumer after the inventory/usage reads: no credit after a move.
    if client.placement(f"/allocations/{server_id}", None, deadline) != alloc:
        return None
    return root, after, sizes[cpu], sizes[ram]


def same_host_capacity(resident, server_id, old, target, policy, zone):
    """Whether ``target`` fits on the resident's own host once the resident has left it."""
    own = _own_host(resident, server_id, old, target, policy, zone)
    if own is None:
        return False
    _, wanted, cpu, ram = own
    return _inventory_fits(*cpu, wanted.cpu) and _inventory_fits(*ram, wanted.ram)


def own_host_region(resident, server_id, old, probe, policy, zone):
    """Every size with the GPUs of ``probe`` that fits on the resident's own host once the resident has left it."""
    own = _own_host(resident, server_id, old, probe, policy, zone)
    if own is None:
        return None
    root, demand, *supplies = own
    host = next((row for row in policy["hosts"] if row["id"] == root and not row["removed"]), None)
    if host is None or any(
        host["gpu"].get(rc, 0) < amount
        for rc, amount in demand.shape.expected().items()
        if rc.startswith("CUSTOM_PCI_")
    ):
        return None
    bound = []
    for inventory, used, returned in supplies:
        # Nova reports whole units; anything else is left to the exact check of one size.
        if inventory.get("step_size") != 1 or not _inventory_fits(inventory, used, returned, inventory.get("min_unit")):
            return None
        free = int((inventory["total"] - inventory["reserved"]) * inventory["allocation_ratio"]) - used + returned
        bound.append(min(free, inventory["max_unit"]))
    region = capacity.size_region(host, demand.shape.cpu_class, tuple(bound))
    if region is None or any(
        inventory["min_unit"] > region[axis]["min"]
        for axis, (inventory, _, _) in zip(("vcpus", "ram_mb"), supplies, strict=True)
    ):
        return None
    return region


def has_audio(flavor):
    return bool(_gpu_shape(flavor)[1])


def without_audio(flavor):
    """The extra specs of a flavor without its audio function."""
    specs = dict(flavor.extra_specs or {})
    alias = specs.get(gpu_audio.ALIAS_SPEC)
    if isinstance(alias, str):
        names = {entry.strip().partition(":")[0] for entry in alias.split(",")}
        specs[gpu_audio.ALIAS_SPEC] = gpu_audio.without(alias, {name for name in names if gpu_audio.is_audio(name)})
    return specs


def current_flavor(info, flavors):
    """The flavor the server really has, which must still exist for the way back.

    Only its audio function may have been removed or restored since: the way back then has the same GPUs. The
    result keeps the request of the server itself, because that is what the server holds now.
    """
    actual = instance_resize.current_flavor(info, flavors)
    flavor = next((item for item in flavors if item.name == actual.name), None)
    if flavor is None:
        raise Unsafe("old_flavor_missing")
    if (actual.vcpus, actual.ram, without_audio(actual)) != (flavor.vcpus, flavor.ram, without_audio(flavor)):
        raise Unsafe("old_flavor_changed")
    return flavor.model_copy(update={"extra_specs": actual.extra_specs})
