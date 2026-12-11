"""SSH account helpers shared by on-demand and resident GPU reservations.

Only public keys cross these helpers. Resident VMs read the grant from Nova server metadata; they never hold
Afterglow credentials, and expiry is enforced inside the VM as well as by the reservation worker.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from typing import Any

from fastapi import HTTPException

from app.services.work_dispatcher import run_native

ACCESS_METADATA_PREFIX = "afterglow_access_"
RESERVATION_KEY = ACCESS_METADATA_PREFIX + "reservation"
USER_KEY = ACCESS_METADATA_PREFIX + "user"
EXPIRES_KEY = ACCESS_METADATA_PREFIX + "expires"
KEY_PREFIX = ACCESS_METADATA_PREFIX + "key_"
KEY_CHUNK_SIZE = 240  # Nova rejects metadata values longer than 255 characters.
MAX_KEY_CHUNKS = 5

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


def linux_username(username: str | None, user_id: str) -> str:
    """Map a Keystone user name to a valid, collision-resistant Linux account name.

    A name already valid on Linux is used as is, which keeps the SSH command recognisable. Anything that needed
    rewriting, or that collides with a system account, gets a stable suffix from the Keystone user ID so two
    different people can never land on the same home directory.
    """
    raw = (username or "").strip()
    if _USERNAME.fullmatch(raw) and raw not in _RESERVED_USERNAMES and not raw.startswith("systemd"):
        return raw
    suffix = hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:8]
    cleaned = re.sub(r"[^a-z0-9_-]", "_", raw.lower()).strip("-")
    if not cleaned or not re.match(r"[a-z_]", cleaned[0]):
        cleaned = f"u_{cleaned}"
    return f"{cleaned[:23]}_{suffix}"


def ssh_command(user: str, host: str | None) -> str | None:
    return f"ssh {user}@{host}" if host else None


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


def _release_floating_ip_sync(conn, server_id: str, address: str) -> None:
    from app.services import neutron

    for port in conn.network.ports(device_id=server_id):
        for floating in conn.network.ips(port_id=port.id):
            if getattr(floating, "floating_ip_address", None) == address:
                neutron.delete_floating_ip(conn, floating.id)


async def release_floating_ip(conn, server_id: str, address: str) -> None:
    """Delete only the exact floating IP Afterglow recorded for this server."""
    await run_native(_release_floating_ip_sync, conn, server_id, address)


def access_metadata(reservation_id: str, user: str, expires_at: datetime, public_key: str) -> dict[str, str]:
    chunks = [public_key[i : i + KEY_CHUNK_SIZE] for i in range(0, len(public_key), KEY_CHUNK_SIZE)]
    if not chunks or len(chunks) > MAX_KEY_CHUNKS:
        raise HTTPException(422, "gpu_reservation_key_invalid")
    metadata = {
        RESERVATION_KEY: reservation_id,
        USER_KEY: user,
        EXPIRES_KEY: str(int(expires_at.timestamp())),
    }
    for index, chunk in enumerate(chunks):
        metadata[f"{KEY_PREFIX}{index}"] = chunk
    return metadata


def access_metadata_keys() -> list[str]:
    return [RESERVATION_KEY, USER_KEY, EXPIRES_KEY, *(f"{KEY_PREFIX}{index}" for index in range(MAX_KEY_CHUNKS))]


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


AGENT_SOURCE = r'''#!/usr/bin/env python3
"""Afterglow resident GPU VM access agent: applies the SSH grant published in Nova server metadata."""
import json
import os
import pwd
import re
import subprocess
import time
import urllib.request

META_URL = "http://169.254.169.254/openstack/latest/meta_data.json"
STATE_PATH = "/var/lib/afterglow-access/state.json"
USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
KEY_RE = re.compile(
    r"^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com) [A-Za-z0-9+/]{16,1000}={0,2}$"
)
PROTECTED = {"root", "ubuntu", "debian", "admin", "centos", "fedora", "cloud-user", "ec2-user", "nobody", "sshd"}


def parse_grant(meta, now):
    user = meta.get("afterglow_access_user")
    reservation = meta.get("afterglow_access_reservation")
    try:
        expires = int(meta.get("afterglow_access_expires", "0"))
    except (TypeError, ValueError):
        return None
    if not isinstance(user, str) or not USER_RE.match(user) or user in PROTECTED or user.startswith("systemd"):
        return None
    if not reservation or expires <= now:
        return None
    parts = []
    for index in range(8):
        part = meta.get("afterglow_access_key_%d" % index)
        if part is None:
            break
        parts.append(part)
    key = "".join(parts)
    if not KEY_RE.match(key):
        return None
    return {"user": user, "reservation": reservation, "expires": expires, "key": key}


def load_state():
    try:
        with open(STATE_PATH) as handle:
            state = json.load(handle)
    except (OSError, ValueError):
        state = {}
    state.setdefault("managed", [])
    state.setdefault("active", None)
    return state


def save_state(state):
    os.makedirs(os.path.dirname(STATE_PATH), mode=0o755, exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as handle:
        json.dump(state, handle)
    os.replace(tmp, STATE_PATH)


def fetch_meta():
    try:
        with urllib.request.urlopen(META_URL, timeout=5) as response:
            payload = json.load(response)
    except Exception:
        return None
    meta = payload.get("meta") if isinstance(payload, dict) else None
    return meta if isinstance(meta, dict) else {}


def revoke(user):
    """Remove the key only; running sessions and the home directory are left alone."""
    try:
        home = pwd.getpwnam(user).pw_dir
    except KeyError:
        return
    path = os.path.join(home, ".ssh", "authorized_keys")
    if os.path.exists(path):
        open(path, "w").close()


def grant(entry, managed):
    user = entry["user"]
    try:
        info = pwd.getpwnam(user)
    except KeyError:
        subprocess.run(["useradd", "--create-home", "--shell", "/bin/bash", user], check=True)
        subprocess.run(["usermod", "-p", "*", user], check=True)
        info = pwd.getpwnam(user)
        if user not in managed:
            managed.append(user)
    if user not in managed or info.pw_uid < 1000:
        raise RuntimeError("refusing to manage a pre-existing account")
    ssh_dir = os.path.join(info.pw_dir, ".ssh")
    os.makedirs(ssh_dir, mode=0o700, exist_ok=True)
    os.chown(ssh_dir, info.pw_uid, info.pw_gid)
    os.chmod(ssh_dir, 0o700)
    path = os.path.join(ssh_dir, "authorized_keys")
    with open(path, "w") as handle:
        handle.write(entry["key"] + "\n")
    os.chown(path, info.pw_uid, info.pw_gid)
    os.chmod(path, 0o600)


def main():
    now = int(time.time())
    state = load_state()
    active = state["active"]
    meta = fetch_meta()
    if meta is None:
        desired = active if active and active["expires"] > now else None
    else:
        desired = parse_grant(meta, now)
    if active and desired != active:
        if not desired or desired["user"] != active["user"]:
            revoke(active["user"])
        active = None
    if desired and desired != active:
        grant(desired, state["managed"])
        active = desired
    state["active"] = active
    save_state(state)


if __name__ == "__main__":
    main()
'''

AGENT_SERVICE = """[Unit]
Description=Apply Afterglow GPU reservation SSH access
After=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/afterglow-access-agent
"""

AGENT_TIMER = """[Unit]
Description=Poll Afterglow GPU reservation SSH access

