from __future__ import annotations

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    import openstack
import asyncio
import logging
import math
import re
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import and_, func, select

from app.api.deps import CacheMode, cache_mode, get_os_conn, get_token_info
from app.config import get_settings
from app.database import get_session_factory, is_db_available
from app.services import cinder, compute_pools, flavor_automation_policy, native_telemetry, nova, prom_query
from app.services import manila as manila_svc
from app.services import neutron as neutron_svc
from app.services import swift as swift_svc
from app.services import trove as trove_svc
from app.services.cache import cached_call, ttl_fast, ttl_normal, ttl_static
from app.services.flavor_eligibility import parse_gpu_demand
from app.services.keystone import get_drover_proxy
from app.services.quota_forecast import (
    _FORECAST_HORIZON_DAYS,
    _FORECAST_WINDOW_DAYS,
    _allocation_series,
    _linear_forecast,
)

router = APIRouter()
_logger = logging.getLogger(__name__)
# Display inventory survives the default 30-second poll. Native quota,
# compute-pool accounting and admission keep their own fresh read contracts.
_INVENTORY_TTL_SECONDS = 45


def _dashboard_service_unavailable(detail: str) -> HTTPException:
    """Create a reviewed public 503 handled by the central sanitizer."""
    error = HTTPException(status_code=503, detail=detail)
    error._afterglow_safe_public_detail = True
    return error


def _serialize_ip_address(value) -> dict:
    """Return an IP address object in the JSON shape used by dashboard clients."""
    if isinstance(value, dict):
        return {
            "addr": value.get("addr", ""),
            "type": value.get("type", "fixed"),
            "network_name": value.get("network_name", ""),
        }
    if hasattr(value, "model_dump"):
        return _serialize_ip_address(value.model_dump())
    return {
        "addr": getattr(value, "addr", ""),
        "type": getattr(value, "type", "fixed"),
        "network_name": getattr(value, "network_name", ""),
    }


def _list_servers_as_dicts(conn):
    """서버 목록을 dict 리스트로 반환 (캐시 직렬화 호환)."""
    return [
        {
            "id": getattr(s, "id", None),
            "name": getattr(s, "name", "") or "",
            "status": getattr(s, "status", "") or "",
            "flavor_id": getattr(s, "flavor_id", None),
            "flavor_name": getattr(s, "flavor_name", None),
            "flavor_display_name": getattr(s, "flavor_display_name", None),
            "ip_addresses": [_serialize_ip_address(ip) for ip in (getattr(s, "ip_addresses", None) or [])],
            "created_at": getattr(s, "created_at", None),
        }
        for s in nova.list_servers(conn)
    ]


def _recent_instances(servers: list[dict], limit: int = 5) -> list[dict]:
    """Select the newest instances while tolerating legacy cached rows.

    Cached rows written before ``ip_addresses`` was added are intentionally
    accepted here; this helper is the compatibility boundary for the lean
    overview response.
    """

    def _timestamp(value) -> tuple[bool, float]:
        if not value:
            return False, 0.0
        try:
            if isinstance(value, datetime):
                dt = value
            else:
                dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return True, dt.timestamp()
        except (TypeError, ValueError, OverflowError):
            return False, 0.0

    normalized: list[tuple[bool, float, str, dict]] = []
    for row in servers:
        if not isinstance(row, dict):
            continue
        valid, timestamp = _timestamp(row.get("created_at"))
        normalized.append(
            (
                valid,
                timestamp,
                str(row.get("id") or ""),
                {
                    "id": row.get("id"),
                    "name": row.get("name", "") or "",
                    "status": row.get("status", "") or "",
                    "flavor_name": row.get("flavor_name"),
                    "flavor_display_name": row.get("flavor_display_name"),
                    "ip_addresses": row.get("ip_addresses") or [],
                    "created_at": row.get("created_at"),
                },
            )
        )
    # Valid timestamps first, newest first; invalid timestamps are last. IDs
    # provide a stable ordering when two timestamps are equal.
    normalized.sort(key=lambda item: (-int(item[0]), -item[1], item[2]))
    return [item[3] for item in normalized[:limit]]


def _list_flavors_as_dicts(conn):
    """플레이버 목록을 dict 리스트로 반환 (캐시 직렬화 호환).

    Only resolves the flavors of this project's own servers/usages (GPU counts, names); it is never
    returned as a choice list nor used for admission, so it is the catalog: one native listing with
    extra_specs and no per-flavor ACL reads on administrator connections.
    """
    return [f.model_dump() for f in nova.list_catalog_flavors(conn)]


def _usage_hours(created_at: str | None) -> float:
    """created_at ISO 문자열 → 현재까지 경과 시간(hours), 파싱 실패 시 0.0."""
    if not created_at:
        return 0.0
    try:
        dt = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        return max(0.0, round((datetime.now(UTC) - dt).total_seconds() / 3600, 1))
    except Exception:
        return 0.0


async def _gpu_policy_for_flavors(flavors):
    if any(
        isinstance(flavor, dict)
        and (flavor.get("extra_specs") or {}).get("afterglow:managed_by") == "domain-compute-v1"
        for flavor in flavors
    ):
        return await flavor_automation_policy.capabilities()
    return None


async def _gpu_demand_from_flavor(flavor, capabilities):
    specs = flavor.get("extra_specs") or {}
    if specs.get("afterglow:managed_by") != "domain-compute-v1":
        return parse_gpu_demand(flavor)
    if capabilities is None:
        raise HTTPException(503, "compute_pool_gpu_accounting_unqualified")
    try:
        return await compute_pools.approved_gpu_requirements(specs, capabilities)
    except compute_pools.ComputePoolUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc


async def _gpu_count_from_flavor(name: str, extra_specs: dict, capabilities=None) -> int:
    return sum((await _gpu_demand_from_flavor({"name": name, "extra_specs": extra_specs}, capabilities)).values())


def _gpu_count_from_missing_flavor(name: str | None) -> int:
    """Infer legacy display counts only when no native flavor record is available."""
    name = name or ""
    for pattern in (
        r"gpu\..+x([1-9]\d*)_\d+c_\d+g(?:\.[0-9a-f]{12}(?:[0-9a-f]{20})?)?",
        r"gpu\..+\.([1-9]\d*)gpu\.\d+c\.\d+g(?:\.[0-9a-f]{12}(?:[0-9a-f]{20})?)?",
    ):
        match = re.fullmatch(pattern, name, re.IGNORECASE)
        if match:
            return int(match.group(1))
    return sum(parse_gpu_demand({"name": name, "extra_specs": {}}).values())


def _usage_quota_entry(source: object, key: str) -> dict:
    """Return integer quota use/limit; unavailable entries are an explicit zero pair."""
    entry = source.get(key) if isinstance(source, dict) else None
    if isinstance(entry, dict) and "limit" in entry and "in_use" in entry:
        try:
            values = {"in_use": int(entry["in_use"]), "limit": int(entry["limit"])}
            if entry.get("quota_scope") == "domain":
                values.update(
                    {
                        key: entry[key]
                        for key in ("quota_scope", "domain_id", "available", "project_limit", "project_in_use")
                        if key in entry
                    }
                )
            return values
        except (TypeError, ValueError):
            pass
    return {"in_use": 0, "limit": 0}


def _shared_pool_quota(snapshot: dict, resource: str) -> dict:
    headroom = [snapshot["available"].get(resource, 0), snapshot["project_available"].get(resource, -1)]
    finite = [value for value in headroom if value != -1]
    return {
        "limit": snapshot["limits"].get(resource, -1 if resource in {"CPU", "MEMORY_MB"} else 0),
        "in_use": snapshot["usage"].get(resource, 0),
        "reserved": 0,
        "available": min(finite) if finite else -1,
        "quota_scope": "domain",
        "control_scope": "afterglow",
        "domain_id": snapshot["domain_id"],
        "project_limit": snapshot["project_limits"].get(resource),
        "project_in_use": snapshot["project_usage"].get(resource, 0),
    }


