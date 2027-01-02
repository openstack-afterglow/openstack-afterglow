"""Management path of a private-only resident instance: Afterglow's own floating IP and security group.

Users reach such an instance through the reservation VPN gateway only. Afterglow itself has no route to a tenant
network, so it keeps one floating IP on the configured management network for its own SSH. Neutron rewrites only the
destination of traffic that enters through the router's external gateway, so the security group still sees the source
address with which a controller arrives on that network.

Neither resource has a database row. Both carry the resident ID in Neutron, and every pass starts by looking for it, so
a lost answer or a crash can neither lose nor duplicate them for long.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address, ip_network

from fastapi import HTTPException
from openstack.exceptions import ConflictException, ResourceNotFound

from app.config import Settings, get_settings
from app.models.db import GpuResidentInstance
from app.models.gpu_vpn import GpuResidentVpn
from app.services import neutron
from app.services.managed_address import MANAGEMENT_ADDRESS_KEY, floating_ip_note
from app.services.work_dispatcher import DispatcherUnavailable, run_native

LOG = logging.getLogger(__name__)
SSH_PORT = 22
UNCONFIGURED = "gpu_vpn_management_unconfigured"
UNROUTED = "gpu_vpn_management_network_unrouted"
GROUP_OPEN = "gpu_vpn_security_group_open"
NETWORK_NOT_PRIVATE = "gpu_vpn_private_network_required"
ADDRESS_UNAVAILABLE = "gpu_resident_floating_ip_unavailable"
ADDRESS_UNREACHABLE = "gpu_resident_management_address_unreachable"
GROUP_IN_USE = "gpu_resident_security_group_in_use"
_GROUP_NOTE = f"Afterglow management SSH and reservation VPN of one GPU instance {neutron.AFTERGLOW_MANAGED_TAG}"
_FORMER_GROUP_NOTE = "SSH and VPN ports of an instance that was used for GPU reservations"
RESIDENT_KEY = "afterglow_gpu_resident_id"
# Releases before the management path allocated a floating IP right after the server became active.
_LEFTOVER_WINDOW = timedelta(minutes=5)


class Unusable(Exception):
    """The management path cannot be used; the message is a static code."""


def configured() -> bool:
    settings = get_settings()
    return bool(settings.reservation_vpn_management_network_id and settings.reservation_vpn_management_sources)


def require_configured() -> None:
    if not configured():
        raise HTTPException(409, UNCONFIGURED)


def user_address(resident: GpuResidentInstance, vpn: GpuResidentVpn | None) -> str | None:
    """The address people connect to. ``resident.floating_ip`` is the one Afterglow itself connects to."""
    if resident.management != "linked" and vpn is not None and vpn.private_only:
        return vpn.address
    return resident.floating_ip


# ---------------------------------------------------------------------------
# Security groups
# ---------------------------------------------------------------------------


def group_name(resident_id: str) -> str:
    return f"afterglow-gpu-resident-{resident_id}"


def _own_groups(conn, resident_id: str, project_id: str) -> list:
    name = group_name(resident_id)
    found = conn.network.security_groups(project_id=project_id, name=name)
    return sorted((g for g in found if g.name == name and g.project_id == project_id), key=lambda group: group.id)


def _admits(rule: dict, port: int) -> bool:
    """Whether an ingress rule lets new TCP connections to this port in, whatever their source."""
    if rule.get("direction") != "ingress" or str(rule.get("protocol") or "any").lower() not in {"any", "0", "tcp", "6"}:
        return False
    low, high = rule.get("port_range_min"), rule.get("port_range_max")
    return (low is None or low <= port) and (high is None or port <= high)


def _from_addresses(rule: dict) -> bool:
    """A rule for the members of a group, such as the one in every default group, admits no outside address."""
    return not rule.get("remote_group_id")


def _opens(rules: list[dict], ports: set[int], trusted: list[str], settings: Settings) -> bool:
    """Whether the rules let anyone but the gateway side and Afterglow reach one of the ports."""
    inside = [ip_network(cidr) for cidr in trusted]
    # The monitoring groups are Afterglow's own and may cover an exporter port that a manager opened for the VPN too.
    scraper = [ip_network(settings.monitoring_scrape_cidr, strict=False)] if settings.monitoring_scrape_cidr else []
    for rule in rules or []:
        if not _from_addresses(rule):
            continue
        for port in ports:
            if not _admits(rule, port):
                continue
            if rule.get("remote_address_group_id") or not rule.get("remote_ip_prefix"):
                return True
            source = ip_network(rule["remote_ip_prefix"], strict=False)
            allowed = inside if port == SSH_PORT else inside + scraper
            if not any(source.version == item.version and source.subnet_of(item) for item in allowed):
                return True
    return False


def ssh_closed(conn, server_id: str, address: str) -> bool:
    """Whether no security group of the port behind this address admits SSH from any address."""
    for port in conn.network.ports(device_id=server_id):
        fixed = {item.get("ip_address") for item in port.fixed_ips or ()}
        if address not in fixed and all(
            item.floating_ip_address != address for item in conn.network.ips(port_id=port.id)
        ):
            continue
        if port.is_port_security_enabled is False:
            return False
        groups = [conn.network.get_security_group(group_id) for group_id in port.security_group_ids or ()]
        return not any(
            _admits(rule, SSH_PORT) and _from_addresses(rule) and rule.get("ethertype", "IPv4") == "IPv4"
            for group in groups
            for rule in group.security_group_rules or ()
        )
    return False


def _sync_rules(conn, group, wanted: set[tuple[int, str]]) -> None:
    """Make the group admit exactly these (TCP port, source) pairs; its outgoing rules stay as they are."""
    found, stale = set(), []
    for rule in group.security_group_rules or ():
        if rule.get("direction") != "ingress":
            continue
        key = (rule.get("port_range_min"), rule.get("remote_ip_prefix"))
        exact = (
            rule.get("protocol") == "tcp"
            and rule.get("port_range_max") == key[0]
            and not rule.get("remote_group_id")
            and not rule.get("remote_address_group_id")
        )
        if exact and key in wanted and key not in found:
            found.add(key)
        else:
            stale.append(rule["id"])
    for port, source in sorted(wanted - found):
        neutron.create_security_group_rule(
            conn,
            group.id,
            direction="ingress",
            protocol="tcp",
            port_range_min=port,
            port_range_max=port,
            remote_ip_prefix=source,
            project_id=group.project_id,
        )
    for rule_id in stale:
        neutron.delete_security_group_rule(conn, rule_id)


def _ensure_group(conn, resident_id: str, project_id: str, wanted: set[tuple[int, str]]) -> tuple[str, set[str]]:
    """The group's ID and the IDs of duplicates that a late answer to an earlier request left behind."""
    groups = _own_groups(conn, resident_id, project_id)
    if not groups:
        groups = [
            conn.network.create_security_group(
                name=group_name(resident_id), description=_GROUP_NOTE, project_id=project_id
            )
        ]
    _sync_rules(conn, groups[0], wanted)
    return groups[0].id, {group.id for group in groups[1:]}


