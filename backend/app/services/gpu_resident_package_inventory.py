"""The package view of a resident: what the last ``apt-get update`` showed, for managers and for people with a booking.

The guest sends plain apt output and files; ``read`` turns them into rows with limits, because the guest is not trusted.
``view`` decides who may see what:

* managers of the domain see everything,
* a person with a booking that is active or still to come sees installed and available packages, updates and
  repositories. Not shown to them: who worked on the instance, logs, other bookings and requests, file and key paths, and
  the address of a repository that needs a login or is not on the internet.
"""

import base64
import binascii
import ipaddress
import re
import zlib
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlalchemy import select

from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_package_request import GpuResidentPackageInventory as Inventory
from app.models.gpu_resident_package import GpuResidentPackageOperation as Operation
from app.services import (
    apt_formats,
    apt_repository_analysis,
    domain_scope,
    gpu_resident,
    gpu_resident_capabilities,
    gpu_resident_package_guest,
)
from app.services import gpu_reservations as base

LIMITS = {
    "system": 512,
    "update": 128 * 1024,
    "installed": 4 * 1024 * 1024,
    "available": 8 * 1024 * 1024,
    "policy": 512 * 1024,
    "origins": 1024 * 1024,
    "planned": 512 * 1024,
    "held": 128 * 1024,
    "sources": 2 * 1024 * 1024,
}
PAGE = 100
MAX_SOURCES = 200
# Booking states in which a person has, or is going to have, the instance.
CURRENT = (*base._EDITABLE, "active")
_ROW = re.compile(r"([a-z0-9][a-z0-9+.-]{1,99}(?::[a-z0-9-]{2,20})?) ([A-Za-z0-9.+~:-]{1,200})")


def _error(code: str, status: int) -> HTTPException:
    return HTTPException(status, "gpu_resident_packages_" + code)


# --- reading what the guest sent --------------------------------------------------


def _section(raw: dict, name: str) -> str:
    try:
        data = base64.b64decode(raw.get(name, ""), validate=True)
        return apt_formats.expand(data, ".gz", LIMITS[name] + 1024).decode("utf-8", "replace") if data else ""
    except (binascii.Error, apt_formats.Invalid):
        return ""


def _rows(text: str) -> list[tuple[str, str]]:
    # The guest cuts a list that is too long, so the last line can be incomplete.
    text = text[: text.rfind("\n") + 1]
    return [match.groups() for line in text.splitlines() if (match := _ROW.fullmatch(line))]


def _decoded(value: str) -> bytes:
    try:
        return base64.b64decode(value, validate=True)
    except binascii.Error:
        return b""


def _public(uri: str) -> bool:
    host = urlsplit(uri).hostname or ""
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return "." in host and not host.endswith(
            (".local", ".internal", ".lan", ".home", ".intranet", ".corp", ".test")
        )


def _key_facts(data: bytes) -> list[dict]:
    try:
        return [
            {"fingerprint": key["fingerprint"], "user_ids": key["user_ids"][:2]}
            for key in apt_formats.keys(apt_formats.dearmor(data))
        ]
    except apt_formats.Invalid:
        return []


def _priorities(text: str) -> dict[tuple[str, str], int]:
    """(address, suite) -> priority, from ``apt-cache policy``."""
    found = {}
    for line in text.splitlines():
        words = line.split()
        if len(words) >= 3 and re.fullmatch(r"-?\d{1,5}", words[0]) and ":/" in words[1]:
            suite = words[2].partition("/")[0] if words[2] != "Packages" else "/"
            found[(apt_formats.without_login(words[1])[0].rstrip("/"), suite)] = int(words[0])
    return found