async def _with_compute_pool(conn, project_id: str, quota: dict, *, snapshot=None) -> tuple[dict, dict | None]:
    try:
        if isinstance(snapshot, compute_pools.ComputePoolUnavailable):
            raise snapshot
        if isinstance(snapshot, BaseException):
            raise compute_pools.ComputePoolUnavailable("compute_pool_native_unavailable") from snapshot
        snapshot = snapshot if snapshot is not None else await compute_pools.project_pool_snapshot(conn, project_id)
    except compute_pools.ComputePoolUnavailable as exc:
        # Keep the exact fail-closed reason so transient dashboard warnings are diagnosable.
        code = str(exc) if re.fullmatch(r"compute_pool_[a-z_]+", str(exc)) else "compute_pool_native_unavailable"
        cause = exc.__cause__
        # The log filter masks every string argument, so the bounded internal
        # code and exception class name are part of the message itself.
        _logger.warning(
            f"Compute pool snapshot unavailable: reason={code} cause={type(cause).__name__ if cause else 'none'}"
        )
        return {**quota, "cores": None, "ram": None}, {
            "state": "unavailable",
            "policy_ready": False,
            "control_scope": "afterglow",
            "domain_id": None,
            "limits": {},
            "usage": {},
            "available": {},
            "project_limits": {},
            "project_usage": {},
            "project_available": {},
            "error": code,
        }
    if snapshot["state"] == "unmanaged":
        return quota, None
    summary = {
        key: snapshot[key]
        for key in (
            "state",
            "domain_id",
            "policy_ready",
            "control_scope",
            "limits",
            "usage",
            "available",
            "project_limits",
            "project_usage",
            "project_available",
        )
    }
    if snapshot["state"] == "active" and snapshot.get("policy_ready") is not True:
        summary.update(state="unavailable", error="compute_pool_policy_unavailable")
        return {**quota, "cores": None, "ram": None}, summary
    if snapshot["state"] != "active":
        return {**quota, "cores": None, "ram": None}, summary
    effective = dict(quota)
    for key, resource in (("cores", "CPU"), ("ram", "MEMORY_MB")):
        native = quota.get(key)
        if not isinstance(native, dict):
            effective[key] = None
            continue
        shared = _shared_pool_quota(snapshot, resource)
        native_available = native.get("available")
        if native_available is None:
            limit, used, reserved = native.get("limit"), native.get("in_use"), native.get("reserved", 0)
            if all(type(value) is int for value in (limit, used, reserved)):
                native_available = -1 if limit == -1 else max(0, limit - used - reserved)
        if type(native_available) is not int:
            effective[key] = None
            continue
        finite = [value for value in (native_available, shared["available"]) if value != -1]
        effective[key] = {
            **shared,
            "available": min(finite) if finite else -1,
            "pool_available": shared["available"],
            "native_project_limit": native.get("limit"),
            "native_project_in_use": native.get("in_use"),
            "native_project_available": native_available,
        }
    return effective, summary


@router.get("/summary")
async def get_dashboard_summary(
    view: Literal["full", "overview"] = Query("full"),
    recent_limit: int = Query(5, ge=5, le=12),
    conn: openstack.connection.Connection = Depends(get_os_conn),
    cm: CacheMode = Depends(cache_mode),
):
    project_id = conn._afterglow_project_id

    if view == "overview":
        try:
            servers = await cached_call(
                f"afterglow:nova:{project_id}:servers",
                _INVENTORY_TTL_SECONDS,
                lambda: _list_servers_as_dicts(conn),
                enabled=cm.enabled,
                refresh=cm.refresh,
            )
        except Exception:
            _logger.warning("dashboard overview instance 조회 실패", exc_info=True)
            raise _dashboard_service_unavailable("인스턴스 현황을 불러오지 못했습니다")
        if isinstance(servers, Exception) or not isinstance(servers, list):
            raise _dashboard_service_unavailable("인스턴스 현황을 불러오지 못했습니다")
        return {
            "instances": {
                "total": len(servers),
                "active": sum(1 for s in servers if isinstance(s, dict) and s.get("status") == "ACTIVE"),
                "shutoff": sum(1 for s in servers if isinstance(s, dict) and s.get("status") == "SHUTOFF"),
                "error": sum(1 for s in servers if isinstance(s, dict) and s.get("status") == "ERROR"),
            },
            "recent_instances": _recent_instances(servers, limit=recent_limit),
        }

    try:
        servers, all_flavors = await asyncio.gather(
            cached_call(
                f"afterglow:nova:{project_id}:servers",
                _INVENTORY_TTL_SECONDS,
                lambda: _list_servers_as_dicts(conn),
                enabled=cm.enabled,
                refresh=cm.refresh,
            ),
            cached_call(
                f"afterglow:nova:{project_id}:flavors",
                ttl_static(),
                lambda: _list_flavors_as_dicts(conn),
                enabled=cm.enabled,
                refresh=cm.refresh,
            ),
        )
    except Exception:
        raise HTTPException(status_code=500, detail="작업 실패")

    flavors_by_id: dict = {f["id"]: f for f in all_flavors}
    flavors_by_name: dict = {f["name"]: f for f in all_flavors}
    gpu_policy = await _gpu_policy_for_flavors(all_flavors)

    gpu_used = 0
    for s in servers:
        if s["status"] != "ACTIVE":
            continue
        fl = flavors_by_id.get(s.get("flavor_id") or "", {})
        if not fl and s.get("flavor_name"):
            fl = flavors_by_name.get(s["flavor_name"], {})
        gpu_used += (
            await _gpu_count_from_flavor(fl.get("name", ""), fl.get("extra_specs", {}), gpu_policy)
            if fl
            else _gpu_count_from_missing_flavor(s.get("flavor_name"))
        )

    return {
        "instances": {
            "total": len(servers),
            "active": sum(1 for s in servers if s["status"] == "ACTIVE"),
            "shutoff": sum(1 for s in servers if s["status"] == "SHUTOFF"),
            "error": sum(1 for s in servers if s["status"] == "ERROR"),
        },
        "gpu_used": gpu_used,
    }


@router.get("/config")
async def get_dashboard_config():
    settings = get_settings()
    return {"refresh_interval_ms": settings.refresh_interval_ms}


@router.get("/k3s-stats")
async def get_dashboard_k3s_stats(
    token_info: dict = Depends(get_token_info),
    cm: CacheMode = Depends(cache_mode),
    conn: openstack.connection.Connection = Depends(get_os_conn),
):
    """Return tenant K3s totals through a bounded, read-only source path."""
    _ = cm  # Preserve the established cache-mode query contract without caching source state.
    if not get_settings().service_k3s_enabled:
        raise HTTPException(status_code=404, detail="K3s 서비스가 비활성화되어 있습니다")

    project_id = token_info.get("project_id")
    if not isinstance(project_id, str) or re.fullmatch(r"[A-Za-z0-9_-]{1,64}", project_id) is None:
        raise HTTPException(status_code=400, detail="유효하지 않은 프로젝트 ID")

    try:
        stats = await asyncio.to_thread(get_drover_proxy(conn).cluster_stats)
        return {
            "total": int(stats.get("total", 0)),
            "active": int(stats.get("active", 0)),
            "available": True,
        }
    except Exception:
        _logger.warning("dashboard Drover stats 조회 실패", exc_info=True)
        return {"total": 0, "active": 0, "available": False}


def _quota_threshold(resource: str, quota: dict) -> dict | None:
    """Return a normalized threshold alert for a validated quota entry.

    ``type`` is deliberately left to the caller: overview uses one
    ``quota`` type while the legacy notifications adapter keeps its historic
    resource-specific types.
    """
    if not isinstance(quota, dict):
        return None
    limit = quota.get("limit")
    used = quota.get("in_use")
    if not isinstance(limit, (int, float)) or isinstance(limit, bool):
        return None
    if not isinstance(used, (int, float)) or isinstance(used, bool):
        return None
    if limit <= 0:
        return None
    pct = used / limit
    if pct >= 1.0:
        return {
            "state": "full",
            "severity": "danger",
            "message": f"{resource} 쿼터 가득 참 ({used}/{limit})",
            "count": 1,
        }
    if pct >= 0.9:
        return {
            "state": "warn",
            "severity": "warning",
            "message": f"{resource} 쿼터 {int(pct * 100)}% 사용 ({used}/{limit})",
            "count": 1,
        }
    return None


