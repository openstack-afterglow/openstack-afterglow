"""Bounded, unprivileged APT cache search over the existing pinned guest connection."""

import re
import shlex
from urllib.parse import urlsplit

from app.services import apt_formats, gpu_resident_ssh
from app.services import gpu_reservations as base
from app.services import gpu_resident_package_guest as guest
from app.services import gpu_resident_package_inventory as inventory

PAGE = 30
SCRIPT = r"""
set -euo pipefail
export LC_ALL=C.UTF-8 PATH=/usr/sbin:/usr/bin:/sbin:/bin
id=$(awk -F= '$1 == "ID" { gsub(/^["\047]|["\047]$/, "", $2); print $2; exit }' /etc/os-release)
[[ $id == ubuntu || $id == debian ]] || exit 42
[[ $2 =~ ^[0-9]{1,6}$ ]] || exit 43
result=$(mktemp)
trap 'rm -f -- "$result"' EXIT
# A quoted POSIX ERE from the API; "--" ends options even for leading hyphens.
apt-cache search -- "$1" | LC_ALL=C sort -u -t ' ' -k1,1 >"$result"
wc -l <"$result"
sed -n "$(( $2 + 1 )),$(( $2 + 30 ))p" "$result" | cut -c 1-700
printf '\n--policy--\n'
mapfile -t names < <(sed -n "$(( $2 + 1 )),$(( $2 + 30 ))p" "$result" | cut -d ' ' -f1)
if (( ${#names[@]} )); then apt-cache policy -- "${names[@]}"; fi
"""
_VERSION = re.compile(r"[A-Za-z0-9.+~:-]{1,200}")
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/+~-]{0,100}")


def _origin(uri, archive):
    try:
        host = urlsplit(uri).hostname
        if not host or not inventory._public(uri) or not _LABEL.fullmatch(host):
            return None
    except ValueError:
        return None
    if not _LABEL.fullmatch(archive):
        return None
    return f"{host} {archive}"


def parse(raw, offset):
    before, separator, policy = raw.decode("utf-8", "replace").partition("\n--policy--\n")
    total, _, answers = before.partition("\n")
    total = total.strip()
    if not separator or not re.fullmatch(r"[0-9]{1,7}", total):
        raise ValueError("unexpected apt cache reply")
    items = {}
    for line in answers.splitlines():
        if not line:
            continue
        name, marker, description = line.partition(" - ")
        if not marker or not guest.valid_name(name) or name in items or len(items) >= PAGE:
            raise ValueError("unexpected package name")
        items[name] = {
            "name": name,
            "description": apt_formats.plain(description, 500),
            "installed": None,
            "candidate": None,
            "origin": None,
        }
    row = None
    candidate = False
    for line in policy.splitlines():
        if line and not line[0].isspace():
            row = items.get(line.removesuffix(":"))
            candidate = False
        if row is None:
            continue
        words = line.split()
        if len(words) == 2 and words[0] in {"Installed:", "Candidate:"} and _VERSION.fullmatch(words[1]):
            row[words[0][:-1].lower()] = words[1]
        elif words[:1] == ["***"] or (len(words) == 2 and words[-1].isdigit()):
            version = words[1] if words[0] == "***" and len(words) == 3 else words[0]
            candidate = version == row["candidate"]
        elif candidate and not row["origin"] and len(words) >= 4 and words[0].isdigit():
            row["origin"] = _origin(words[1], words[2])
    return {
        "items": list(items.values()),
        "total": int(total),
        "offset": offset,
        "next_offset": offset + PAGE if offset + PAGE < int(total) else None,
    }


async def search(principal, resident_id, query, offset):
    async with base._storage() as session:
        resident, _ = await inventory.access(session, principal, resident_id)
    if not resident.floating_ip or resident.ssh_user != gpu_resident_ssh.management_account(resident.domain_id):
        raise inventory._error("not_ready", 409)
    if apt_formats.plain(query, 100) != query.strip():
        raise inventory._error("request_invalid", 422)
    pattern = re.sub(r"[\\.^$\[\]()|*+?{}]", lambda match: "\\" + match[0], query.strip()) or "."
    try:
        status, raw = await gpu_resident_ssh.run_output(
            resident,
            resident.floating_ip,
            shlex.join(("/bin/bash", "-c", SCRIPT, "afterglow", pattern, str(offset))),
            stdin="",
            limit=96 * 1024,
        )
        if status == 42:
            raise inventory._error("unsupported_os", 409)
        if status:
            raise ValueError("apt cache unavailable")
        return parse(raw, offset)
    except (gpu_resident_ssh.ManagementSshError, ValueError, TimeoutError):
        raise inventory._error("cache_search_failed", 503) from None
