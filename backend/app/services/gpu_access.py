"""SSH account and network helpers for GPU reservations."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from ipaddress import IPv4Address
from typing import Any

from fastapi import HTTPException

from app.services.gpu_resident_management_guest import CLOUD_HOME_NOTE
from app.services.work_dispatcher import run_native

_logger = logging.getLogger(__name__)

_USERNAME = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
_RESERVED_USERNAMES = frozenset(
    {
        "root",
        "daemon",
        "bin",
        "sys",
        "sync",
        "games",
        "man",
        "lp",
        "mail",
        "news",
        "uucp",
        "proxy",
        "backup",
        "list",
        "irc",
        "nobody",
        "sshd",
        "ubuntu",
        "debian",
        "admin",
        "centos",
        "fedora",
        "cloud-user",
        "ec2-user",
        "afterglow",
    }
)


def is_protected_linux_username(name: str) -> bool:
    return name in _RESERVED_USERNAMES or name.startswith(("systemd", "agm_"))


def suffixed_linux_username(name: str, user_id: str) -> str:
    suffix = hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:8]
    return f"{name[:23]}_{suffix}"


def linux_username(username: str | None, user_id: str) -> str:
    """Map a Keystone user name to a valid, collision-resistant Linux account name.

    A name already valid on Linux is used as is, which keeps the SSH command recognisable. Anything that needed
    rewriting, or that collides with a protected name, gets a stable suffix from the Keystone user ID. The
    resident guest checks actual account ownership before its first grant.
    """
    raw = (username or "").strip()
    if _USERNAME.fullmatch(raw) and not is_protected_linux_username(raw):
        return raw
    cleaned = re.sub(r"[^a-z0-9_-]", "_", raw.lower()).strip("-")
    if cleaned.startswith(("systemd", "agm_")):
        cleaned = f"u_{cleaned}"
    if not cleaned or not re.match(r"[a-z_]", cleaned[0]):
        cleaned = f"u_{cleaned}"
    return suffixed_linux_username(cleaned, user_id)


def ssh_command(user: str, host: str | None, port: int = 22) -> str | None:
    return f"ssh {'' if port == 22 else f'-p {port} '}{user}@{host}" if host else None


async def resolve_public_key(conn, key_name: str) -> str:
    """Read the public half of the caller's own Nova key pair; the private key never reaches Afterglow."""
    from app.models.gpu_reservations import normalize_ssh_public_key

    try:
        keypair = await run_native(lambda: conn.compute.get_keypair(key_name))
        public_key = getattr(keypair, "public_key", None) or (
            keypair.get("public_key") if isinstance(keypair, dict) else None
        )
        if not isinstance(public_key, str):
            raise ValueError("key pair has no public key")
        return normalize_ssh_public_key(public_key)
    except Exception:
        raise HTTPException(422, "gpu_reservation_key_unavailable") from None


def _ensure_floating_ip_sync(conn, server_id: str) -> str:
    from app.services import neutron

    ports = list(conn.network.ports(device_id=server_id))
    if not ports:
        raise RuntimeError("instance has no network port")
    for port in ports:
        # A port on an external (provider) network is already reachable at its fixed address; such networks have
        # no router, so a floating IP can never be attached there.
        network = conn.network.get_network(port.network_id)
        if getattr(network, "is_router_external", False):
            for item in port.fixed_ips or []:
                if item.get("ip_address"):
                    return item["ip_address"]
    for port in ports:
        for existing in conn.network.ips(port_id=port.id):
            address = getattr(existing, "floating_ip_address", None)
            if address:
                return address
    port = ports[0]
    subnet_ids = {item.get("subnet_id") for item in (port.fixed_ips or []) if item.get("subnet_id")}
    external_network_id = neutron.find_external_network_for_subnets(conn, subnet_ids)
    if not external_network_id:
        raise RuntimeError("instance subnet is not routed to an external network")
    created = neutron.create_floating_ip(conn, external_network_id)
    try:
        neutron.associate_floating_ip(conn, created.id, server_id, port.id)
    except Exception:
        neutron.delete_floating_ip(conn, created.id)
        raise
    return created.floating_ip_address