def _strict_quota_entry(raw: object, key: str, *, usage_keys: tuple[str, ...] = ("in_use",)) -> dict:
    """Validate one usage-bearing quota entry before any fallback normalization."""
    if not isinstance(raw, dict) or key not in raw or not isinstance(raw[key], dict):
        raise ValueError(f"missing quota entry: {key}")
    entry = raw[key]
    if "limit" not in entry:
        raise ValueError(f"missing quota limit: {key}")
    usage_key = next((candidate for candidate in usage_keys if candidate in entry), None)
    if usage_key is None:
        raise ValueError(f"missing quota usage: {key}")
    limit = entry["limit"]
    in_use = entry[usage_key]
    if (
        not isinstance(limit, (int, float))
        or isinstance(limit, bool)
        or not isinstance(in_use, (int, float))
        or isinstance(in_use, bool)
        or not math.isfinite(float(limit))
        or not math.isfinite(float(in_use))
        or limit < -1
        or in_use < 0
    ):
        raise ValueError(f"malformed quota entry: {key}")
    return {"limit": limit, "in_use": in_use}


def _validate_overview_quotas(
    nova_q: object,
    cinder_q: object,
    neutron_q: object,
    manila_q: object | None,
) -> dict:
    """Validate and narrow strict service responses to dashboard fields."""
    compute = {key: _strict_quota_entry(nova_q, key) for key in ("instances", "cores", "ram")}
    storage = {key: _strict_quota_entry(cinder_q, key) for key in ("volumes", "gigabytes")}
    network = {"floatingip": _strict_quota_entry(neutron_q, "floatingip", usage_keys=("used", "in_use"))}
    file_storage = None
    if manila_q is not None:
        file_storage = {key: _strict_quota_entry(manila_q, key) for key in ("shares", "gigabytes")}
    return {
        "compute": compute,
        "storage": storage,
        "network": network,
        "file_storage": file_storage,
    }


async def _drain_named_quota_tasks(calls: dict[str, object]) -> dict[str, object]:
    """Run quota calls concurrently and settle every worker before returning.

    ``to_thread`` work cannot be stopped safely once submitted.  Shielding a
    single return-exceptions gather means cancellation of the request task
    does not leave a request-scoped OpenStack connection in use by siblings.
    """
    tasks = {
        name: asyncio.create_task(asyncio.to_thread(call), name=f"dashboard-quota-{name}")
        for name, call in calls.items()
    }
    gathered = asyncio.gather(*tasks.values(), return_exceptions=True)
    try:
        results = await asyncio.shield(gathered)
    except BaseException:
        try:
            await asyncio.shield(gathered)
        except BaseException:
            # Preserve the original cancellation/failure.  The shielded
            # gather still owns all child tasks and is allowed to settle.
            pass
        raise
    return dict(zip(tasks, results, strict=True))


async def _fetch_overview_quotas(conn, project_id: str, *, manila_enabled: bool) -> dict:
    calls: dict[str, object] = {
        "compute": lambda: nova.get_project_quota(conn, project_id, strict=True),
        "storage": lambda: cinder.get_volume_quota(conn, project_id, strict=True),
        "network": lambda: neutron_svc.get_network_quota(conn, project_id, strict=True),
    }
    if manila_enabled:
        calls["file_storage"] = lambda: manila_svc.get_file_storage_quota(conn, strict=True)
    results = await _drain_named_quota_tasks(calls)
    failures = {name: value for name, value in results.items() if isinstance(value, BaseException)}
    if failures:
        name, error = next(iter(failures.items()))
        raise RuntimeError(f"dashboard overview quota source failed: {name}") from error
    return _validate_overview_quotas(
        results["compute"],
        results["storage"],
        results["network"],
        results.get("file_storage"),
    )


def _overview_quota_alerts(quotas: dict) -> list[dict]:
    alerts: list[dict] = []
    resources = (
        ("compute", "instances", "인스턴스"),
        ("compute", "cores", "vCPU"),
        ("compute", "ram", "RAM"),
        ("storage", "volumes", "볼륨"),
        ("storage", "gigabytes", "스토리지(GB)"),
        ("network", "floatingip", "Floating IP"),
        ("file_storage", "shares", "Manila Shares"),
        ("file_storage", "gigabytes", "Manila Storage(GB)"),
    )
    for group, key, label in resources:
        source = quotas.get(group)
        if not isinstance(source, dict):
            continue
        alert = _quota_threshold(label, source.get(key))
        if alert:
            alerts.append(
                {
                    "type": "quota",
                    "severity": alert["severity"],
                    "message": alert["message"],
                    "count": alert["count"],
                }
            )
    return alerts


def _legacy_quota_notification(resource_key: str, display_label: str, quota: dict) -> dict | None:
    alert = _quota_threshold(display_label, quota)
    if not alert:
        return None
    return {
        "type": f"quota_{'full' if alert['state'] == 'full' else 'warn'}_{resource_key}",
        "severity": alert["severity"],
        "message": alert["message"],
        "count": alert["count"],
    }


@router.get("/quotas")
async def get_project_quotas(
    view: Literal["full", "overview"] = Query("full"),
    conn: openstack.connection.Connection = Depends(get_os_conn),
    cm: CacheMode = Depends(cache_mode),
):
    """현재 프로젝트의 전체 또는 렌더링용 할당량 조회."""
    project_id = conn._afterglow_project_id
    settings = get_settings()

    if view == "overview":
        manila_enabled = bool(getattr(settings, "service_manila_enabled", False))

        async def _load_overview_quotas():
            return await _fetch_overview_quotas(
                conn,
                project_id,
                manila_enabled=manila_enabled,
            )

        try:
            overview = await cached_call(
                f"afterglow:dashboard:{project_id}:quotas:overview",
                ttl_normal(),
                _load_overview_quotas,
                enabled=cm.enabled,
                refresh=cm.refresh,
            )
            if not isinstance(overview, dict):
                raise ValueError("invalid overview quota payload")
            overview = _validate_overview_quotas(
                overview.get("compute"),
                overview.get("storage"),
                overview.get("network"),
                overview.get("file_storage"),
            )
            compute, pool = await _with_compute_pool(conn, project_id, overview["compute"])
            overview = {**overview, "compute": compute, **({"compute_pool": pool} if pool else {})}
            return {**overview, "alerts": _overview_quota_alerts(overview)}
        except HTTPException:
            raise
        except Exception:
            _logger.warning("dashboard overview quota 조회 실패", exc_info=True)
            raise _dashboard_service_unavailable("쿼터를 불러오지 못했습니다")

    async def _fetch_quotas():
        tasks: list = [
            asyncio.to_thread(nova.get_project_quota, conn, project_id, include_native=True),
            asyncio.to_thread(cinder.get_volume_quota, conn, project_id),
            asyncio.to_thread(neutron_svc.get_network_quota, conn, project_id),
        ]
        if settings.service_manila_enabled:
            tasks.append(asyncio.to_thread(manila_svc.get_file_storage_quota, conn))
        if settings.service_trove_enabled:
            tasks.append(asyncio.to_thread(trove_svc.count_instances, conn, strict=True))
        if settings.service_swift_enabled:
            tasks.append(asyncio.to_thread(swift_svc.get_account_metadata, conn, strict=True))
        results = list(await asyncio.gather(*tasks, return_exceptions=True))
        required_count = 3 + int(settings.service_manila_enabled)
        for index, result in enumerate(results):
            if isinstance(result, BaseException):
                if index < required_count or not isinstance(result, Exception):
                    raise result
                _logger.warning("dashboard optional quota usage 조회 실패", exc_info=result)
                results[index] = None
        return results

    try:
        results = await cached_call(
            f"afterglow:dashboard:{project_id}:quotas:native-v2",
            ttl_normal(),
            _fetch_quotas,
            enabled=cm.enabled,
            refresh=cm.refresh,
        )
        compute_projection, volume_q, network_q = results[0], results[1], results[2]
        compute_q = compute_projection["compute"]
        native_compute_q = compute_projection["native_compute"]
        idx = 3
        file_storage_q = results[idx] if settings.service_manila_enabled else {"limit": 0, "in_use": 0, "reserved": 0}
        if settings.service_manila_enabled:
            idx += 1
        trove_count: int | None = results[idx] if settings.service_trove_enabled else None
        if settings.service_trove_enabled:
            idx += 1
        swift_meta: dict | None = results[idx] if settings.service_swift_enabled else None
    except Exception:
        raise HTTPException(status_code=500, detail="작업 실패")
    try:
        pool_snapshot = await compute_pools.project_pool_snapshot(conn, project_id)
    except compute_pools.ComputePoolUnavailable as exc:
        pool_snapshot = exc
    compute_q, pool = await _with_compute_pool(conn, project_id, compute_q, snapshot=pool_snapshot)

    # Afterglow local GPU quota authority.
    gpu_quota: list[dict] = []
    gpu_quota_available = True
    try:
        from app.services.gpu_quota import get_effective_gpu_quota_status

        pid = conn._afterglow_project_id
        if isinstance(pool_snapshot, BaseException):
            raise pool_snapshot
        status_list = await get_effective_gpu_quota_status(conn, pid, pool_snapshot=pool_snapshot)
        if not isinstance(status_list, list):
            raise ValueError("get_effective_gpu_quota_status response is not a list")
        gpu_quota = status_list
    except Exception:
        gpu_quota_available = False
        _logger.warning("GPU quota 조회 실패", exc_info=True)
    if pool and pool["state"] != "active":
        gpu_quota, gpu_quota_available = [], False

    optional_usage = (
        ("database", settings.service_trove_enabled, trove_count),
        ("object_storage", settings.service_swift_enabled, swift_meta),
    )

    return {
        "compute": compute_q,
        "native_compute": native_compute_q,
        "storage": volume_q,
        "network": network_q,
        "file_storage": file_storage_q,
        "gpu": gpu_quota,
        "gpu_available": gpu_quota_available,
        **({"compute_pool": pool} if pool else {}),
        "database": {"instances_count": trove_count},
        "object_storage": swift_meta,
        "unavailable_sections": [name for name, enabled, value in optional_usage if enabled and value is None],
        "disabled_sections": [name for name, enabled, _value in optional_usage if not enabled],
    }