def _delete_group(conn, group_id: str) -> bool:
    try:
        neutron.delete_security_group(conn, group_id)
    except ConflictException:
        return False
    return True


# ---------------------------------------------------------------------------
# Registration and creation
# ---------------------------------------------------------------------------


def _subnet_cidrs(conn, network_id: str | None) -> list[str]:
    if not network_id:
        return []
    return [subnet.cidr for subnet in conn.network.subnets(network_id=network_id) if subnet.ip_version == 4]


def _named_groups(conn, project_id: str, names: list[str]) -> dict[str, list]:
    groups = list(conn.network.security_groups(project_id=project_id)) if names else []
    return {name: [group for group in groups if name in (group.id, group.name)] for name in names}


def _open_groups(conn, project_id: str, network_id: str | None, names: list[str], ports: set[int]) -> set[str]:
    settings = get_settings()
    trusted = [*settings.reservation_vpn_management_sources, *_subnet_cidrs(conn, network_id)]
    return {
        name
        for name, groups in _named_groups(conn, project_id, names).items()
        if any(_opens(group.security_group_rules, ports, trusted, settings) for group in groups)
    }


def _check_request_sync(conn, project_id: str, network_id: str | None, names: list[str]) -> None:
    if network_id:
        try:
            network = conn.network.get_network(network_id)
        except ResourceNotFound:
            network = None
        if network is None or network.is_router_external:
            raise HTTPException(422, NETWORK_NOT_PRIVATE)
        subnets = {subnet.id for subnet in conn.network.subnets(network_id=network_id)}
        routers = {
            port.device_id
            for port in neutron._iter_router_interface_ports(conn, network_id=network_id)
            if subnets & {item.get("subnet_id") for item in port.fixed_ips or ()}
        }
        # Neutron can attach a floating IP only through a router whose external gateway is on its network.
        gateways = {
            (router.external_gateway_info or {}).get("network_id")
            for router in conn.network.routers()
            if router.id in routers
        }
        if get_settings().reservation_vpn_management_network_id not in gateways:
            raise HTTPException(409, UNROUTED)
    if _open_groups(conn, project_id, network_id, names, {SSH_PORT}):
        raise HTTPException(422, GROUP_OPEN)


