"""Which addresses Afterglow may contact as a server outside of OpenStack.

A domain manager types the address, and the controllers have a route to networks that the manager has not. So nothing is
allowed unless a system administrator named the network, and these always win over that: addresses that are never a
server, the administrator's denied networks, and everything Afterglow can find out about its own infrastructure. When it
cannot find out, the answer is no.

Only literal addresses are accepted. A name could resolve to another address on the next connection, and whoever owns it
would decide which. ``require`` returns the canonical address, and that is the one to connect to.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket
import time
from pathlib import Path
from urllib.parse import urlsplit

from app.config import get_settings
from app.services.work_dispatcher import DispatcherUnavailable, run_native

LOG = logging.getLogger(__name__)
DISABLED = "gpu_external_disabled"
REFUSED = "gpu_external_address_refused"
# The address of a server or floating IP of this cloud: such an instance is linked instead.
OPENSTACK = "gpu_external_address_openstack"
UNVERIFIED = "gpu_external_address_unverified"
CODES = frozenset({DISABLED, REFUSED, OPENSTACK, UNVERIFIED})

# A registration needs an answer this recent. Servers that are already registered may use one that is a little older, so
# that a short outage of the OpenStack API does not stop the end of bookings on them.
FRESH_SECONDS = 300
STALE_SECONDS = 3600
_ESSENTIAL = ("os_auth_url", "database_url", "redis_url")
_NEVER = tuple(
    map(
        ipaddress.ip_network,
        (
            "0.0.0.0/8",
            "127.0.0.0/8",
            "169.254.0.0/16",  # Link-local, with the metadata address of most clouds.
            "100.100.100.200/32",  # Metadata address of Alibaba Cloud.
            "192.0.0.0/24",  # IETF protocol assignments; Oracle Cloud has a metadata address in it.
            "224.0.0.0/4",
            "240.0.0.0/4",
            "::/96",  # Unspecified, loopback and IPv4-compatible.
            "fe80::/10",
            "fec0::/10",
            "ff00::/8",
            "fd00:ec2::/32",  # Metadata address of AWS.
            # An IPv4 address inside of an IPv6 address would escape the rules for IPv4.
            "64:ff9b::/96",
            "64:ff9b:1::/48",
            "2001::/32",
            "2002::/16",
        ),
    )
)

Address = ipaddress.IPv4Address | ipaddress.IPv6Address


class Refused(Exception):
    """The address must not be contacted; the message is one of ``CODES`` and never says which rule applied."""


class _Unknown(Exception):
    """Part of the infrastructure could not be determined."""


def enabled() -> bool:
    return bool(get_settings().gpu_resident_external_networks)


def canonical(value: str) -> Address:
    """The address that a connection to ``value`` would reach. Names and unusual notations are refused."""
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError:
        raise Refused(REFUSED) from None
    if address.version == 6:
        if address.scope_id:
            raise Refused(REFUSED)
        address = address.ipv4_mapped or address
    return address


def _within(address: Address, networks) -> bool:
    return any(address.version == network.version and address in network for network in networks)


def _networks(value: str) -> list:
    return [ipaddress.ip_network(item) for item in value.split(",") if item]


def check_static(address: Address) -> None:
    """The rules that need no lookup. The settings are read every time, so a change applies to registered servers."""
    settings = get_settings()
    if not settings.gpu_resident_external_networks:
        raise Refused(DISABLED)
    if (
        not _within(address, _networks(settings.gpu_resident_external_networks))
        or _within(address, _NEVER)
        or _within(address, _networks(settings.gpu_resident_external_denied_networks))
        or address.is_loopback
        or address.is_multicast
        or address.is_unspecified
        or address.is_link_local
    ):
        raise Refused(REFUSED)


# ---------------------------------------------------------------------------
# Own infrastructure
# ---------------------------------------------------------------------------


def _local_addresses() -> set[Address]:
    """Every address of this machine and the gateways of its networks. The backend uses the network of its host."""
    found: set[Address] = set()
    trie, routes, six = (Path("/proc/net") / name for name in ("fib_trie", "route", "if_inet6"))
    if trie.exists():
        previous = ""
        for line in trie.read_text().splitlines():
            if "/32 host LOCAL" in line and (match := re.search(r"(\d+(?:\.\d+){3})", previous)):
                found.add(ipaddress.ip_address(match[1]))
            previous = line
        for line in routes.read_text().splitlines()[1:]:
            fields = line.split()
            if len(fields) > 2 and fields[2] != "00000000":
                found.add(ipaddress.IPv4Address(bytes.fromhex(fields[2])[::-1]))
        if six.exists():
            for line in six.read_text().splitlines():
                found.add(ipaddress.IPv6Address(bytes.fromhex(line.split()[0])))
    else:  # Not Linux: development machines only.
        found |= _resolve(socket.gethostname())
    if not any(not address.is_loopback for address in found):
        raise _Unknown("the addresses of this machine")
    return found


def _resolve(host: str) -> set[Address]:
    try:
        return {canonical(item[4][0].partition("%")[0]) for item in socket.getaddrinfo(host, None)}
    except (OSError, UnicodeError, Refused):
        raise _Unknown(f"the address of {host}") from None


def _machine(host: str) -> set[Address]:
    """The addresses of another machine. Debian maps a machine's own name to 127.0.1.1, which says nothing."""
    found = _resolve(host)
    if (
        all(address.is_loopback for address in found)
        and host.partition(".")[0] != socket.gethostname().partition(".")[0]
    ):
        raise _Unknown(f"the address of {host}")
    return found