@router.get("/snapshot")
async def get_dashboard_snapshot(
    response: Response,
    recent_limit: int = Query(12, ge=5, le=12),
    conn: openstack.connection.Connection = Depends(get_os_conn),
    cm: CacheMode = Depends(cache_mode),
):
    """Share one current native proof across the overview's core read sections."""
    from app.services.identity_roles import _to_completion

    response.headers["Cache-Control"] = "private, no-store"
    results = await _to_completion(
        asyncio.gather(
            get_dashboard_summary(view="overview", recent_limit=recent_limit, conn=conn, cm=cm),
            get_project_quotas(view="overview", conn=conn, cm=cm),
            return_exceptions=True,
        )
    )
    return {
        name: {"data": None, "error": f"{name}_unavailable"}
        if isinstance(result, BaseException)
        else {"data": result, "error": None}
        for name, result in zip(("summary", "quotas"), results, strict=True)
    }


@router.get("/gpu-available")
async def get_gpu_available(
    conn: openstack.connection.Connection = Depends(get_os_conn),
    cm: CacheMode = Depends(cache_mode),
):
    """GPU 타입별 가용량 조회 (gpu_available_visible=true 시 활성화).

    Placement API를 admin 연결로 조회하여 호스트 상세 없이 타입별 요약만 반환.
    """
    s = get_settings()
    if not s.gpu_available_visible:
        raise HTTPException(status_code=404, detail="GPU 가용량 조회가 비활성화되어 있습니다")

    def _collect():
        from app.services import native_transport
        from app.services.gpu_inventory import _collect_gpu_hosts

        # get_admin_connection_for_project()는 project_id(UUID)를 기대하므로
        # admin project는 project_name으로 직접 연결 생성 (gpu_quota.py와 동일 패턴)
        admin_conn = native_transport.connect(
            load_envvars=False,
            load_yaml_config=False,
            auth_url=s.os_auth_url,
            auth_type="password",
            username=s.os_username,
            password=s.os_password,
            project_name=s.os_project_name,
            user_domain_name=s.os_user_domain_name,
            project_domain_name=s.os_project_domain_name,
            region_name=s.os_region_name,
            interface=s.os_interface,
            api_timeout=30,
            verify=s.ssl_verify,
        )
        data = _collect_gpu_hosts(admin_conn)
        return {
            "gpu_types": [
                {
                    "device_name": t["device_name"],
                    "resource_class": t["resource_class"],
                    "vendor": t["vendor"],
                    "total": t["total"],
                    "used": t["used"],
                    "available": t["total"] - t["used"],
                }
                for t in data["gpu_types"]
            ],
            "summary": data["summary"],
        }

    try:
        data = await cached_call(
            "afterglow:gpu:availability", ttl_normal(), _collect, enabled=cm.enabled, refresh=cm.refresh
        )
    except Exception:
        _logger.warning("GPU 가용량 조회 실패", exc_info=True)
        raise HTTPException(status_code=500, detail="GPU 가용량 조회 실패")

    # 프로젝트 GPU 쿼터 기반 필터링 + 가용량을 쿼터 상한 기준으로 표시
    try:
        from app.api.identity.admin_gpu import build_device_name_to_alias_map
        from app.services.gpu_quota import get_effective_gpu_quota_status

        pid = conn._afterglow_project_id
        status_list = await get_effective_gpu_quota_status(conn, pid)
        if not isinstance(status_list, list):
            raise ValueError("get_effective_gpu_quota_status response is not a list")
        pooled = any(isinstance(item, dict) and item.get("quota_scope") == "domain" for item in status_list)
        key_field = "resource_class" if pooled else "gpu_type"
        quotas = {
            item[key_field]: item
            for item in status_list
            if isinstance(item, dict) and isinstance(item.get(key_field), str) and type(item.get("limit")) is int
        }
        name_to_alias = {} if pooled else build_device_name_to_alias_map()

        filtered = []
        for t in data["gpu_types"]:
            key = t.get("resource_class") if pooled else name_to_alias.get(t["device_name"], "")
            quota = quotas.get(key, {})
            limit = quota.get("limit", 0)
            if limit == 0:
                continue
            in_use = quota.get("in_use", 0)
            if limit == -1:
                remaining = quota.get("available", -1)
                filtered.append(t if remaining == -1 else {**t, "available": min(remaining, t["available"])})
            else:
                quota_remaining = quota.get("available", max(limit - in_use, 0))
                filtered.append(
                    {
                        **t,
                        "total": limit,
                        "used": in_use,
                        "available": min(quota_remaining, t["available"]),
                    }
                )
        data = {**data, "gpu_types": filtered, "available": True}
    except Exception:
        _logger.warning("GPU 쿼터 필터링 실패 — 비어있는 GPU 목록 반환", exc_info=True)
        data = {
            **data,
            "gpu_types": [],
            "summary": {"total": 0, "used": 0, "available": 0},
            "available": False,
        }

    return data


@router.get("/usage")
async def get_project_usage(
    start: str = Query(default=None, description="시작일 YYYY-MM-DD"),
    end: str = Query(default=None, description="종료일 YYYY-MM-DD"),
    conn: openstack.connection.Connection = Depends(get_os_conn),
    cm: CacheMode = Depends(cache_mode),
):
    """기간별 프로젝트 리소스 사용량."""
    project_id = conn._afterglow_project_id
    today = date.today()
    end_dt = end or today.isoformat()
    start_dt = start or (today - timedelta(days=30)).isoformat()
    try:
        usage = await cached_call(
            f"afterglow:dashboard:{project_id}:usage:{start_dt}:{end_dt}",
            ttl_fast(),
            lambda: nova.get_project_usage(conn, project_id, start_dt, end_dt),
            enabled=cm.enabled,
            refresh=cm.refresh,
        )
    except Exception:
        raise HTTPException(status_code=500, detail="작업 실패")
    return {
        "start": start_dt,
        "end": end_dt,
        **usage,
    }


# ---------------------------------------------------------------------------
# Phase 50 신규 엔드포인트 (4-A ~ 4-D)
# ---------------------------------------------------------------------------


def _range_to_dates(range_str: str) -> tuple[str, str]:
    """range=24h|7d|14d|30d → (start_iso, end_iso)."""
    today = date.today()
    days = {"24h": 1, "7d": 7, "14d": 14, "30d": 30}.get(range_str, 30)
    return (today - timedelta(days=days)).isoformat(), today.isoformat()