def _sources(text: str, results: dict, priorities: dict) -> list[dict]:
    files: list[tuple[str, str]] = []
    keyrings: dict[str, bytes] = {}
    managed: dict[str, dict] = {}
    for line in text.splitlines():
        match line.split(" "):
            case ["file", path, content]:
                files.append((_decoded(path).decode("utf-8", "replace"), _decoded(content).decode("utf-8", "replace")))
            case ["key", path, content]:
                keyrings[_decoded(path).decode("utf-8", "replace")] = _decoded(content)
            case ["record", ("0" | "1") as intact, content]:
                fields = dict(
                    line.partition(" ")[::2] for line in _decoded(content).decode("ascii", "replace").splitlines()
                )
                name = fields.get("name", "")
                if re.fullmatch(gpu_resident_package_guest.SOURCE_NAME, name):
                    managed[f"/etc/apt/sources.list.d/afterglow-{name}.sources"] = {
                        "name": name,
                        "intact": intact == "1",
                        "added_at": apt_formats.plain(fields.get("added", ""), 30),
                        **(
                            {"template_id": name[4:], "template_version": int(fields["template_version"])}
                            if name.startswith("tpl-")
                            and re.fullmatch(
                                gpu_resident_package_guest.TEMPLATE_VERSION, fields.get("template_version", "")
                            )
                            else {}
                        ),
                    }
    everywhere = [
        fact for path, data in keyrings.items() if path.startswith("/etc/apt/trusted") for fact in _key_facts(data)
    ]
    found = []
    for path, content in files:
        for entry in apt_formats.sources(path, content):
            owned = managed.get(path)
            if entry.get("unreadable"):
                found.append(
                    {"path": apt_formats.plain(path), "unreadable": True, "uri": "", "suites": [], "enabled": True}
                )
                continue
            if entry["types"] == ["deb-src"]:
                continue
            signed_by = entry["signed_by"]
            if entry["embedded_key"]:
                keys = _key_facts(entry["embedded_key"].encode())
                key_file = "embedded"
            elif signed_by.startswith("/"):
                keys = _key_facts(keyrings.get(signed_by, b""))
                key_file = apt_formats.plain(signed_by)
            elif signed_by:
                keys = [
                    {"fingerprint": item.rstrip("!").upper()[:64], "user_ids": []}
                    for item in re.split(r"[ ,]+", signed_by)
                ][:20]
                key_file = None
            else:
                keys, key_file = everywhere, "trusted"
            for uri in entry["uris"]:
                address, login = apt_formats.without_login(uri)
                plain = apt_formats.plain(address, 500)
                suites = []
                for suite in entry["suites"][:20]:
                    place = (address.rstrip("/"), suite.rstrip("/") or "/")
                    suites.append(
                        {
                            "name": apt_formats.plain(suite, 100),
                            # Not fetched at all: switched off, or no line in the output.
                            "result": results.get(place) if entry["enabled"] else None,
                            "priority": priorities.get(place) if entry["enabled"] else None,
                        }
                    )
                host = urlsplit(address).hostname or ""
                found.append(
                    {
                        "path": apt_formats.plain(path),
                        "format": entry["format"],
                        "uri": plain,
                        "vendor": apt_repository_analysis.KNOWN["archives"].get(host.removeprefix("kr.")),
                        "login": login,
                        "public": not login and _public(address),
                        "encrypted": address.startswith("https://"),
                        "suites": suites,
                        "parts": [apt_formats.plain(item, 60) for item in entry["components"][:20]],
                        "architectures": [apt_formats.plain(item, 30) for item in entry["architectures"][:20]],
                        "enabled": entry["enabled"],
                        "trusted": entry["trusted"],
                        "key_file": key_file,
                        "keys": keys[:20],
                        "managed": owned,
                    }
                )
                if len(found) >= MAX_SOURCES:
                    return found
    return found


def origins(text: str) -> dict[tuple[str, str], str]:
    """(package, version) -> "host suite/component" for the list of changes."""
    found = {}
    for key, (uri, place) in apt_formats.madison(text).items():
        host = (urlsplit(uri).hostname or "") if "://" in uri else "local"
        found[key] = apt_formats.plain(f"{host if _public(uri) or host == 'local' else 'private'} {place}", 150)
    return found


