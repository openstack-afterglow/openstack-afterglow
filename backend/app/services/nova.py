from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from copy import copy
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING
from urllib.parse import quote

from fastapi import HTTPException
from openstack.proxy import Proxy
from openstack.resource import Resource

if TYPE_CHECKING:
    import openstack

from app.models.compute import FlavorInfo, InstanceInfo, InstanceStatus, IpAddress
from app.services.flavor_presentation import canonical_cpu_display_name
from app.services.image_refs import image_reference_fields
from app.services.managed_address import MANAGEMENT_ADDRESS_KEY, user_addresses
from app.services.ssh_access import GITHUB_LOGIN_METADATA_KEY, SSH_ACCESS_MODE_METADATA_KEY

_logger = logging.getLogger(__name__)


def _validated_flavor_specs(specs) -> dict[str, str]:
    if not isinstance(specs, dict) or any(
        not isinstance(key, str) or not isinstance(value, str) for key, value in specs.items()
    ):
        raise HTTPException(503, "Native flavor extra specs are invalid")
    return dict(specs)


def native_flavor_extra_specs(compute, flavor_id: str) -> dict[str, str]:
    """Require the native envelope; SDK defaults cannot prove an empty catalog."""
    response = compute.get(
        f"/flavors/{quote(str(flavor_id), safe='')}/os-extra_specs",
        redirect=False,
        allow_reauth=False,
        connect_retries=0,
        status_code_retries=0,
    )
    if type(response.status_code) is not int or not 200 <= response.status_code < 300:
        raise HTTPException(503, "Native flavor extra specs are unavailable")
    try:
        payload = response.json()
    except (ValueError, TypeError) as exc:
        raise HTTPException(503, "Native flavor extra specs are invalid") from exc
    if not isinstance(payload, dict) or "extra_specs" not in payload:
        raise HTTPException(503, "Native flavor extra specs are missing")
    links = payload.get("links")
    if (
        payload.get("truncated")
        or payload.get("limited")
        or payload.get("extra_specs_links")
        or (links is not None and (not isinstance(links, dict) or links.get("next")))
    ):
        raise HTTPException(503, "Native flavor extra specs are incomplete")
    return _validated_flavor_specs(payload["extra_specs"])


def flavor_extra_specs(compute, flavor) -> dict[str, str]:
    """Use explicit native fields, never a descriptor's absent-field default."""
    if isinstance(flavor, Resource):
        fields = flavor._body.attributes
    elif isinstance(flavor, Mapping):
        fields = flavor
    else:
        fields = vars(flavor)
    if "extra_specs" in fields:
        return _validated_flavor_specs(fields["extra_specs"])
    identity = flavor.get("id") if isinstance(flavor, Mapping) else flavor.id
    return native_flavor_extra_specs(compute, identity)


def _requires_flavor_access_check(conn) -> bool:
    native_admin = getattr(conn, "_afterglow_compute_admin", None)
    return native_admin if type(native_admin) is bool else getattr(conn, "_afterglow_is_system_admin", False) is True


def _project_grants(conn, flavor_ids: list[str], project_id: str) -> dict[str, bool]:
    """Fresh native ACL answer for exactly these private flavors (one `os-flavor-access` read each)."""

    def allowed(flavor_id):
        access = conn.compute.get_flavor_access(flavor_id)
        return flavor_id, any((entry.get("tenant_id") or entry.get("project_id")) == project_id for entry in access)

    # One authenticated operation owns this connection and drains all workers
    # before it returns. Never cache these authorization decisions: a revoked
    # grant must not stay admissible. Callers bound the cost by asking only for
    # the flavors they actually decide on (see find_project_flavor).
    with ThreadPoolExecutor(max_workers=min(8, len(flavor_ids)) or 1) as workers:
        return dict(workers.map(allowed, flavor_ids))


def _project_visible_flavors(conn, flavors, project_id):
    rows = list(flavors)
    if project_id is None or not _requires_flavor_access_check(conn):
        return rows
    private = [str(flavor.id) for flavor in rows if getattr(flavor, "is_public", None) is not True]
    grants = _project_grants(conn, private, project_id)
    return [flavor for flavor in rows if getattr(flavor, "is_public", None) is True or grants[str(flavor.id)]]


_ROW_PUBLIC = "os-flavor-access:is_public"


def _project_visible_rows(conn, rows: list[dict], project_id) -> list[dict] | None:
    """Plain Nova rows the project may use, or None when a row cannot drive an ACL decision.

    The same rule as _project_visible_flavors on the native listing: public rows pass, every other row
    needs a fresh grant. A row without an explicit boolean marker returns None so the SDK path decides,
    rather than guessing a default for an admission decision.
    """
    if project_id is None or not _requires_flavor_access_check(conn):
        return rows
    if any(type(row.get(_ROW_PUBLIC)) is not bool for row in rows):
        return None
    grants = _project_grants(conn, [row["id"] for row in rows if row[_ROW_PUBLIC] is not True], project_id)
    return [row for row in rows if row[_ROW_PUBLIC] is True or grants[row["id"]]]


# First compute microversion whose flavor listing carries `extra_specs` (the SDK's Flavor maximum).
_FLAVOR_LIST_MICROVERSION = "2.61"