@router.get("/overview")
async def get_dashboard_overview(
    conn: openstack.connection.Connection = Depends(get_os_conn),
    cm: CacheMode = Depends(cache_mode),
):
    """대시보드 개요: StatTile 6종 + 최근 인스턴스 8 + 실행 중 태스크."""
    project_id = conn._afterglow_project_id
    settings = get_settings()

    try:
        servers, compute_lim, volume_lim, fips = await asyncio.gather(
            cached_call(
                f"afterglow:nova:{project_id}:servers",
                _INVENTORY_TTL_SECONDS,
                lambda: _list_servers_as_dicts(conn),
                enabled=cm.enabled,
                refresh=cm.refresh,
            ),
            cached_call(
                f"afterglow:nova:{project_id}:limits",
                ttl_normal(),
                lambda: nova.get_project_limits(conn),
                enabled=cm.enabled,
                refresh=cm.refresh,
            ),
            cached_call(
                f"afterglow:cinder:{project_id}:limits",
                ttl_normal(),
                lambda: cinder.get_volume_limits(conn),
                enabled=cm.enabled,
                refresh=cm.refresh,
            ),
            cached_call(
                f"afterglow:neutron:{project_id}:fips",
                ttl_fast(),
                lambda: list(conn.network.ips(project_id=project_id)),
                enabled=cm.enabled,
                refresh=cm.refresh,
            ),
            return_exceptions=True,
        )
    except Exception:
        raise HTTPException(status_code=500, detail="개요 조회 실패")

    if isinstance(servers, Exception):
        servers = []
    if isinstance(fips, Exception):
        fips = []

    c_limits = compute_lim if not isinstance(compute_lim, Exception) else {}
    v_limits = volume_lim if not isinstance(volume_lim, Exception) else {}

    error_instances = [s for s in servers if s.get("status") == "ERROR"]
    recent = sorted(servers, key=lambda s: s.get("status", ""), reverse=False)[-8:]

    # Drover owns the authoritative cluster inventory. Report an unavailable
    # service explicitly instead of presenting a failed query as no clusters.
    k3s_count = 0
    k3s_active = 0
    k3s_available = settings.service_k3s_enabled
    if k3s_available:
        try:
            stats = await asyncio.to_thread(get_drover_proxy(conn).cluster_stats)
            k3s_count = int(stats.get("total", 0))
            k3s_active = int(stats.get("active", 0))
        except Exception:
            k3s_available = False
            _logger.debug("overview Drover stats 조회 실패", exc_info=True)
    alerts = []
    if error_instances:
        alerts.append({"type": "error", "message": f"오류 상태 인스턴스 {len(error_instances)}개"})

    vcpus_used = c_limits.get("cores", {}).get("in_use", 0) if isinstance(c_limits, dict) else 0
    vcpus_total = c_limits.get("cores", {}).get("limit", 0) if isinstance(c_limits, dict) else 0
    ram_used = c_limits.get("ram", {}).get("in_use", 0) if isinstance(c_limits, dict) else 0
    ram_total = c_limits.get("ram", {}).get("limit", 0) if isinstance(c_limits, dict) else 0
    storage_used = v_limits.get("gigabytes", {}).get("in_use", 0) if isinstance(v_limits, dict) else 0
    storage_total = v_limits.get("gigabytes", {}).get("limit", 0) if isinstance(v_limits, dict) else 0

    return {
        "stats": {
            "instances_total": len(servers),
            "instances_active": sum(1 for s in servers if s.get("status") == "ACTIVE"),
            "k3s_clusters": k3s_count,
            "k3s_active": k3s_active,
            "k3s_available": k3s_available,
            "vcpus_used": vcpus_used,
            "vcpus_total": vcpus_total,
            "ram_used_mb": ram_used,
            "ram_total_mb": ram_total,
            "storage_used_gb": storage_used,
            "storage_total_gb": storage_total,
            "floating_ips": len(fips) if isinstance(fips, list) else 0,
        },
        "recent_instances": recent,
        "alerts": alerts,
    }


@router.get("/usage-stats")
async def get_dashboard_usage_stats(
    response: Response,
    period: str = Query("30d", alias="range", description="24h|7d|14d|30d"),
    conn: openstack.connection.Connection = Depends(get_os_conn),
    cm: CacheMode = Depends(cache_mode),
):
    """사용량 분석: 인스턴스별 사용량 + OS 분포 + 볼륨 타입별 용량."""
    project_id = conn._afterglow_project_id
    start_dt, end_dt = _range_to_dates(period)

    try:
        servers, flavors, volumes, nova_usage = await asyncio.gather(
            cached_call(
                f"afterglow:nova:{project_id}:servers",
                _INVENTORY_TTL_SECONDS,
                lambda: _list_servers_as_dicts(conn),
                enabled=cm.enabled,
                refresh=cm.refresh,
            ),
            cached_call(
                f"afterglow:nova:{project_id}:flavors",
                ttl_static(),
                lambda: _list_flavors_as_dicts(conn),
                enabled=cm.enabled,
                refresh=cm.refresh,
            ),
            cached_call(
                f"afterglow:cinder:{project_id}:volumes",
                ttl_normal(),
                lambda: [
                    {"id": v.id, "size": v.size or 0, "volume_type": v.volume_type or "standard"}
                    for v in conn.block_storage.volumes()
                ],
                enabled=cm.enabled,
                refresh=cm.refresh,
            ),
            cached_call(
                f"afterglow:dashboard:{project_id}:nova_usage:{start_dt}:{end_dt}",
                ttl_fast(),
                lambda: nova.get_project_usage(conn, project_id, start_dt, end_dt),
                enabled=cm.enabled,
                refresh=cm.refresh,
            ),
            return_exceptions=True,
        )
    except Exception:
        raise HTTPException(status_code=500, detail="사용량 조회 실패")

    if isinstance(servers, Exception):
        servers = []
    if isinstance(flavors, Exception):
        flavors = []
    if isinstance(volumes, Exception):
        volumes = []

    flavors_by_id = {f["id"]: f for f in flavors}
    flavors_by_name = {f["name"]: f for f in flavors}
    gpu_policy = await _gpu_policy_for_flavors(flavors)

    # 인스턴스별 vCPU/RAM (모든 상태 포함, vCPU 내림차순)
    top_instances = []
    for s in servers:
        fl = flavors_by_id.get(s.get("flavor_id") or "") or flavors_by_name.get(s.get("flavor_name") or "", {})
        fl_vcpus = fl.get("vcpus", 0) if isinstance(fl, dict) else 0
        fl_ram = fl.get("ram", 0) if isinstance(fl, dict) else 0
        fl_disk = fl.get("disk", 0) if isinstance(fl, dict) else 0
        fl_name = fl.get("name", s.get("flavor_name", "")) if isinstance(fl, dict) else s.get("flavor_name", "")
        fl_extra = fl.get("extra_specs", {}) if isinstance(fl, dict) else {}
        top_instances.append(
            {
                "id": s.get("id"),
                "name": s.get("name", ""),
                "flavor_name": fl_name,
                "flavor_display_name": s.get("flavor_display_name"),
                "vcpus": fl_vcpus,
                "ram_mb": fl_ram,
                "disk_gb": fl_disk,
                "status": s.get("status", "ACTIVE"),
                "usage_hours": _usage_hours(s.get("created_at")),
                "gpu": (
                    await _gpu_count_from_flavor(fl_name, fl_extra, gpu_policy)
                    if fl
                    else _gpu_count_from_missing_flavor(fl_name)
                ),
            }
        )
    top_instances.sort(key=lambda x: x["vcpus"], reverse=True)
    top20 = top_instances[:20]

    response.headers["Cache-Control"] = "no-store"
    now = int(datetime.now(UTC).timestamp())
    native = await native_telemetry.project_series(
        conn, project_id, ["cpu", "memory"], start_ts=now - 600, end_ts=now, step_s=60
    )
    native_instances = native.get("instances", {})
    native_values = {"cpu": {}, "memory": {}}
    for inst in top20:
        observed = native_instances.get(inst["id"], {})
        for key in native_values:
            measurement = observed.get(key, {})
            if measurement.get("series"):
                native_values[key][inst["id"]] = round(measurement["series"][-1]["value"], 1)

    # Keep existing libvirt measurements only where native data is missing.
    uuids = [inst["id"] for inst in top20 if prom_query.is_safe_label_value(inst.get("id"))]
    cpu_by_id: dict[str, float] = dict(native_values["cpu"])
    ram_by_id: dict[str, float] = dict(native_values["memory"])
    fallback_status = {"cpu": "not_collected", "ram": "not_collected"}
    if uuids and (len(cpu_by_id) < len(uuids) or len(ram_by_id) < len(uuids)):
        uuid_re = "|".join(uuids)
        cpu_expr = (
            f"sum by (instance_id) (rate(libvirt_domain_info_cpu_time_seconds_total[2m])"
            f' * on (instance, domain) group_left(instance_id) libvirt_domain_openstack_info{{instance_id=~"{uuid_re}"}})'
            f" / sum by (instance_id) (libvirt_domain_info_virtual_cpus"
            f' * on (instance, domain) group_left(instance_id) libvirt_domain_openstack_info{{instance_id=~"{uuid_re}"}})'
            f" * 100"
        )
        ram_expr = (
            f"avg by (instance_id) (libvirt_domain_memory_stats_used_percent"
            f' * on (instance, domain) group_left(instance_id) libvirt_domain_openstack_info{{instance_id=~"{uuid_re}"}})'
        )
        missing = [
            (prefix, values, expression)
            for prefix, values, expression in (("cpu", cpu_by_id, cpu_expr), ("ram", ram_by_id, ram_expr))
            if any(iid not in values for iid in uuids)
        ]
        fallback_results = await asyncio.gather(
            *(prom_query.query_instant_multi(expression) for _, _, expression in missing), return_exceptions=True
        )
        for (prefix, values, _), result in zip(missing, fallback_results, strict=True):
            if isinstance(result, Exception):
                fallback_status[prefix] = "unavailable"
                continue
            values.update(
                {
                    labels["instance_id"]: round(value, 1)
                    for labels, value in result
                    if labels.get("instance_id") in uuids
                    and labels["instance_id"] not in values
                    and math.isfinite(value)
                }
            )
    for inst in top20:
        inst["cpu_pct"] = cpu_by_id.get(inst["id"])
        inst["ram_pct"] = ram_by_id.get(inst["id"])
        observed = native_instances.get(inst["id"], {})
        for prefix, key, values in (("cpu", "cpu", cpu_by_id), ("ram", "memory", ram_by_id)):
            selected_native = inst["id"] in native_values[key]
            measurement = observed.get(key, {})
            inst[f"{prefix}_source"] = "gnocchi" if selected_native else ("libvirt" if inst["id"] in values else None)
            inst[f"{prefix}_status"] = (
                measurement.get("status", "available")
                if selected_native
                else ("available" if inst["id"] in values else fallback_status[prefix])
            )
            inst[f"{prefix}_native_status"] = measurement.get("status", native.get("status", "not_collected"))

    # 볼륨 타입별 집계
    vol_by_type: dict[str, int] = defaultdict(int)
    vol_count_by_type: dict[str, int] = defaultdict(int)
    for v in volumes:
        vtype = v.get("volume_type", "standard")
        vol_by_type[vtype] += v.get("size", 0)
        vol_count_by_type[vtype] += 1

    # Nova usage (instance_hours)
    usage_data = nova_usage if not isinstance(nova_usage, Exception) else {}

    return {
        "range": period,
        "start": start_dt,
        "end": end_dt,
        "top_instances": top20,
        "volumes_by_type": [
            {"type": k, "total_gb": v, "count": vol_count_by_type[k]}
            for k, v in sorted(vol_by_type.items(), key=lambda x: -x[1])
        ],
        "instance_hours": usage_data.get("total_hours", 0) if isinstance(usage_data, dict) else 0,
        "vcpu_hours": usage_data.get("total_vcpus_usage", 0) if isinstance(usage_data, dict) else 0,
    }