async def ensure_floating_ip(conn, server_id: str) -> str:
    """Return the server's SSH address: its fixed IP on an external network, else a floating IP (allocated if none)."""
    return await run_native(_ensure_floating_ip_sync, conn, server_id)


def _linked_ssh_address_sync(conn, server_id: str) -> str | None:
    ports = list(conn.network.ports(device_id=server_id))
    for port in ports:
        for existing in conn.network.ips(port_id=port.id):
            if existing.floating_ip_address:
                return existing.floating_ip_address
    for port in ports:
        if conn.network.get_network(port.network_id).is_router_external:
            for item in port.fixed_ips or []:
                if item.get("ip_address"):
                    return item["ip_address"]
    return None


async def linked_ssh_address(conn, server_id: str) -> str | None:
    """Resolve an existing external address without modifying Neutron."""
    return await run_native(_linked_ssh_address_sync, conn, server_id)


def _fixed_ipv4_sync(conn, server_id: str) -> str | None:
    for port in conn.network.ports(device_id=server_id):
        for item in port.fixed_ips or ():
            address = item.get("ip_address")
            if not address:
                continue
            try:
                IPv4Address(address)
            except ValueError:
                continue
            return address
    return None


def _private_port_sync(conn, server_id: str) -> tuple[str, str, str | None] | None:
    for port in conn.network.ports(device_id=server_id):
        for item in port.fixed_ips or ():
            try:
                address = str(IPv4Address(item.get("ip_address")))
            except ValueError:
                continue
            return address, port.network_id, item.get("subnet_id")
    return None


async def private_port(conn, server_id: str) -> tuple[str, str, str | None] | None:
    """Address, network and subnet of the first fixed IPv4 in port order, the same address ``fixed_ipv4`` returns."""
    return await run_native(_private_port_sync, conn, server_id)


async def fixed_ipv4(conn, server_id: str) -> str | None:
    """Read the first fixed IPv4 in port order, without changing Neutron or blocking readiness on failure."""
    try:
        return await run_native(_fixed_ipv4_sync, conn, server_id)
    except Exception:
        _logger.warning("GPU instance fixed IPv4 unavailable (server=%s)", server_id, exc_info=True)
        return None


def _release_floating_ip_sync(conn, server_id: str, address: str) -> None:
    from app.services import neutron

    for port in conn.network.ports(device_id=server_id):
        for floating in conn.network.ips(port_id=port.id):
            if getattr(floating, "floating_ip_address", None) == address:
                neutron.delete_floating_ip(conn, floating.id)


async def release_floating_ip(conn, server_id: str, address: str) -> None:
    """Delete only the exact floating IP Afterglow recorded for this server."""
    await run_native(_release_floating_ip_sync, conn, server_id, address)


def on_demand_userdata(user: str, *, public_key: str | None, github_username: str | None) -> str:
    """Cloud-config that creates the requester's own sudo account on a VM in their own project."""
    entry: dict[str, Any] = {
        "name": user,
        "gecos": "Afterglow GPU reservation",
        "shell": "/bin/bash",
        "lock_passwd": True,
        "sudo": "ALL=(ALL) NOPASSWD:ALL",
    }
    if public_key:
        entry["ssh_authorized_keys"] = [public_key]
    elif github_username:
        entry["ssh_import_id"] = [f"gh:{github_username}"]
    else:
        raise HTTPException(422, "gpu_reservation_key_invalid")
    # JSON is valid YAML; it keeps every interpolated value quoted.
    return "#cloud-config\n" + json.dumps({"users": ["default", entry]}, ensure_ascii=False) + "\n"


def resident_management_userdata(user: str, public_key: str) -> str:
    """Create a dedicated management login without adding its key to the default user."""
    data = json.loads(on_demand_userdata(user, public_key=public_key, github_username=None).split("\n", 1)[1])
    data["runcmd"] = [["/bin/bash", "-c", CLOUD_HOME_NOTE, "bash", user]]
    return "#cloud-config\n" + json.dumps(data, ensure_ascii=False) + "\n"