def _native_flavor_rows(conn) -> list[dict] | None:
    """Nova's flavor listing as plain dicts, or None unless it is a clean 200 listing.

    The SDK builds a Resource per flavor: ~1.5 ms of pure-Python, GIL-held work each, so one listing of
    ~300 flavors cost ~450 ms of CPU and stalled every other request on the worker. The same
    listing as JSON costs ~10 ms. Any irregularity returns None and the caller uses the SDK path.
    """
    try:
        response = conn.compute.get(
            "/flavors/detail", params={"is_public": "None"}, microversion=_FLAVOR_LIST_MICROVERSION
        )
        if type(response.status_code) is not int or response.status_code != 200:
            return None
        body = response.json()
        rows = body.get("flavors")
        links = body.get("flavors_links") or []
    except Exception:
        return None
    # Nova truncates a listing at its max_limit and says so with a "next" link; the SDK follows it,
    # a single GET would silently drop every flavor past the first page.
    if not isinstance(links, list) or any(not isinstance(link, dict) or link.get("rel") == "next" for link in links):
        return None
    if not isinstance(rows, list) or not all(isinstance(row, dict) and isinstance(row.get("id"), str) for row in rows):
        return None
    return rows


def project_flavor_visibility(conn: openstack.connection.Connection) -> dict[str, bool]:
    """Read current native visibility; an administrator's catalog is not target access."""
    rows = _native_flavor_rows(conn)
    if rows is not None:
        visible = _project_visible_rows(conn, rows, conn._afterglow_project_id)
        if visible is not None:
            return {str(row["id"]): row.get(_ROW_PUBLIC, True) is True for row in visible}
    rows = _project_visible_flavors(conn, conn.compute.flavors(is_public=None), conn._afterglow_project_id)
    return {str(flavor.id): getattr(flavor, "is_public", None) is True for flavor in rows}


def list_flavors(conn: openstack.connection.Connection) -> list[FlavorInfo]:
    """Project-visible choices; native administrator catalogs require explicit target ACLs.

    For an access-checked connection this reads one ACL per private flavor. Use find_project_flavor when
    only one flavor is admitted, and list_catalog_flavors when only resolving flavors servers already use.
    """
    return _list_flavors(conn, project_id=conn._afterglow_project_id)


def find_project_flavor(
    conn: openstack.connection.Connection, flavor_id: str, *, project_id: str | None = None
) -> FlavorInfo | None:
    """The one project-visible flavor `flavor_id`, or None: the same admission answer as list_flavors.

    An access-checked connection reads the native ACL of this flavor only, fresh, instead of every private
    flavor's ACL (224 reads per admin create before).
    """
    target = conn._afterglow_project_id if project_id is None else project_id
    return next(iter(_list_flavors(conn, project_id=target, flavor_ids={str(flavor_id)})), None)


def first_project_visible_flavor(conn, flavors: list[FlavorInfo], project_id: str | None) -> FlavorInfo | None:
    """The first of `flavors` (catalog rows, in preference order) the project may use, or None.

    Public flavors need no ACL; each private one is checked fresh, one at a time, until the first grant, so
    a suggestion costs at most one ACL read per private flavor ranked ahead of it.
    """
    for flavor in flavors:
        if project_id is None or not _requires_flavor_access_check(conn) or flavor.is_public is True:
            return flavor
        if _project_grants(conn, [str(flavor.id)], project_id)[str(flavor.id)]:
            return flavor
    return None


def list_catalog_flavors(conn: openstack.connection.Connection) -> list[FlavorInfo]:
    """Operator inventory and name/spec resolution only; never use this global catalog for project admission.

    Resolving the flavor an already-visible server runs on is not an admission decision, so it needs no
    ACL read: one native listing, whatever the connection.
    """
    return _list_flavors(conn, project_id=None)


def _flavor_info(compute, flavor, *, raw: bool) -> FlavorInfo:
    extra = flavor_extra_specs(compute, flavor)  # First: a metadata failure must precede any field read.
    if raw:  # A plain Nova row; SDK Resources are dict subclasses and keep their attribute access.
        fields = (flavor["id"], flavor["name"], flavor["vcpus"], flavor["ram"], flavor["disk"])
        is_public = flavor.get("os-flavor-access:is_public", True)  # The SDK Flavor resource defaults to True.
    else:
        fields = (flavor.id, flavor.name, flavor.vcpus, flavor.ram, flavor.disk)
        is_public = getattr(flavor, "is_public", True)
    flavor_id, name, vcpus, ram, disk = fields
    return FlavorInfo(
        id=flavor_id,
        name=name,
        display_name=canonical_cpu_display_name(name, vcpus, ram, extra),
        vcpus=vcpus,
        ram=ram,
        disk=disk,
        is_public=is_public,
        extra_specs=extra,
    )


def _list_flavors(
    conn: openstack.connection.Connection, *, project_id: str | None, flavor_ids: set[str] | None = None
) -> list[FlavorInfo]:
    """One native listing (extra_specs included at 2.61); private rows need a fresh ACL on checked conns.

    ``flavor_ids`` narrows the answer before any ACL or extra-spec read, so a single-flavor admission
    reads one ACL instead of one per private flavor.
    """
    flavors = []
    rows = _native_flavor_rows(conn)
    if rows is not None:
        if flavor_ids is not None:
            rows = [row for row in rows if row["id"] in flavor_ids]
        # Same admission rule as _project_visible_flavors: only an access-checked conn needs per-flavor grants.
        visible = _project_visible_rows(conn, rows, project_id)
        if visible is not None:
            try:
                return sorted(
                    (_flavor_info(conn.compute, row, raw=True) for row in visible), key=lambda x: (x.vcpus, x.ram)
                )
            except (KeyError, TypeError):
                pass  # An incomplete row is not trusted; the SDK path decides.
    candidates = conn.compute.flavors(is_public=None)
    if flavor_ids is not None:
        candidates = [flavor for flavor in candidates if str(flavor.id) in flavor_ids]
    for f in _project_visible_flavors(conn, candidates, project_id):
        flavors.append(_flavor_info(conn.compute, f, raw=False))
    return sorted(flavors, key=lambda x: (x.vcpus, x.ram))