@router.get("/usage-report")
async def get_dashboard_usage_report(
    response: Response,
    period: str = Query("30d", alias="range", description="7d|14d|30d|90d"),
    conn: openstack.connection.Connection = Depends(get_os_conn),
    cm: CacheMode = Depends(cache_mode),
):
    """사용량 리포트: 기간 사용량, flavor/인스턴스 시간, 리소스별 쿼터 추세 예측."""
    from app.services.gpu_quota import get_effective_gpu_quota_status

    project_id = conn._afterglow_project_id
    today = date.today()
    days = {"7d": 7, "14d": 14, "30d": 30, "90d": 90}.get(period, 30)
    start_dt = (today - timedelta(days=days)).isoformat()
    end_dt = today.isoformat()

    try:
        nova_usage, compute_q, volume_q, flavor_list, pool_snapshot = await asyncio.gather(
            cached_call(
                f"afterglow:dashboard:{project_id}:nova_usage:{start_dt}:{end_dt}",
                ttl_fast(),
                lambda: nova.get_project_usage(conn, project_id, start_dt, end_dt),
                enabled=cm.enabled,
                refresh=cm.refresh,
            ),
            cached_call(
                f"afterglow:nova:{project_id}:quota:strict",
                ttl_normal(),
                lambda: nova.get_project_quota(conn, project_id, strict=True),
                enabled=cm.enabled,
                refresh=cm.refresh,
            ),
            cached_call(
                f"afterglow:cinder:{project_id}:quota:strict",
                ttl_normal(),
                lambda: cinder.get_volume_quota(conn, project_id, strict=True),
                enabled=cm.enabled,
                refresh=cm.refresh,
            ),
            cached_call(
                f"afterglow:nova:{project_id}:flavors",
                ttl_static(),
                lambda: _list_flavors_as_dicts(conn),
                enabled=cm.enabled,
                refresh=cm.refresh,
            ),
            compute_pools.project_pool_snapshot(conn, project_id),
            return_exceptions=True,
        )
    except Exception:
        raise HTTPException(status_code=500, detail="사용량 리포트 조회 실패")

    usage = nova_usage if isinstance(nova_usage, dict) else {}
    quota = compute_q if isinstance(compute_q, dict) else {}
    volume_quota = volume_q if isinstance(volume_q, dict) else {}
    quota, pool = await _with_compute_pool(conn, project_id, quota, snapshot=pool_snapshot)
    try:
        if isinstance(pool_snapshot, BaseException):
            raise pool_snapshot
        gpu_status = await get_effective_gpu_quota_status(conn, project_id, pool_snapshot=pool_snapshot)
    except Exception as exc:
        gpu_status = exc
    flavors = flavor_list if isinstance(flavor_list, list) else []
    gpu_available = isinstance(gpu_status, list)
    if not gpu_available:
        _logger.warning(
            "GPU quota 조회 실패",
            exc_info=gpu_status if isinstance(gpu_status, BaseException) else None,
        )
    gpu_rows = gpu_status if gpu_available else []
    if pool and pool["state"] != "active":
        gpu_rows, gpu_available = [], False

    flavors_by_name = {f["name"]: f for f in flavors if isinstance(f, dict) and isinstance(f.get("name"), str)}
    gpu_policy = await _gpu_policy_for_flavors(flavors)
    rows: list[dict] = []
    for su in usage.get("server_usages") or []:
        if not isinstance(su, dict):
            continue
        flavor_name = su.get("flavor") or "unknown"
        gpu_map = await _gpu_demand_from_flavor(
            flavors_by_name.get(flavor_name) or {"name": flavor_name, "extra_specs": {}}, gpu_policy
        )
        rows.append(
            {
                "su": su,
                "flavor": flavor_name,
                "hours": float(su.get("hours") or 0.0),
                "vcpus": int(su.get("vcpus") or 0),
                "memory_mb": int(su.get("memory_mb") or 0),
                "gpu": gpu_map,
                "gpu_count": sum(gpu_map.values()),
                "started": nova.parse_nova_timestamp(su.get("started_at")),
                "ended": nova.parse_nova_timestamp(su.get("ended_at")),
            }
        )

    flavor_map: dict[str, dict] = {}
    for row in rows:
        entry = flavor_map.get(row["flavor"])
        if entry is None:
            entry = flavor_map[row["flavor"]] = {
                "flavor": row["flavor"],
                "instance_count": 0,
                "usage_hours": 0.0,
                "vcpus": row["vcpus"],
                "ram_mb": row["memory_mb"],
                "gpu_count": row["gpu_count"],
                "vcpu_hours": 0.0,
                "gpu_hours": 0.0,
            }
        entry["instance_count"] += 1
        entry["usage_hours"] += row["hours"]
        entry["vcpu_hours"] += row["hours"] * row["vcpus"]
        entry["gpu_hours"] += row["hours"] * row["gpu_count"]
    flavor_hours = sorted(flavor_map.values(), key=lambda item: -item["usage_hours"])[:15]
    for entry in flavor_hours:
        for key in ("usage_hours", "vcpu_hours", "gpu_hours"):
            entry[key] = round(entry[key], 1)

    instance_usage = [
        {
            "instance_id": str(row["su"].get("instance_id") or ""),
            "name": str(row["su"].get("name") or ""),
            "flavor": row["flavor"],
            "state": str(row["su"].get("state") or ""),
            "hours": round(row["hours"], 1),
            "started_at": row["started"].isoformat() if row["started"] else None,
            "ended_at": row["ended"].isoformat() if row["ended"] else None,
            "vcpus": row["vcpus"],
            "memory_mb": row["memory_mb"],
            "gpu_count": row["gpu_count"],
        }
        for row in sorted(rows, key=lambda item: -item["hours"])[:10]
    ]

    total_hours = float(usage.get("total_hours", sum(row["hours"] for row in rows)) or 0.0)
    stats = {
        "instance_hours": round(total_hours, 2),
        "vcpu_hours": round(float(usage.get("total_vcpus_usage") or 0.0), 2),
        "ram_gb_hours": round(float(usage.get("total_memory_mb_usage") or 0.0) / 1024, 2),
        "gpu_hours": round(sum(row["hours"] * row["gpu_count"] for row in rows), 2),
        "active_instances": sum(1 for row in rows if row["su"].get("state") == "active"),
        "total_instances": len(rows),
    }

    vcpus_quota = _usage_quota_entry(quota, "cores")
    ram_quota = _usage_quota_entry(quota, "ram")
    volume_gb_quota = _usage_quota_entry(volume_quota, "gigabytes")
    gpu_quota = [
        {
            "gpu_type": r["gpu_type"],
            "in_use": int(r.get("in_use") or 0),
            "limit": int(r.get("limit") or 0),
            **(
                {
                    key: r[key]
                    for key in (
                        "quota_scope",
                        "domain_id",
                        "available",
                        "project_limit",
                        "project_in_use",
                        "resource_class",
                    )
                    if key in r
                }
                if r.get("quota_scope") == "domain"
                else {}
            ),
        }
        for r in gpu_rows
        if isinstance(r, dict) and isinstance(r.get("gpu_type"), str) and (r.get("limit") != 0 or r.get("in_use"))
    ]

    # The last sample is the Nova query window end (today 00:00 UTC).
    end_midnight = datetime(today.year, today.month, today.day, tzinfo=UTC)
    samples = [end_midnight - timedelta(days=days - 1 - i) for i in range(days)]
    has_rows = any(row["started"] is not None for row in rows)

    def _resource_forecast(weight: Callable[[dict], float], entry: dict) -> dict:
        if pool and pool["state"] != "active":
            return _linear_forecast([], in_use=0, limit=0, has_rows=False)
        if entry.get("quota_scope") == "domain":
            return {
                **_linear_forecast([], in_use=entry["in_use"], limit=entry["limit"], has_rows=False),
                **{
                    key: entry[key]
                    for key in ("quota_scope", "domain_id", "available", "project_limit", "project_in_use")
                    if key in entry
                },
            }
        return _linear_forecast(
            _allocation_series(rows, samples, weight),
            in_use=entry["in_use"],
            limit=entry["limit"],
            has_rows=has_rows,
        )

    response.headers["Cache-Control"] = "no-store, private" if pool else "private, max-age=60"
    return {
        "range": period,
        "start": start_dt,
        "end": end_dt,
        "stats": stats,
        "flavor_hours": flavor_hours,
        "instance_usage": instance_usage,
        "quota": {
            "compute_available": isinstance(quota.get("cores"), dict),
            "storage_available": isinstance(volume_quota.get("gigabytes"), dict),
            "instances": _usage_quota_entry(quota, "instances"),
            "vcpus": vcpus_quota,
            "ram_mb": ram_quota,
            "volume_gb": volume_gb_quota,
            "volumes": _usage_quota_entry(volume_quota, "volumes"),
            "gpu": gpu_quota,
            "gpu_available": gpu_available,
            **({"compute_pool": pool} if pool else {}),
        },
        "forecast": {
            "window_days": _FORECAST_WINDOW_DAYS,
            "horizon_days": _FORECAST_HORIZON_DAYS,
            "vcpus": _resource_forecast(lambda r: float(r["vcpus"]), vcpus_quota),
            "ram_mb": _resource_forecast(lambda r: float(r["memory_mb"]), ram_quota),
            # Cinder has no historical allocation API; report current use only.
            "volume_gb": _linear_forecast(
                [], in_use=volume_gb_quota["in_use"], limit=volume_gb_quota["limit"], has_rows=False
            ),
            "gpu": {
                item["gpu_type"]: _resource_forecast(lambda r, t=item["gpu_type"]: float(r["gpu"].get(t, 0)), item)
                for item in gpu_quota
            },
        },
    }