def _settings_addresses() -> set[Address]:
    """The hosts in Afterglow's own configuration: Keystone, database, cache and every other service URL."""
    found: set[Address] = set()
    for name, value in get_settings().model_dump().items():
        if not isinstance(value, str) or not value:
            continue
        if name.endswith("_host"):
            hosts = [value]
        elif "://" in value:
            try:
                hosts = [urlsplit(item).hostname for item in re.split(r"[\s,]+", value) if "://" in item]
            except ValueError:
                hosts = []
        else:
            continue
        for host in filter(None, hosts):
            try:
                found |= _resolve(host)
            except _Unknown:
                # An optional service whose name means nothing here is not used either.
                if name in _ESSENTIAL:
                    raise
    return found


def _cloud_addresses(conn) -> set[Address]:
    """Service endpoints, compute nodes, hosts of the Nova services, and the gateways of the external networks."""
    found: set[Address] = set()
    endpoints = {urlsplit(item.url).hostname for item in conn.identity.endpoints()} - {None}
    services = {item.host for item in conn.compute.services()} - {None}
    if not endpoints or not services:
        raise _Unknown("the services of OpenStack")
    for host in endpoints:
        found |= _resolve(host)
    located = set()
    for item in conn.compute.hypervisors(details=True):
        if item.host_ip:
            found.add(canonical(item.host_ip))
            located.add((item.service_details or {}).get("host") or item.name)
    for host in services:
        try:
            found |= _machine(host)
        except _Unknown:
            if host not in located:
                raise
    networks = {network.id for network in conn.network.networks(is_router_external=True)}
    management = get_settings().reservation_vpn_management_network_id
    for network_id in networks | ({management} if management else set()):
        for subnet in conn.network.subnets(network_id=network_id):
            if subnet.gateway_ip:
                found.add(canonical(subnet.gateway_ip))
    return found


def _with_cloud(function, *arguments):
    from app.services import keystone

    conn = keystone.get_admin_project_connection(shared_token=True)
    try:
        return function(conn, *arguments)
    finally:
        conn.close()


def _infrastructure_sync() -> frozenset[Address]:
    return frozenset(_local_addresses() | _settings_addresses() | _with_cloud(_cloud_addresses))


def _cloud_use_sync(address: Address) -> str | None:
    """Whether Neutron knows this address. Which project uses it is not reported."""

    def read(conn) -> str | None:
        if address.version == 4 and any(True for _ in conn.network.ips(floating_ip_address=str(address))):
            return OPENSTACK
        used = [
            port
            for port in conn.network.ports(fixed_ips=f"ip_address={address}")
            if any(item.get("ip_address") == str(address) for item in port.fixed_ips or ())
        ]
        if any((port.device_owner or "").startswith("compute:") for port in used):
            return OPENSTACK
        # Routers, DHCP and load balancers. A port without a device only reserves the address for a server like this.
        return REFUSED if any(port.device_id or port.device_owner for port in used) else None

    return _with_cloud(read)


_known: dict[object, tuple[float, object]] = {}
_locks: dict[object, asyncio.Lock] = {}


def forget() -> None:
    _known.clear()
    _locks.clear()


async def _lookup(key, function, *arguments, registering: bool):
    async with _locks.setdefault((id(asyncio.get_running_loop()), key), asyncio.Lock()):
        taken, value = _known.get(key, (None, None))
        age = time.monotonic() - taken if taken is not None else float("inf")
        if age < FRESH_SECONDS:
            return value
        try:
            value = await run_native(function, *arguments)
        except DispatcherUnavailable:
            raise
        except Exception as exc:
            reason = str(exc) if isinstance(exc, _Unknown) else type(exc).__name__
            # For the administrator: this keeps every external server from being added until it is solved.
            LOG.warning("Addresses that external servers must not use could not be determined: %s", reason)
            if registering or age >= STALE_SECONDS:
                raise Refused(UNVERIFIED) from None
            return value
        if len(_known) > 1024:
            _known.clear()
        _known[key] = (time.monotonic(), value)
        return value


async def refuse_own(value: str) -> None:
    """For public addresses that somebody typed: never one of our own servers, nor an instance of this cloud."""
    address = canonical(value)
    if _within(address, _NEVER) or address in await _lookup("infrastructure", _infrastructure_sync, registering=False):
        raise Refused(REFUSED)
    if code := await _lookup(address, _cloud_use_sync, address, registering=False):
        raise Refused(code)


async def require(value: str, *, registering: bool = False) -> str:
    """The canonical address to connect to, or ``Refused``. Call this before every connection."""
    address = canonical(value)
    check_static(address)
    if address in await _lookup("infrastructure", _infrastructure_sync, registering=registering):
        raise Refused(REFUSED)
    if registering:
        _known.pop(address, None)
    if code := await _lookup(address, _cloud_use_sync, address, registering=registering):
        raise Refused(code)
    return str(address)