def list_servers(conn: openstack.connection.Connection) -> list[InstanceInfo]:
    servers = []
    for s in conn.compute.servers(details=True):
        servers.append(_server_to_info(s))
    return servers


def get_server(conn: openstack.connection.Connection, server_id: str) -> InstanceInfo:
    s = conn.compute.get_server(server_id)
    return _server_to_info(s)


def rename_server(conn: openstack.connection.Connection, server_id: str, name: str) -> InstanceInfo:
    """Update Nova's display name only; guest hostname and power state are unchanged."""
    conn.compute.update_server(server_id, name=name)
    server = get_server(conn, server_id)
    if server.id != server_id or server.name != name:
        raise RuntimeError("Nova did not confirm the requested instance name")
    return server


def submit_server(compute, **body):
    """A durable GPU admission is valid for only one native submission."""
    from app.services.gpu_admission import DIRECT, SERVER_MARKERS

    if SERVER_MARKERS[DIRECT] in (body.get("metadata") or {}) and isinstance(compute, Proxy):
        compute = copy(compute)
        compute.request = partial(
            compute.request, connect_retries=0, status_code_retries=0, allow_reauth=False, redirect=False
        )
    return compute.create_server(**body)


def create_server(
    conn: openstack.connection.Connection,
    name: str,
    flavor_id: str,
    network_id: str,
    boot_volume_id: str,
    userdata: str | None = None,
    key_name: str | None = None,
    admin_pass: str | None = None,
    availability_zone: str | None = None,
    metadata: dict | None = None,
    delete_boot_volume_on_termination: bool = False,
    security_groups: list[str] | None = None,
    config_drive: bool = False,
) -> InstanceInfo:
    body = {
        "name": name,
        "flavorRef": flavor_id,
        "block_device_mapping_v2": [
            {
                "boot_index": 0,
                "uuid": boot_volume_id,
                "source_type": "volume",
                "destination_type": "volume",
                "delete_on_termination": delete_boot_volume_on_termination,
            }
        ],
    }
    if config_drive:
        body["config_drive"] = True
    if userdata:
        body["user_data"] = userdata
    # network_id가 있으면 지정, 없으면 자동 할당
    if network_id:
        body["networks"] = [{"uuid": network_id}]
    if key_name:
        body["key_name"] = key_name
    if admin_pass:
        body["adminPass"] = admin_pass
    if availability_zone:
        body["availability_zone"] = availability_zone
    if metadata:
        body["metadata"] = metadata
    if security_groups:
        body["security_groups"] = [{"name": sg} for sg in security_groups]

    s = submit_server(conn.compute, **body)
    s = conn.compute.wait_for_server(s, status="ACTIVE", wait=600)
    return _server_to_info(s)


def get_console_output(conn: openstack.connection.Connection, server_id: str, length: int | None = 100) -> str:
    """서버 serial console 출력을 반환한다. length가 None 또는 0이면 전체 출력.

    Nova는 length=0을 0줄로 해석하므로 length=0 요청은 파라미터 생략으로 변환한다.
    """
    kwargs: dict = {} if not length else {"length": length}
    output = conn.compute.get_server_console_output(server_id, **kwargs)
    return output.get("output", "")


def list_volume_attachments(conn: openstack.connection.Connection, server_id: str) -> list[dict]:
    return [
        {
            "id": a.id,
            "volume_id": a.volume_id,
            "device": a.device,
            "server_id": a.server_id,
            "delete_on_termination": getattr(a, "delete_on_termination", None),
        }
        for a in conn.compute.volume_attachments(server_id)
    ]


def update_volume_attachment_delete_flag(
    conn: openstack.connection.Connection,
    server_id: str,
    volume_id: str,
    delete_on_termination: bool,
) -> None:
    """Nova microversion 2.85: 기존 attachment의 delete_on_termination 변경."""
    endpoint = conn.compute.get_endpoint()
    resp = conn.session.put(
        f"{endpoint}/servers/{server_id}/os-volume_attachments/{volume_id}",
        headers={"OpenStack-API-Version": "compute 2.85"},
        json={
            "volumeAttachment": {
                "volumeId": volume_id,
                "delete_on_termination": delete_on_termination,
            }
        },
    )
    resp.raise_for_status()


def attach_volume(conn: openstack.connection.Connection, server_id: str, volume_id: str) -> dict:
    a = conn.compute.create_volume_attachment(server_id, volume_id=volume_id)
    return {"id": a.id, "volume_id": a.volume_id, "device": a.device}


def detach_volume(conn: openstack.connection.Connection, server_id: str, volume_id: str) -> None:
    conn.compute.delete_volume_attachment(volume_id, server_id)


def attach_interface(conn: openstack.connection.Connection, server_id: str, net_id: str) -> dict:
    iface = conn.compute.create_server_interface(server_id, net_id=net_id)
    return {
        "port_id": iface.port_id,
        "net_id": iface.net_id,
        "fixed_ips": iface.fixed_ips or [],
    }


def detach_interface(conn: openstack.connection.Connection, server_id: str, port_id: str) -> None:
    conn.compute.delete_server_interface(port_id, server=server_id)


def get_project_limits(conn: openstack.connection.Connection) -> dict:
    """프로젝트의 Nova 리소스 사용량/한도 조회."""
    limits = conn.compute.get_limits()
    a = limits.absolute
    return {
        "instances_used": getattr(a, "total_instances_used", 0),
        "instances_limit": getattr(a, "max_total_instances", -1),
        "vcpus_used": getattr(a, "total_cores_used", 0),
        "vcpus_limit": getattr(a, "max_total_cores", -1),
        "ram_used_mb": getattr(a, "total_ram_used", 0),
        "ram_limit_mb": getattr(a, "max_total_ram_size", -1),
    }