def _native_project_trends(observation: dict, *, include_network: bool) -> dict:
    """Aggregate aligned measured samples, retaining partial native coverage."""
    instances = observation.get("instances", {})
    selected = {}
    for key in ("vcpu", "memory", *(("network",) if include_network else ())):
        buckets = defaultdict(list)
        partial = bool(observation.get("truncated")) or observation.get("status") == "partial"
        for metrics in instances.values():
            names = {"vcpu": ("cpu", "vcpus"), "memory": ("memory",), "network": ("network_rx", "network_tx")}[key]
            measurements = [metrics.get(name, {}) for name in names]
            if any(measurement.get("status") != "available" for measurement in measurements):
                partial = True
            samples = [
                {point["ts"]: point["value"] for point in measurement.get("series", [])} for measurement in measurements
            ]
            if not samples:
                continue
            for stamp in samples[0]:
                if any(stamp not in sample for sample in samples[1:]):
                    partial = True
                    continue
                values = [sample[stamp] for sample in samples]
                if key == "vcpu":
                    if values[1] <= 0:
                        partial = True
                        continue
                    buckets[stamp].append((values[0] * values[1], values[1]))
                elif key == "memory":
                    buckets[stamp].append((values[0], 1))
                else:
                    buckets[stamp].append(((values[0] + values[1]) / 1024, 1))
        data = []
        for stamp in sorted(buckets):
            contributors = buckets[stamp]
            partial |= len(contributors) < len(instances)
            numerator = sum(value for value, _ in contributors)
            value = numerator if key == "network" else numerator / sum(weight for _, weight in contributors)
            data.append(round(value, 2))
        if data:
            selected[key] = {
                "data": data,
                "points": len(data),
                "available": True,
                "unit": "KiB/s" if key == "network" else "%",
                "source": "gnocchi",
                "status": "partial" if partial else "available",
                "native_status": "partial" if partial else "available",
                "scope": "native_policy",
            }
    return selected