def with_origins(rows: list[dict], text: str) -> None:
    known = origins(text)
    for row in rows:
        row["origin"] = known.get((row["name"].partition(":")[0], row["new"]))


def read(raw: dict, report: dict) -> dict:
    """The values of an ``Inventory`` row. Also adds the origin of every change to the report."""
    text = {name: _section(raw, name) for name in LIMITS}
    with_origins(report.get("pending", []), text["origins"])
    with_origins(report.get("plan", []), text["planned"])
    words = text["system"].split()
    architecture, codename = (
        words if len(words) == 2 and all(re.fullmatch(r"[a-z0-9-]{1,20}", x) for x in words) else ("", "")
    )
    installed, available = _rows(text["installed"]), _rows(text["available"])
    results = apt_formats.update_results(text["update"])
    held = [line for line in text["held"].splitlines() if gpu_resident_package_guest.valid_name(line)]
    return {
        "data": {
            "architecture": architecture,
            "codename": codename if codename != "-" else "",
            "installed_total": len(installed),
            "available_total": len(available),
            "sources": _sources(text["sources"], results, _priorities(text["policy"])),
            "held": held[:1000],
            "messages": [
                apt_formats.plain(apt_formats.without_login(line)[0], 400)
                for line in text["update"].splitlines()
                if line.startswith(("W: ", "E: "))
            ][:20],
        },
        "installed": zlib.compress("\n".join(" ".join(row) for row in installed).encode(), 6),
        "available": zlib.compress("\n".join(" ".join(row) for row in available).encode(), 6),
    }


def rows(blob: bytes) -> dict[str, str]:
    """name -> version. Written by ``read``, so it has been checked."""
    text = zlib.decompress(blob).decode()
    return dict(line.split(" ", 1) for line in text.splitlines()) if text else {}


async def store(session, resident_id: str, domain_id: str, operation_id: str, at: datetime, values: dict) -> None:
    row = await session.get(Inventory, resident_id, with_for_update=True)
    if row is None:
        row = Inventory(resident_id=resident_id, domain_id=domain_id)
        session.add(row)
    row.operation_id, row.refreshed_at = operation_id, at
    row.data, row.installed, row.available = values["data"], values["installed"], values["available"]


# --- who may look -------------------------------------------------------------------


async def own_booking(session, domain: str, user: str, resident_id: str, now) -> GpuReservation | None:
    """The person's booking on this instance that is active or comes next."""
    return await session.scalar(
        select(GpuReservation)
        .where(
            GpuReservation.domain_id == domain,
            GpuReservation.user_id == user,
            GpuReservation.resident_id == resident_id,
            GpuReservation.mode == "resident",
            GpuReservation.status.in_(CURRENT),
            GpuReservation.ends_at > now,
        )
        .order_by(GpuReservation.starts_at, GpuReservation.reservation_id)
        .limit(1)
    )


async def access(session, principal, resident_id: str) -> tuple[GpuResidentInstance, bool]:
    """(instance, whether the caller manages its domain). Everybody else learns only that there is nothing."""
    _, domain, user = gpu_resident._scope(principal)
    resident = await session.get(GpuResidentInstance, resident_id)
    if resident is None or resident.domain_id != domain or resident.status == "removing":
        raise _error("not_found", 404)
    if await domain_scope.principal_is_domain_manager(principal):
        return resident, True
    if await own_booking(session, domain, user, resident_id, base._db_time(base._clock())) is None:
        raise _error("not_found", 404)
    return resident, False


def _for_user(source: dict) -> dict | None:
    if source.get("unreadable") or not source["enabled"]:
        return None
    if not source["public"]:
        return {"private": True, "suites": [{"name": "", "result": item["result"]} for item in source["suites"][:1]]}
    kept = ("uri", "vendor", "suites", "parts", "architectures", "encrypted")
    return {
        **{key: source[key] for key in kept},
        "keys": [{"fingerprint": key["fingerprint"], "user_ids": key["user_ids"]} for key in source["keys"]],
        "managed": bool(source["managed"]),
    }