_NOVA_QUOTA_KEYS = ("instances", "cores", "ram", "key_pairs", "server_groups")


def get_project_quota(
    conn: openstack.connection.Connection, project_id: str, *, strict: bool = False, include_native: bool = False
) -> dict:
    """프로젝트의 상세 Nova 할당량 (usage 포함).

    ``strict`` is reserved for dashboard overview callers.  It rejects
    malformed usage-bearing raw quota data before legacy sentinel
    normalization, while default callers retain the historic REST-to-limits
    fallback behavior and complete wire shape.

    ``include_native`` returns a composite ``compute`` / ``native_compute``
    projection from the same reads. Legacy sentinels remain in ``compute``;
    only observed, valid usage pairs enter ``native_compute``.
    """

    def _normalize(q) -> dict:
        if isinstance(q, dict):
            return {"limit": int(q.get("limit", -1)), "in_use": int(q.get("in_use", 0))}
        if isinstance(q, int):
            return {"limit": q, "in_use": 0}
        return {"limit": -1, "in_use": 0}

    def _strict_entry(q, key: str) -> dict:
        if not isinstance(q, dict) or "limit" not in q or "in_use" not in q:
            raise ValueError(f"Nova quota usage is missing for {key}")
        limit, in_use = q["limit"], q["in_use"]
        if (
            not isinstance(limit, (int, float))
            or isinstance(limit, bool)
            or not isinstance(in_use, (int, float))
            or isinstance(in_use, bool)
        ):
            raise ValueError(f"Nova quota data is malformed for {key}")
        reserved = q.get("reserved", 0)
        if type(reserved) is not int or reserved < 0:
            raise ValueError(f"Nova quota reservations are malformed for {key}")
        return {"limit": limit, "in_use": in_use, **({"reserved": reserved} if "reserved" in q else {})}

    def _strict_limits_entry(limits, limit_attr: str, used_attr: str, key: str) -> dict:
        limit = getattr(limits, limit_attr, None)
        in_use = getattr(limits, used_attr, None)
        if limit is None or in_use is None:
            raise ValueError(f"Nova limits usage is missing for {key}")
        return _strict_entry({"limit": limit, "in_use": in_use}, key)

    def _projection(legacy: dict, entry, *, available: bool = True) -> dict:
        if not include_native:
            return legacy
        native = {} if available else None
        if native is not None:
            for key in ("instances", "cores", "ram"):
                try:
                    pair = entry(key)
                    if type(pair["limit"]) is not int or pair["limit"] < -1:
                        raise ValueError("Invalid native quota limit")
                    if type(pair["in_use"]) is not int or pair["in_use"] < 0:
                        raise ValueError("Invalid native quota usage")
                    native[key] = pair
                except ValueError:
                    continue
        return {"compute": legacy, "native_compute": native}

    try:
        compute_endpoint = conn.compute.get_endpoint()
        resp = conn.session.get(f"{compute_endpoint}/os-quota-sets/{project_id}/detail")
        if strict:
            resp.raise_for_status()
        payload = resp.json()
        if not isinstance(payload, dict):
            raise ValueError("Nova quota payload is malformed")
        qs = payload.get("quota_set", {})
        if not isinstance(qs, dict):
            raise ValueError("Nova quota_set is malformed")
        if strict:
            return {key: _strict_entry(qs.get(key), key) for key in ("instances", "cores", "ram")}
        legacy = {k: _normalize(qs.get(k)) for k in _NOVA_QUOTA_KEYS}
        native_available = True
        if include_native:
            try:
                resp.raise_for_status()
            except Exception:
                native_available = False
        return _projection(legacy, lambda key: _strict_entry(qs.get(key), key), available=native_available)
    except Exception as exc:
        # A successful but incomplete/malformed detailed response is never
        # converted into a fake zero for strict overview callers.  Legacy
        # callers retain the established limits fallback; strict transport
        # failures may use that usage-bearing fallback too.
        if strict and isinstance(exc, ValueError):
            raise
        authenticated_project = getattr(conn, "_afterglow_authenticated_project_id", None)
        if strict and isinstance(authenticated_project, str) and authenticated_project != project_id:
            raise ValueError("Nova target project usage is unavailable") from exc
        _logger.warning("Nova quota_set 조회 실패 — limits API로 fallback", exc_info=True)
        limits = conn.compute.get_limits()
        absolute = limits.absolute
        if strict:
            return {
                "instances": _strict_limits_entry(absolute, "max_total_instances", "total_instances_used", "instances"),
                "cores": _strict_limits_entry(absolute, "max_total_cores", "total_cores_used", "cores"),
                "ram": _strict_limits_entry(absolute, "max_total_ram_size", "total_ram_used", "ram"),
            }
        legacy = {
            "instances": {
                "limit": getattr(absolute, "max_total_instances", -1),
                "in_use": getattr(absolute, "total_instances_used", 0),
            },
            "cores": {
                "limit": getattr(absolute, "max_total_cores", -1),
                "in_use": getattr(absolute, "total_cores_used", 0),
            },
            "ram": {
                "limit": getattr(absolute, "max_total_ram_size", -1),
                "in_use": getattr(absolute, "total_ram_used", 0),
            },
            "key_pairs": {"limit": getattr(absolute, "max_total_keypairs", -1), "in_use": 0},
            "server_groups": {"limit": getattr(absolute, "max_server_groups", -1), "in_use": 0},
        }
        attributes = {
            "instances": ("max_total_instances", "total_instances_used"),
            "cores": ("max_total_cores", "total_cores_used"),
            "ram": ("max_total_ram_size", "total_ram_used"),
        }
        return _projection(
            legacy,
            lambda key: _strict_limits_entry(absolute, *attributes[key], key),
            available=isinstance(authenticated_project, str) and authenticated_project == project_id,
        )