[Timer]
OnBootSec=20s
OnUnitActiveSec=30s
AccuracySec=5s

[Install]
WantedBy=timers.target
"""


def resident_agent_userdata() -> str:
    """Shell part for cloud-init; a script part never collides with managed cloud-config keys."""
    return (
        "#!/bin/bash\n"
        "set -eu\n"
        "install -d -m 0755 /usr/local/sbin /var/lib/afterglow-access\n"
        "cat > /usr/local/sbin/afterglow-access-agent <<'AFTERGLOW_ACCESS_AGENT'\n"
        f"{AGENT_SOURCE}"
        "AFTERGLOW_ACCESS_AGENT\n"
        "chmod 0755 /usr/local/sbin/afterglow-access-agent\n"
        "cat > /etc/systemd/system/afterglow-access.service <<'AFTERGLOW_ACCESS_UNIT'\n"
        f"{AGENT_SERVICE}"
        "AFTERGLOW_ACCESS_UNIT\n"
        "cat > /etc/systemd/system/afterglow-access.timer <<'AFTERGLOW_ACCESS_TIMER'\n"
        f"{AGENT_TIMER}"
        "AFTERGLOW_ACCESS_TIMER\n"
        "systemctl daemon-reload\n"
        "systemctl enable --now afterglow-access.timer\n"
    )