async def check_request(conn, project_id: str, network_id: str | None, names: list[str]) -> None:
    """Refuse a private-only registration that could not work or would leave SSH open. Reads only."""
    require_configured()
    await run_native(_check_request_sync, conn, project_id, network_id, names)


async def prepare_group(conn, resident: GpuResidentInstance, vpn: GpuResidentVpn) -> str:
    """The security group that the server is created with, so it is never reachable without it."""
    if not configured():
        raise Unusable(UNCONFIGURED)
    request = resident.instance_request
    names, network_id = request.get("security_groups") or [], request.get("network_id")

    def prepare() -> str:
        # The groups may have changed since the registration.
        if _open_groups(conn, resident.project_id, network_id, names, {SSH_PORT, *vpn.ports}):
            raise Unusable(GROUP_OPEN)
        wanted = {(SSH_PORT, source) for source in get_settings().reservation_vpn_management_sources}
        group_id, _ = _ensure_group(conn, resident.resident_id, resident.project_id, wanted)
        return group_id

    return await run_native(prepare)


async def creation_groups(conn, project_id: str, network_id: str | None, group_id: str, names: list[str]) -> list[str]:
    """Leave out groups added by default that admit SSH from elsewhere, such as an opened default group."""
    opened = await run_native(_open_groups, conn, project_id, network_id, names, {SSH_PORT})
    return [group_id, *(name for name in names if name not in opened)]


# ---------------------------------------------------------------------------
# Maintenance
# ---------------------------------------------------------------------------