def statement(report: dict, sources: list[dict]) -> str:
    """One word for "are updates needed?". ``unknown`` when a repository did not answer and nothing else was found."""
    totals = report.get("totals", {})
    if totals.get("security"):
        return "security"
    if totals.get("pending", 0) > totals.get("held", 0):
        return "updates"
    if any(item["result"] == "failed" for source in sources for item in source.get("suites", [])):
        return "unknown"
    return "held" if totals.get("held") else "current"


def _official(row: Inventory, os: dict) -> list[dict]:
    if not os or not row.data["codename"]:
        return []
    target = apt_repository_analysis.Target(os["id"], os["version"], row.data["codename"], row.data["architecture"])
    return [
        {key: item[key] for key in ("id", "title", "owner", "uri", "docs")}
        for item in apt_repository_analysis.known_sources(target)
    ]


async def view(principal, resident_id: str) -> dict:
    async with base._storage() as session:
        resident, manager = await access(session, principal, resident_id)
        row = await session.get(Inventory, resident_id)
        latest = await session.scalar(
            select(Operation)
            .where(Operation.resident_id == resident_id, Operation.outcome.is_not(None), Operation.report.is_not(None))
            .order_by(Operation.created_at.desc(), Operation.id.desc())
            .limit(1)
        )
    report = latest.report if latest else {}
    os = report.get("os") or {}
    supported = gpu_resident_capabilities.capabilities(resident)["packages"] and (
        not os or os["id"] in {"ubuntu", "debian"}
    )
    result = {
        "resident_id": resident.resident_id,
        "name": resident.name,
        "manager": manager,
        "supported": supported,
        "os": os or None,
        "kernel": report.get("kernel"),
        "reboot_required": report.get("reboot_required"),
        "checked": row is not None,
    }
    if row is None:
        return result
    sources = row.data["sources"]
    shown = sources if manager else [item for item in map(_for_user, sources) if item]
    pending = report.get("pending", [])
    return {
        **result,
        "updated_at": base._iso(row.refreshed_at),
        # The page says "old" when nobody has asked the repositories for a week.
        "outdated": base._db_time(base._clock()) - row.refreshed_at > timedelta(days=7),
        "statement": statement(report, sources),
        "totals": {key: report.get("totals", {}).get(key, 0) for key in ("pending", "security", "held")},
        "installed_total": row.data["installed_total"],
        "available_total": row.data["available_total"],
        "codename": row.data["codename"],
        "architecture": row.data["architecture"],
        "upgradable": pending,
        "held": row.data["held"],
        "sources": shown,
        "known_sources": _official(row, os),
        "messages": row.data["messages"] if manager else [],
    }


async def search(principal, resident_id: str, which: str, query: str, offset: int) -> dict:
    """One page of the installed or available packages whose name contains every word of ``query``."""
    async with base._storage() as session:
        await access(session, principal, resident_id)
        row = await session.get(Inventory, resident_id)
        latest = await session.scalar(
            select(Operation.report)
            .where(Operation.resident_id == resident_id, Operation.outcome.is_not(None), Operation.report.is_not(None))
            .order_by(Operation.created_at.desc(), Operation.id.desc())
            .limit(1)
        )
    if row is None:
        return {"items": [], "total": 0, "offset": 0}
    installed = rows(row.installed)
    newer = {item["name"]: item["new"] for item in (latest or {}).get("pending", [])}
    held = set(row.data["held"])
    names = rows(row.available) if which == "available" else installed
    words = query.lower().split()
    found = [name for name in names if all(word in name for word in words)]
    exact = query.strip().lower()
    found.sort(key=lambda name: (name != exact, not name.startswith(exact), name) if exact else name)
    return {
        "items": [
            {
                "name": name,
                "version": names[name],
                "installed": installed.get(name),
                "update": newer.get(name),
                "held": name in held,
            }
            for name in found[offset : offset + PAGE]
        ],
        "total": len(found),
        "offset": offset,
    }