@router.get("/metrics/trend")
async def get_dashboard_metrics_trend(
    response: Response,
    conn=Depends(get_os_conn),
    token_info: dict = Depends(get_token_info),
    range_: str = Query("14d", alias="range", description="24h|7d|14d"),
    include_network: bool = Query(True),
    cm: CacheMode = Depends(cache_mode),
):
    """Project measurements: native telemetry first, exporter fallback per metric."""
    if range_ not in ("24h", "7d", "14d"):
        raise HTTPException(status_code=400, detail=f"유효하지 않은 range: {range_}. 허용값: 24h, 7d, 14d")

    project_id = token_info.get("project_id")
    if not isinstance(project_id, str) or re.fullmatch(r"[A-Za-z0-9_-]{1,64}", project_id) is None:
        raise HTTPException(status_code=400, detail="유효하지 않은 프로젝트 ID")

    range_cfg = {
        "24h": {"seconds": 86400, "step": 300, "ttl": 15},
        "7d": {"seconds": 7 * 86400, "step": 3600, "ttl": 120},
        "14d": {"seconds": 14 * 86400, "step": 6 * 3600, "ttl": 300},
    }
    cfg = range_cfg[range_]
    response.headers["Cache-Control"] = "no-store"
    now = int(datetime.now(UTC).timestamp())
    start = now - cfg["seconds"]
    step = cfg["step"]
    keys = ["cpu", "memory", "vcpus"]
    if include_network:
        keys.extend(("network_rx", "network_tx"))
    native = await native_telemetry.project_series(conn, project_id, keys, start_ts=start, end_ts=now, step_s=step)
    native_trends = _native_project_trends(native, include_network=include_network)
    cache_key = f"afterglow:dashboard:trend:{project_id}:{range_}:prom-only:{','.join(sorted(native_trends))}"
    if not include_network:
        cache_key += ":network-0"

    async def _query_all() -> dict:

        def _vals(series: list[dict]) -> list[float]:
            values: list[float] = []
            for point in series:
                try:
                    value = float(point["value"])
                except (KeyError, TypeError, ValueError):
                    continue
                if math.isfinite(value):
                    values.append(round(value, 2))
            return values

        async def _safe_query(expr: str, key: str) -> dict:
            if key in native_trends:
                return {"data": [], "reachable": False, "status": "not_collected"}
            try:
                series = await prom_query.query_range(expr, start_ts=start, end_ts=now, step_s=step)
                return {"data": _vals(series), "reachable": True, "status": "not_collected"}
            except prom_query.PromBadQuery:
                return {"data": [], "reachable": True, "status": "unavailable"}
            except Exception:
                return {"data": [], "reachable": False, "status": "unavailable"}

        info = f'libvirt_domain_openstack_info{{project_id="{project_id}"}}'
        vcpu_expr = (
            f"sum(rate(libvirt_domain_info_cpu_time_seconds_total[5m])"
            f" * on (instance, domain) group_left(instance_id) {info})"
            f" / sum(libvirt_domain_info_virtual_cpus"
            f" * on (instance, domain) group_left(instance_id) {info})"
            f" * 100"
        )
        mem_expr = (
            f"avg(libvirt_domain_memory_stats_used_percent * on (instance, domain) group_left(instance_id) {info})"
        )
        storage_expr = (
            f'(1 - sum(node_filesystem_avail_bytes{{project_id="{project_id}",mountpoint="/",'
            f'fstype!~"tmpfs|overlay|squashfs|devtmpfs"}})'
            f' / sum(node_filesystem_size_bytes{{project_id="{project_id}",mountpoint="/",'
            f'fstype!~"tmpfs|overlay|squashfs|devtmpfs"}})) * 100'
        )
        query_coroutines = [
            _safe_query(vcpu_expr, "vcpu"),
            _safe_query(mem_expr, "memory"),
            _safe_query(storage_expr, "storage"),
        ]
        if include_network:
            net_expr = (
                f"(sum(rate(libvirt_domain_interface_stats_receive_bytes_total[5m])"
                f" * on (instance, domain) group_left(instance_id) {info})"
                f" + sum(rate(libvirt_domain_interface_stats_transmit_bytes_total[5m])"
                f" * on (instance, domain) group_left(instance_id) {info}))"
                f" / 1024"
            )
            query_coroutines.append(_safe_query(net_expr, "network"))

        results = await asyncio.gather(*query_coroutines)
        vcpu_result, mem_result, storage_result = results[:3]
        if include_network:
            network_result = results[3]
        else:
            network_result = {"data": [], "reachable": False, "status": "not_collected"}

        def _series(result: dict, *, unit: str = "%", source: str = "libvirt") -> dict:
            data = result["data"]
            return {
                "data": data,
                "points": len(data),
                "available": bool(data),
                "unit": unit,
                "source": source if data else None,
                "status": "available" if data else result["status"],
            }

        enabled_results = (vcpu_result, mem_result, storage_result, network_result)
        return {
            "vcpu": _series(vcpu_result),
            "memory": _series(mem_result),
            "storage": _series(storage_result, source="prometheus"),
            "network": _series(network_result, unit="KiB/s"),
            "monitoring_available": any(result["reachable"] for result in enabled_results),
            "range": range_,
        }

    fallback = await cached_call(cache_key, cfg["ttl"], _query_all, enabled=cm.enabled, refresh=cm.refresh)
    result = {**fallback, **native_trends}
    native_readable = native.get("status") in ("available", "partial", "not_collected")
    result["monitoring_available"] = bool(fallback["monitoring_available"] or native_readable)
    for key in ("vcpu", "memory", "storage", "network"):
        if key not in native_trends:
            native_status = native.get("status", "not_collected")
            if native_status in ("available", "partial"):
                native_status = "not_collected"
            result[key] = {
                **result[key],
                "native_status": native_status if key != "storage" and (key != "network" or include_network) else None,
            }
    return result


@router.get("/activity")
async def get_dashboard_activity(
    period: str = Query("7d", alias="range", description="24h|7d|30d"),
    conn: openstack.connection.Connection = Depends(get_os_conn),
    cm: CacheMode = Depends(cache_mode),
):
    """활동 현황: KPI + 시간대 분포 + 최근 감사 로그."""
    project_id = conn._afterglow_project_id
    start_dt, end_dt = _range_to_dates(period)
    start_dt_obj = date.fromisoformat(start_dt)

    hour_dist = [0] * 24
    recent_actions: list[dict] = []
    kpi = {"total": 0, "success": 0, "failed": 0, "last_24h": 0, "unique_users": 0}

    if is_db_available():
        factory = get_session_factory()
        if factory:
            try:
                from app.models.activity import ActivityLog as AL

                since = datetime(start_dt_obj.year, start_dt_obj.month, start_dt_obj.day, tzinfo=UTC)
                since_24h = datetime.now(UTC) - timedelta(hours=24)
                async with factory() as session:
                    # 기간 내 전체 로그
                    rows_res = await session.execute(
                        select(AL)
                        .where(and_(AL.project_id == project_id, AL.created_at >= since))
                        .order_by(AL.id.desc())
                        .limit(200)
                    )
                    rows = rows_res.scalars().all()

                    for r in rows:
                        hour_dist[r.created_at.hour] += 1
                        kpi["total"] += 1
                        if r.status == "success":
                            kpi["success"] += 1
                        elif r.status == "failed":
                            kpi["failed"] += 1
                        if r.created_at >= since_24h:
                            kpi["last_24h"] += 1

                    recent_actions = [
                        {
                            "id": r.id,
                            "action": r.action,
                            "resource_type": r.resource_type,
                            "resource_name": r.resource_name,
                            "status": r.status,
                            "username": r.username,
                            "created_at": r.created_at.isoformat() + "Z",
                        }
                        for r in rows[:50]
                    ]

                    # 고유 사용자 수
                    users_res = await session.execute(
                        select(func.count(func.distinct(AL.user_id))).where(
                            and_(AL.project_id == project_id, AL.created_at >= since)
                        )
                    )
                    kpi["unique_users"] = users_res.scalar() or 0
            except Exception:
                _logger.warning("activity 조회 실패", exc_info=True)

    return {
        "range": period,
        "kpi": kpi,
        "hour_distribution": hour_dist,
        "recent_actions": recent_actions,
        "db_status": "ok" if is_db_available() else "unavailable",
    }


@router.get("/notifications")
async def get_dashboard_notifications(
    conn: openstack.connection.Connection = Depends(get_os_conn),
):
    """현재 프로젝트의 사용자 알림 — ERROR 인스턴스 + 쿼터 임박/초과."""
    project_id = conn._afterglow_project_id
    notifications: list[dict] = []

    servers, compute_limits, volume_limits = await asyncio.gather(
        cached_call(
            f"afterglow:nova:{project_id}:servers", _INVENTORY_TTL_SECONDS, lambda: _list_servers_as_dicts(conn)
        ),
        cached_call(f"afterglow:nova:{project_id}:limits", ttl_normal(), lambda: nova.get_project_limits(conn)),
        cached_call(f"afterglow:cinder:{project_id}:limits", ttl_normal(), lambda: cinder.get_volume_limits(conn)),
        return_exceptions=True,
    )

    # ERROR 인스턴스
    if not isinstance(servers, Exception):
        error_count = sum(1 for s in servers if s.get("status") == "ERROR")
        if error_count > 0:
            notifications.append(
                {
                    "type": "instance_error",
                    "severity": "danger",
                    "message": f"오류 상태 인스턴스 {error_count}개",
                    "count": error_count,
                }
            )

    # 컴퓨트 쿼터 경고 — nested legacy source 해석과 wire type을 유지한다.
    if isinstance(compute_limits, dict):
        for key, label in (("instances", "인스턴스"), ("cores", "vCPU"), ("ram", "RAM")):
            q = compute_limits.get(key, {})
            if isinstance(q, dict):
                n = _legacy_quota_notification(key, label, q)
                if n:
                    notifications.append(n)

    if isinstance(volume_limits, dict):
        q = volume_limits.get("gigabytes", {})
        if isinstance(q, dict):
            n = _legacy_quota_notification("gigabytes", "스토리지(GB)", q)
            if n:
                notifications.append(n)

    return {"notifications": notifications}