def _time(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _leftover(server, floating) -> bool:
    """A floating IP that an earlier release attached on creation without recording it.

    It never set a description, and allocated the address right after the server became active. Servers created since
    carry the management key from the start, so an address that someone assigned to them is never mistaken for one.
    """
    if MANAGEMENT_ADDRESS_KEY in (server.metadata or {}) or floating.description:
        return False
    created, allocated = _time(server.created_at), _time(floating.created_at)
    active = _time(server.launched_at) or created
    return bool(created and allocated and created <= allocated <= active + _LEFTOVER_WINDOW)


def _own_addresses(conn, resident_id: str, project_id: str) -> list:
    note = floating_ip_note(resident_id)
    found = conn.network.ips(project_id=project_id, description=note)
    return [item for item in found if item.description == note and item.project_id == project_id]


def _ensure_address(conn, resident_id: str, project_id: str, server, port, fixed: str) -> str:
    network_id = get_settings().reservation_vpn_management_network_id
    note = floating_ip_note(resident_id)
    marked = _own_addresses(conn, resident_id, project_id)
    usable = sorted(
        (item for item in marked if item.floating_network_id == network_id),
        key=lambda item: (item.port_id != port.id, item.id),
    )
    for extra in marked:
        if not usable or extra.id != usable[0].id:
            neutron.delete_floating_ip(conn, extra.id)
    if usable:
        current = usable[0]
        if (current.port_id, current.fixed_ip_address) != (port.id, fixed):
            conn.network.update_ip(current.id, port_id=port.id, fixed_ip_address=fixed)
        return current.floating_ip_address
    for item in conn.network.ips(port_id=port.id):
        if item.floating_network_id == network_id and item.fixed_ip_address == fixed:
            # A fixed IP takes one address of a network, so an existing one is used. Only ours is marked as ours.
            if _leftover(server, item):
                conn.network.update_ip(item.id, description=note)
            return item.floating_ip_address
        if _leftover(server, item):
            neutron.delete_floating_ip(conn, item.id)
    try:
        # One request allocates and attaches: a refusal leaves no address behind.
        created = conn.network.create_ip(
            floating_network_id=network_id, port_id=port.id, fixed_ip_address=fixed, description=note
        )
    except ResourceNotFound:
        raise Unusable(UNROUTED) from None
    return created.floating_ip_address


def _private_port(conn, server_id: str):
    """The same port and address as ``gpu_access.private_port``."""
    for port in conn.network.ports(device_id=server_id):
        for item in port.fixed_ips or ():
            try:
                return port, str(IPv4Address(item.get("ip_address"))), item.get("subnet_id")
            except ValueError:
                continue
    raise Unusable("gpu_resident_no_reachable_address")


def _ensure_sync(conn, resident_id: str, project_id: str, server_id: str, extra_ports: list[int]) -> str:
    settings = get_settings()
    server = conn.compute.get_server(server_id)
    port, fixed, subnet_id = _private_port(conn, server_id)
    subnet = conn.network.get_subnet(subnet_id).cidr
    sources, ports = settings.reservation_vpn_management_sources, {SSH_PORT, *extra_ports}
    wanted = {(SSH_PORT, source) for source in sources} | {(number, subnet) for number in ports}
    group_id, duplicates = _ensure_group(conn, resident_id, project_id, wanted)
    if port.is_port_security_enabled is False:
        raise Unusable(GROUP_OPEN)  # Security groups have no effect on this port.
    current = list(port.security_group_ids or ())
    others = [item for item in current if item != group_id and item not in duplicates]
    if set(current) != {group_id, *others}:
        neutron.update_port_security_groups(conn, port.id, [*others, group_id])
    for duplicate in duplicates:
        _delete_group(conn, duplicate)
    # Checked before an address exists, and on every pass because project members can change their groups.
    for other in others:
        if _opens(conn.network.get_security_group(other).security_group_rules, ports, [*sources, subnet], settings):
            raise Unusable(GROUP_OPEN)
    address = _ensure_address(conn, resident_id, project_id, server, port, fixed)
    if (server.metadata or {}).get(MANAGEMENT_ADDRESS_KEY) != address:
        # Nova lists it like any other floating IP; this is how the rest of Afterglow knows not to offer it.
        conn.compute.set_server_metadata(server_id, **{MANAGEMENT_ADDRESS_KEY: address})
    return address


async def ensure(conn, resident: GpuResidentInstance, vpn: GpuResidentVpn) -> str:
    """Bring the group, its rules and the address to the wanted state; return the management address."""
    try:
        return await run_native(
            _ensure_sync, conn, resident.resident_id, resident.project_id, resident.instance_id, vpn.ports
        )
    except (Unusable, DispatcherUnavailable):
        raise
    except Exception:
        LOG.warning("GPU resident management address unavailable (resident=%s)", resident.resident_id, exc_info=True)
        raise Unusable(ADDRESS_UNAVAILABLE) from None


# ---------------------------------------------------------------------------
# Removal
# ---------------------------------------------------------------------------


def _release_addresses_sync(conn, resident_id: str, project_id: str, server_id: str | None) -> None:
    for item in _own_addresses(conn, resident_id, project_id):
        neutron.delete_floating_ip(conn, item.id)
    if server_id is None:
        return
    server = conn.compute.get_server(server_id)
    for port in conn.network.ports(device_id=server_id):
        for item in conn.network.ips(port_id=port.id):
            if _leftover(server, item):
                neutron.delete_floating_ip(conn, item.id)


async def release_addresses(conn, resident: GpuResidentInstance, server_id: str | None) -> None:
    """Delete the floating IPs Afterglow created for this resident; one that someone else attached stays."""
    await run_native(_release_addresses_sync, conn, resident.resident_id, resident.project_id, server_id)


async def release_group(conn, resident: GpuResidentInstance) -> None:
    """Delete the group once the server is gone. Neutron refuses while any port uses it."""

    def release() -> bool:
        groups = _own_groups(conn, resident.resident_id, resident.project_id)
        return all([_delete_group(conn, group.id) for group in groups])

    if not await run_native(release):
        raise Unusable(GROUP_IN_USE)


def _hand_over_sync(conn, resident_id: str, project_id: str, server_id: str) -> None:
    for item in _own_addresses(conn, resident_id, project_id):
        neutron.delete_floating_ip(conn, item.id)
    sources = set(get_settings().reservation_vpn_management_sources)
    for group in _own_groups(conn, resident_id, project_id):
        for rule in group.security_group_rules or ():
            if rule.get("direction") == "ingress" and rule.get("remote_ip_prefix") in sources:
                neutron.delete_security_group_rule(conn, rule["id"])
        if group.description == _GROUP_NOTE:
            conn.network.update_security_group(group.id, description=_FORMER_GROUP_NOTE)
    server = conn.compute.get_server(server_id)
    keys = [key for key in (MANAGEMENT_ADDRESS_KEY, RESIDENT_KEY) if key in (server.metadata or {})]
    if keys:
        conn.compute.delete_server_metadata(server_id, keys)


async def hand_over(conn, resident: GpuResidentInstance) -> None:
    """The instance stays and becomes an ordinary one of its project.

    Only Afterglow's own way in goes: its floating IP on the management network, the rules that admit the controllers
    and the labels. The group keeps the rules for the subnet, because people reach the instance through them. Without
    Afterglow's mark no job takes the group or the instance for its own. Repeating it is safe; the labels go last.
    """
    await run_native(_hand_over_sync, conn, resident.resident_id, resident.project_id, resident.instance_id)