def parse_nova_timestamp(value: object) -> datetime | None:
    """Parse Nova's usage timestamp as an aware UTC datetime."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed


def get_project_usage(conn: openstack.connection.Connection, project_id: str, start: str, end: str) -> dict:
    """Nova simple-tenant-usage API로 기간별 사용량 조회."""

    def _field(s, key: str, default):
        return s.get(key, default) if isinstance(s, dict) else getattr(s, key, default)

    def _timestamp(value: object) -> str | None:
        parsed = parse_nova_timestamp(value)
        return parsed.isoformat() if parsed else None

    try:
        # openstacksdk get_usage는 datetime 객체를 기대함 (문자열 전달 시 AttributeError)
        start_dt = datetime.strptime(start, "%Y-%m-%d")
        end_dt = datetime.strptime(end, "%Y-%m-%d")
        usage = conn.compute.get_usage(project_id, start=start_dt, end=end_dt)
        server_usages = getattr(usage, "server_usages", []) or []
        return {
            "total_vcpus_usage": getattr(usage, "total_vcpus_usage", 0.0),
            "total_memory_mb_usage": getattr(usage, "total_memory_mb_usage", 0.0),
            "total_local_gb_usage": getattr(usage, "total_local_gb_usage", 0.0),
            "total_hours": getattr(usage, "total_hours", 0.0),
            "server_usages": [
                {
                    "name": _field(s, "name", ""),
                    "instance_id": _field(s, "instance_id", ""),
                    "flavor": str(_field(s, "flavor", "") or ""),
                    "vcpus": _field(s, "vcpus", 0),
                    "memory_mb": _field(s, "memory_mb", 0),
                    "local_gb": _field(s, "local_gb", 0),
                    "hours": _field(s, "hours", 0.0),
                    "state": _field(s, "state", ""),
                    "started_at": _timestamp(_field(s, "started_at", None)),
                    "ended_at": _timestamp(_field(s, "ended_at", None)),
                    "uptime": int(_field(s, "uptime", 0) or 0),
                }
                for s in server_usages
            ],
        }
    except Exception:
        _logger.warning("Nova get_usage 조회 실패", exc_info=True)
        return {
            "total_vcpus_usage": 0.0,
            "total_memory_mb_usage": 0.0,
            "total_local_gb_usage": 0.0,
            "total_hours": 0.0,
            "server_usages": [],
        }


def list_availability_zones(conn: openstack.connection.Connection) -> list[dict]:
    """사용 가능한 가용 영역 목록 조회."""
    return [
        {
            "name": az.name,
            "state": getattr(az, "state", {}).get("available", True)
            if isinstance(getattr(az, "state", {}), dict)
            else True,
        }
        for az in conn.compute.availability_zones()
        if getattr(az, "name", "") not in ("internal",)
    ]


def list_keypairs(conn: openstack.connection.Connection) -> list[dict]:
    return [
        {"name": kp.name, "fingerprint": kp.fingerprint, "type": getattr(kp, "type", "ssh")}
        for kp in conn.compute.keypairs()
    ]


def create_keypair(
    conn: openstack.connection.Connection,
    name: str,
    public_key: str | None = None,
    key_type: str = "ssh",
) -> dict:
    """키페어 생성. public_key가 없으면 Nova가 자동 생성하고 private_key를 반환."""
    body: dict = {"name": name, "type": key_type}
    if public_key:
        body["public_key"] = public_key
    kp = conn.compute.create_keypair(**body)
    return {
        "name": kp.name,
        "fingerprint": kp.fingerprint,
        "type": getattr(kp, "type", "ssh"),
        "public_key": getattr(kp, "public_key", None),
        "private_key": getattr(kp, "private_key", None),
    }


def delete_keypair(conn: openstack.connection.Connection, name: str) -> None:
    conn.compute.delete_keypair(name, ignore_missing=True)


def delete_server(conn: openstack.connection.Connection, server_id: str) -> None:
    try:
        conn.compute.delete_server(server_id, force=True)
    except Exception as e:
        # 이미 삭제됐거나 존재하지 않으면 무시 (404 ResourceNotFound, 409 Conflict)
        err_str = str(e).lower()
        if "404" in err_str or "not found" in err_str or "409" in err_str or "conflict" in err_str:
            _logger.debug("delete_server %s: already gone or conflict, ignoring", server_id)
            return
        raise


def union_cleanup_resources(metadata: Mapping) -> tuple[str | None, list[str], str | None]:
    strategy = metadata.get("union_strategy")
    shares = [share for share in metadata.get("union_share_ids", "").split(",") if share and share != "none"]
    upper = metadata.get("union_upper_volume_id")
    return strategy, shares, upper if upper not in {None, "", "none"} else None


def wait_server_deleted(conn: openstack.connection.Connection, server_id: str, timeout: int = 120) -> None:
    """서버가 완전히 사라질 때까지 폴링. 타임아웃 초과 시 TimeoutError 발생."""
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        srv = conn.compute.find_server(server_id, ignore_missing=True)
        if srv is None:
            return
        time.sleep(3)
    raise TimeoutError(f"서버 {server_id} 삭제 대기 타임아웃 ({timeout}s)")


def start_server(conn: openstack.connection.Connection, server_id: str) -> None:
    conn.compute.start_server(server_id)


def stop_server(conn: openstack.connection.Connection, server_id: str) -> None:
    conn.compute.stop_server(server_id)


def reboot_server(conn: openstack.connection.Connection, server_id: str, reboot_type: str = "SOFT") -> None:
    conn.compute.reboot_server(server_id, reboot_type)


def reset_server_state(conn: openstack.connection.Connection, server_id: str, state: str = "active") -> None:
    """인스턴스 상태를 강제로 변경한다 (Nova os-resetState action). 관리자 전용."""
    conn.compute.reset_server_state(server_id, state)


def shelve_server(conn: openstack.connection.Connection, server_id: str) -> None:
    conn.compute.shelve_server(server_id)


def unshelve_server(conn: openstack.connection.Connection, server_id: str) -> None:
    conn.compute.unshelve_server(server_id)


def get_console_url(conn: openstack.connection.Connection, server_id: str) -> str:
    s = conn.compute.get_server(server_id)
    result = conn.compute.create_console(s, console_type="novnc")
    return result.get("url", "")


def live_migrate_server(
    conn: openstack.connection.Connection, server_id: str, host: str | None = None, block_migration: str = "auto"
) -> None:
    """라이브 마이그레이션 (인스턴스 실행 중 이동)."""
    conn.compute.live_migrate_server(server_id, host=host, block_migration=block_migration)


def cold_migrate_server(conn: openstack.connection.Connection, server_id: str, host: str | None = None) -> None:
    """콜드 마이그레이션 (인스턴스 종료 후 이동).

    host가 지정된 경우 Nova microversion 2.56을 사용해 대상 호스트를 직접 지정한다.
    host가 None이면 Nova 스케줄러 자동 배치.
    """
    if host:
        endpoint = conn.compute.get_endpoint()
        response = conn.session.post(
            f"{endpoint}/servers/{server_id}/action",
            json={"migrate": {"host": host}},
            headers={"OpenStack-API-Version": "compute 2.56"},
        )
        response.raise_for_status()
    else:
        conn.compute.migrate_server(server_id)


def confirm_resize_server(conn: openstack.connection.Connection, server_id: str) -> None:
    """콜드 마이그레이션 후 리사이즈 확인."""
    conn.compute.confirm_server_resize(server_id)


def resize_server(conn: openstack.connection.Connection, server_id: str, flavor_id: str) -> None:
    """인스턴스 플레이버 변경 (cold resize). VERIFY_RESIZE 상태로 전이, confirm 필요."""
    conn.compute.resize_server(server_id, flavor_id)


def evacuate_server(
    conn: openstack.connection.Connection,
    server_id: str,
    host: str | None = None,
    on_shared_storage: bool = False,
) -> None:
    """호스트 장애 시 인스턴스를 다른 호스트로 강제 이주(evacuate).

    host를 지정하면 해당 호스트로, 생략하면 Nova 스케줄러가 자동 선택한다.
    on_shared_storage=True이면 디스크 복사 없이 공유 스토리지 경로로 처리한다.
    """
    endpoint = conn.compute.get_endpoint()
    body: dict = {"evacuate": {"onSharedStorage": on_shared_storage}}
    if host:
        body["evacuate"]["host"] = host
    conn.session.post(
        f"{endpoint}/servers/{server_id}/action",
        json=body,
    )


def revert_resize_server(conn: openstack.connection.Connection, server_id: str) -> None:
    """리사이즈 취소 — VERIFY_RESIZE 상태에서 이전 플레이버로 복귀."""
    conn.compute.revert_server_resize(server_id)


def change_server_password(
    conn: openstack.connection.Connection,
    server_id: str,
    new_password: str,
) -> None:
    """QEMU Guest Agent를 통해 게스트 OS의 관리자 패스워드 변경.
    이미지에 hw_qemu_guest_agent=yes + 게스트 내 QGA 데몬 실행 중이어야 동작.
    """
    conn.compute.change_server_password(server_id, new_password=new_password)


def get_server_image_meta(conn: openstack.connection.Connection, server_id: str) -> dict:
    """서버의 부트 이미지 메타데이터 조회.
    Returns: qga_enabled, os_admin_user, image_id, image_name, os_type.
    볼륨 부팅은 Nova 루트 장치 또는 유일한 Cinder bootable 볼륨의 메타데이터를 사용한다.
    """

    s = conn.compute.get_server(server_id)
    image_id = s.image.get("id") if isinstance(s.image, dict) else None

    if not image_id:
        # root_device_name은 관리자에게만 노출될 수 있다. 장치명으로 루트를 추측하지 않는다.
        try:
            root_device = getattr(s, "root_device_name", None)
            boot_volume = None
            for att in conn.compute.volume_attachments(server_id):
                if root_device and getattr(att, "device", None) != root_device:
                    continue
                volume = conn.block_storage.get_volume(att.volume_id)
                if not root_device and volume.is_bootable is not True:
                    continue
                if boot_volume is not None:
                    boot_volume = None
                    break
                boot_volume = volume
            meta = getattr(boot_volume, "volume_image_metadata", None)
            if isinstance(meta, dict) and meta:
                return {
                    "qga_enabled": str(meta.get("hw_qemu_guest_agent", "")).lower() in ("yes", "true", "1"),
                    "os_admin_user": meta.get("os_admin_user"),
                    "os_type": meta.get("os_type").strip().lower() or None
                    if isinstance(meta.get("os_type"), str)
                    else None,
                    "image_id": meta.get("image_id"),
                    "image_name": image_reference_fields(meta.get("image_name"))[0] or None,
                }
        except Exception:
            pass
        return {"qga_enabled": False, "os_admin_user": None, "image_id": None, "image_name": None, "os_type": None}

    try:
        img = conn.image.get_image(image_id)
        props = dict(img.properties or {})
        qga = props.get("hw_qemu_guest_agent") or getattr(img, "hw_qemu_guest_agent", None)
        admin_user = props.get("os_admin_user") or getattr(img, "os_admin_user", None)
        os_type = props.get("os_type") or getattr(img, "os_type", None)
        return {
            "qga_enabled": str(qga or "").lower() in ("yes", "true", "1"),
            "os_admin_user": admin_user,
            "os_type": os_type.strip().lower() or None if isinstance(os_type, str) else None,
            "image_id": image_id,
            "image_name": image_reference_fields(getattr(img, "name", None))[0] or None,
        }
    except Exception:
        _logger.warning("이미지 메타 조회 실패 server=%s image=%s", server_id, image_id, exc_info=True)
        return {"qga_enabled": False, "os_admin_user": None, "image_id": image_id, "image_name": None, "os_type": None}


def extract_cpu_model(h: dict) -> str | None:
    """하이퍼바이저 raw dict에서 CPU model 문자열을 추출한다.

    cpu_info가 JSON 문자열이면 파싱 후 'model' 키를 반환하고,
    dict이면 바로 'model' 키를 반환한다. 파싱 실패·필드 없으면 None.
    """
    ci = h.get("cpu_info") or {}
    if isinstance(ci, str):
        try:
            ci = json.loads(ci)
        except Exception:
            return None
    return ci.get("model") if isinstance(ci, dict) else None


def list_compute_hosts(
    conn: openstack.connection.Connection,
    source_host: str | None = None,
    cpu_filter: bool = True,
) -> list[dict]:
    """마이그레이션 대상 컴퓨트 호스트 목록.

    source_host가 주어지면 소스 자신을 제외한다.
    cpu_filter=True(기본)이고 source_host가 있으면 동일 CPU 모델 호스트만 반환한다.
    cpu_filter=False이면 CPU 모델 관계 없이 enabled 전체를 반환(콜드 마이그레이션용).
    CPU 정보 판별 불가 시 fail-open(전체 목록 반환).
    """
    endpoint = conn.compute.get_endpoint()
    try:
        resp = conn.session.get(
            f"{endpoint}/os-hypervisors/detail",
            headers={"OpenStack-API-Version": "compute 2.53"},
        )
        hypervisors = resp.json().get("hypervisors", [])
    except Exception:
        return []

    enabled = [h for h in hypervisors if h.get("state") == "up" and h.get("status") == "enabled"]

    def _to_dict(h: dict) -> dict:
        return {
            "name": h.get("hypervisor_hostname", ""),
            "state": h.get("state", ""),
            "status": h.get("status", ""),
            "cpu_model": extract_cpu_model(h),
        }

    if not source_host:
        return [_to_dict(h) for h in enabled]

    # 소스 호스트 제외 (공통)
    candidates = [h for h in enabled if h.get("hypervisor_hostname", "") != source_host]

    if not cpu_filter:
        # 콜드 마이그레이션 — CPU 모델 무관, 소스만 제외
        return [_to_dict(h) for h in candidates]

    # 라이브 마이그레이션 — 동일 CPU 모델 필터
    source_model: str | None = None
    for h in hypervisors:
        hostname = h.get("hypervisor_hostname", "")
        service_host = h.get("service", {}).get("host", "") if isinstance(h.get("service"), dict) else ""
        if hostname == source_host or service_host == source_host:
            source_model = extract_cpu_model(h)
            break

    if not source_model:
        # CPU 정보 미제공 환경 — fail-open: 소스 자신만 제외하고 전체 반환
        return [_to_dict(h) for h in candidates]

    return [_to_dict(h) for h in candidates if extract_cpu_model(h) == source_model]


def _extract_os_error(e: Exception) -> str:
    """OpenStack 예외에서 사람이 읽을 수 있는 메시지를 추출한다.

    내부 경로·스택트레이스를 노출하지 않는다(CLAUDE.md 보안 #6).
    """
    # openstack.exceptions.HttpException 등에는 .details 또는 .message 속성이 있다.
    for attr in ("message", "details", "response"):
        val = getattr(e, attr, None)
        if val is None:
            continue
        # response 객체인 경우 JSON에서 상세 추출 시도
        if hasattr(val, "json"):
            try:
                body = val.json()
                for key in ("faultstring", "message", "detail"):
                    msg = body.get(key) or (body.get("error") or {}).get("message")
                    if msg:
                        return str(msg)
            except Exception:
                pass
        msg = str(val).strip()
        if msg:
            return msg
    return str(e).strip() or "알 수 없는 오류"


def get_server_migration_status(conn: openstack.connection.Connection, server_id: str) -> dict:
    """인스턴스의 현재 호스트 + 진행 중 마이그레이션 상태를 반환한다.

    MIGRATING 중이면 source→dest·메모리 진행률을 포함한다.
    진행 중이 아니면 최근 실패 마이그레이션의 레코드를 반환한다.
    기존 error 필드는 Nova fault이며 마이그레이션 실패 원인이 아니다.
    """
    result: dict = {"server_id": server_id, "host": None, "migration": None, "error": None}
    try:
        srv = conn.compute.get_server(server_id)
        result["host"] = getattr(srv, "compute_host", None)
        fault = getattr(srv, "fault", None)
        if isinstance(fault, dict) and fault.get("message"):
            result["error"] = str(fault["message"])
    except Exception:
        pass

    # 진행 중 라이브 마이그레이션 조회 (MV 2.23+)
    try:
        active: list = list(conn.compute.server_migrations(server_id))
        if active:
            m = active[0]  # 진행 중은 보통 1개
            total = getattr(m, "memory_total_bytes", 0) or 0
            processed = getattr(m, "memory_processed_bytes", 0) or 0
            memory_percent = round(processed / total * 100, 1) if total > 0 else None
            dest = getattr(m, "dest_host", None) or getattr(m, "dest_compute", None)
            result["migration"] = {
                "id": getattr(m, "id", None),
                "source": getattr(m, "source_compute", None),
                "dest": dest,
                "status": getattr(m, "status", None),
                "type": getattr(m, "migration_type", None),
                "memory_percent": memory_percent,
            }
            result["error"] = None
            return result
    except Exception:
        pass

    try:
        # os-migrations에서 최근 실패 레코드 확인
        migs = list(conn.compute.migrations(server_id=server_id))
        migs.sort(key=lambda x: getattr(x, "created_at", "") or "", reverse=True)
        for mg in migs:
            status = (getattr(mg, "status", "") or "").lower()
            if status == "error" or (
                mg.migration_type == "live-migration" and status in {"failed", "cancelled", "canceled"}
            ):
                result["migration"] = {
                    "id": mg.id,
                    "source": mg.source_compute,
                    "dest": mg.dest_compute,
                    "status": "error",
                    "type": mg.migration_type,
                    "memory_percent": None,
                    "created_at": mg.created_at,
                    "updated_at": mg.updated_at,
                }
                break
    except Exception:
        pass

    return result


def abort_live_migration(
    conn: openstack.connection.Connection,
    server_id: str,
    migration_id: str | None = None,
) -> None:
    """진행 중 라이브 마이그레이션을 중단한다."""
    if migration_id is None:
        active = list(conn.compute.server_migrations(server_id))
        if not active:
            raise ValueError("진행 중인 라이브 마이그레이션이 없습니다")
        migration_id = active[0].id
    conn.compute.abort_server_migration(migration_id, server_id)


def force_complete_live_migration(
    conn: openstack.connection.Connection,
    server_id: str,
    migration_id: str | None = None,
) -> None:
    """진행 중 라이브 마이그레이션을 강제 완료한다."""
    if migration_id is None:
        active = list(conn.compute.server_migrations(server_id))
        if not active:
            raise ValueError("진행 중인 라이브 마이그레이션이 없습니다")
        migration_id = active[0].id
    conn.compute.force_complete_server_migration(migration_id, server_id)


def _server_task_state(server) -> str | None:
    task_state = getattr(server, "task_state", None)
    return task_state if isinstance(task_state, str) else None


def server_status(server) -> InstanceStatus:
    """Project the status fields from an already-read native server."""
    return InstanceStatus(
        id=server.id,
        project_id=getattr(server, "project_id", None) or getattr(server, "tenant_id", None),
        status=server.status,
        task_state=_server_task_state(server),
    )


def _server_to_info(s) -> InstanceInfo:
    meta = dict(s.metadata) if s.metadata else {}
    ips = []
    for net_name, net_addrs in (user_addresses(s.addresses, meta) or {}).items():
        for addr in net_addrs:
            ips.append(
                IpAddress(
                    addr=addr["addr"],
                    type=addr.get("OS-EXT-IPS:type", "fixed"),
                    network_name=net_name,
                )
            )

    meta.pop(MANAGEMENT_ADDRESS_KEY, None)

    image_id = s.image.get("id") if isinstance(s.image, dict) else None
    flavor_id = None
    flavor_name = None
    flavor_display_name = None
    flavor_snapshot = None
    # Resource descriptors normalize embedded Flavor values (including absent or
    # malformed extra_specs) into defaults. Only the native body is evidence.
    native_flavor = s._body.attributes.get("flavor") if isinstance(s, Resource) else s.flavor
    if isinstance(native_flavor, Resource):
        native_flavor = native_flavor._body.attributes
    if isinstance(native_flavor, dict):
        flavor_id = native_flavor.get("id")
        flavor_name = native_flavor.get("original_name")
        if flavor_name:
            # SDK Flavor.id aliases original_name in Nova 2.47+; that is not a native ID.
            if flavor_id == flavor_name:
                flavor_id = None
            flavor_snapshot = {key: native_flavor.get(key) for key in ("vcpus", "ram", "disk", "extra_specs")}
            flavor_display_name = canonical_cpu_display_name(
                flavor_name, native_flavor.get("vcpus"), native_flavor.get("ram"), native_flavor.get("extra_specs")
            )

    fault = None
    if s.status == "ERROR":
        raw_fault = getattr(s, "fault", None)
        if raw_fault:
            fault = dict(raw_fault) if not isinstance(raw_fault, dict) else raw_fault

    _h = getattr(s, "compute_host", None)
    host = _h if isinstance(_h, str) else None
    strategy, share_ids, upper_volume_id = union_cleanup_resources(meta)

    info = InstanceInfo(
        id=s.id,
        name=s.name,
        status=s.status,
        task_state=_server_task_state(s),
        image_id=image_id,
        flavor_id=flavor_id,
        flavor_name=flavor_name,
        flavor_display_name=flavor_display_name,
        ip_addresses=ips,
        created_at=str(s.created_at) if s.created_at else None,
        metadata=meta,
        union_libraries=meta.get("union_libraries", "").split(",") if meta.get("union_libraries") else [],
        union_strategy=strategy,
        union_share_ids=share_ids,
        union_upper_volume_id=upper_volume_id,
        key_name=getattr(s, "key_name", None),
        ssh_access_mode="github" if meta.get(SSH_ACCESS_MODE_METADATA_KEY) == "github" else None,
        github_login=meta.get(GITHUB_LOGIN_METADATA_KEY) or None,
        user_id=getattr(s, "user_id", None),
        project_id=getattr(s, "project_id", None) or getattr(s, "tenant_id", None),
        fault=fault,
        # 관리자 스코프에서만 채워짐 (OS-EXT-SRV-ATTR:host → compute_host)
        host=host,
    )
    info._flavor_snapshot = flavor_snapshot
    return info
