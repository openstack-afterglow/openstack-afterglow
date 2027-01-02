from __future__ import annotations

import asyncio
import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

import httpx
from anyio import CancelScope
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator
from redis.exceptions import LockNotOwnedError

from app.api import space_deps
from app.api.common.activity_recorder import rec
from app.api.common.admin_resource_scope import (
    AdminResourceScope,
    admin_resource_scope,
    domain_totals,
    field,
    inventory_directory,
    page,
)
from app.api.common.errors import public_service_error
from app.api.deps import (
    CacheMode,
    cache_mode,
    get_admin_os_conn,
    get_os_conn,
    get_token_info,
    require_admin,
    run_with_admin_connection,
)
from app.api.storage.volumes import (
    AcceptVolumeTransferRequest,
    CreateVolumeTransferRequest,
    VolumeTransferRoute,
    _invalidate_transfer_accept,
    _transfer_call,
)
from app.config import get_settings
from app.models.compute import HighPerformanceReason, InstanceNameRequest
from app.models.storage import (
    AdminNetworkDetail,
    AdminSubnetDetail,
    AdminTopologyData,
    AdminUpdateSubnetRequest,
    FileStorageDeleteDiagnostic,
    FileStorageForceDeleteResult,
    FileStorageInfo,
    TopologyInstance,
    VolumeDeleteDiagnostic,
    VolumeDeleteRecoveryResult,
)
from app.services import (
    high_performance,
    hypervisor_removal,
    hypervisor_review,
    instance_recovery,
    instance_usage,
    library_builder,
    manila,
    native_telemetry,
    neutron,
    nova,
    nova_hosts,
    trove,
    volume_delete_recovery,
    volume_transfers,
    vpn_reserved_ranges,
)
from app.services import libraries as lib_svc
from app.services.cache import (
    _get_redis,
    cached_call,
    cached_call_stale_while_revalidate,
    invalidate,
    ttl_fast,
    ttl_normal,
)
from app.services.cache import invalidation as cache_invalidation
from app.services.flavor_presentation import canonical_cpu_display_name
from app.services.gpu_resident_volume_loans import assert_not_borrowed
from app.services.keystone import get_drover_proxy
from app.services.managed_address import user_addresses
from app.services.octavia import TopologyLoadBalancersUnavailable, get_topology_lbs

# FastAPI-free 인벤토리 유틸리티로 이동됨 — admin.py 내부 호출 + 하위 호환 재export.
from app.services.openstack_inventory import _fetch_hypervisors_raw, list_servers_complete
from app.services.parallel import run_parallel
from app.services.service_versions import ServiceVersions, observe_service_versions
from app.utils.version import read_app_version

if TYPE_CHECKING:
    import openstack

    from app.services.swift import AccountContainerCount

_logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/file-storage", response_model=list[FileStorageInfo], dependencies=[Depends(require_admin)])
async def list_admin_file_storages(
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    scope: AdminResourceScope = Depends(admin_resource_scope),
):
    """모든 Union 관련 파일 스토리지 목록 (prebuilt + dynamic)."""
    return scope.filter(await asyncio.to_thread(manila.list_file_storages, conn))


@router.post("/file-storage/build", status_code=202, dependencies=[Depends(require_admin)])
async def trigger_build(
    library_id: str,
    auto_install: bool = Query(False, description="Cloud-init VM으로 자동 패키지 설치"),
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """
    사전 빌드 파일 스토리지 생성 트리거.
    auto_install=true: Cloud-init VM으로 자동 패키지 설치 (빌더 설정 필요)
    auto_install=false: 빈 파일 스토리지 생성만 (수동 설치 필요)
    """
    settings = get_settings()
    try:
        lib = lib_svc.get_by_id(library_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"알 수 없는 라이브러리: {library_id}")

    existing = manila.list_file_storages(
        conn,
        metadata_filter={
            "union_type": "prebuilt",
            "union_library": library_id,
        },
    )
    if existing:
        raise HTTPException(status_code=409, detail=f"이미 존재하는 사전 빌드 파일 스토리지: {existing[0].id}")

    if auto_install:
        from sqlalchemy.exc import SQLAlchemyError

        try:
            result = await library_builder.queue_build(library_id)
            return result
        except RuntimeError as e:
            msg = str(e)
            status_code = 409 if "이미" in msg else 503
            raise HTTPException(status_code=status_code, detail=msg)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except SQLAlchemyError as exc:
            raise HTTPException(status_code=503, detail="빌드 DB를 사용할 수 없습니다") from exc

    file_storage = manila.create_file_storage(
        conn,
        name=f"union-prebuilt-{library_id}",
        size_gb=20,
        share_network_id=settings.os_manila_share_network_id,
        share_type=settings.os_manila_share_type,
        metadata={
            "union_type": "prebuilt",
            "union_library": library_id,
            "union_version": lib.version,
            "union_status": "building",
        },
    )
    return {"file_storage_id": file_storage.id, "status": "building", "library": library_id}


@router.get("/file-storage/builds", dependencies=[Depends(require_admin)])
async def list_active_builds():
    """Return persisted build status without a process-local fallback."""
    from sqlalchemy import select

    from app.database import get_session_factory
    from app.models.db import LibraryBuild

    factory = get_session_factory()
    if factory is None:
        raise HTTPException(status_code=503, detail="DB가 초기화되지 않았습니다")
    try:
        async with factory() as session:
            rows = (
                (await session.execute(select(LibraryBuild).order_by(LibraryBuild.created_at.desc()).limit(20)))
                .scalars()
                .all()
            )
            return [
                {
                    "id": row.id,
                    "library_id": row.library_id,
                    "file_storage_id": row.file_storage_id,
                    "server_id": row.server_id,
                    "status": row.status,
                    "progress_step": row.progress_step,
                    "progress_pct": row.progress_pct,
                    "error_message": row.error_message,
                    "started_at": row.started_at.isoformat() + "Z" if row.started_at else None,
                    "completed_at": row.completed_at.isoformat() + "Z" if row.completed_at else None,
                }
                for row in rows
            ]
    except Exception as exc:
        raise HTTPException(status_code=503, detail="빌드 DB를 조회할 수 없습니다") from exc


# ---------------------------------------------------------------------------
# 관리자 전용 엔드포인트
# ---------------------------------------------------------------------------


def _overview_number(value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError("Invalid overview inventory quantity")
    return value


def _fetch_overview_hypervisors(conn) -> dict:
    """Nova allocation/inventory counters, not measured guest utilization."""
    data = _fetch_hypervisors_raw(conn, strict=True)
    return {
        "host_count": len(data),
        "used_vcpus": sum(_overview_number(h.get("vcpus_used")) for h in data),
        "total_ram_mb": sum(_overview_number(h.get("memory_mb")) for h in data),
        "used_ram_mb": sum(_overview_number(h.get("memory_mb_used")) for h in data),
        "running_vms": sum(_overview_number(h.get("running_vms")) for h in data),
        "total_vcpus": sum(_overview_number(h.get("vcpus")) for h in data),
    }


def _fetch_overview_disk(conn) -> dict:
    """Keep each source independently known; never turn a failed read into zero."""
    from app.services.cinder import list_storage_pools
    from app.services.glance import get_total_image_bytes

    result = {"total_disk": None, "volume_gb": None, "image_gb": None, "used_disk": None}
    try:
        result["total_disk"] = round(
            sum(_overview_number(p["total_capacity_gb"]) for p in list_storage_pools(conn, strict=True)), 2
        )
    except Exception:
        _logger.warning("Overview pool capacity unavailable", exc_info=True)
    try:
        result["volume_gb"] = round(
            sum(_overview_number(v.size) for v in conn.block_storage.volumes(all_projects=True)), 2
        )
    except Exception:
        _logger.warning("Overview provisioned volume capacity unavailable", exc_info=True)
    try:
        result["image_gb"] = round(get_total_image_bytes(conn, strict=True) / (1024**3), 2)
    except Exception:
        _logger.warning("Overview image bytes unavailable", exc_info=True)
    if result["volume_gb"] is not None and result["image_gb"] is not None:
        result["used_disk"] = round(result["volume_gb"] + result["image_gb"], 2)
    return result


def _fetch_overview_placement(conn) -> dict:
    """Inventory totals and configured allocation-ratio capacity; not policy ceilings."""
    physical_vcpus = 0
    allowed_vcpus_total = 0
    placement_ep = conn.placement.get_endpoint().rstrip("/")
    rps_resp = conn.session.get(f"{placement_ep}/resource_providers")
    rps_resp.raise_for_status()
    rps = rps_resp.json()["resource_providers"]
    if not isinstance(rps, list):
        raise ValueError("Invalid Placement provider inventory")
    for rp in rps:
        inv_resp = conn.session.get(f"{placement_ep}/resource_providers/{rp['uuid']}/inventories")
        inv_resp.raise_for_status()
        inventories = inv_resp.json()["inventories"]
        if not isinstance(inventories, dict):
            raise ValueError("Invalid Placement inventories")
        vcpu_inv = inventories.get("VCPU")
        if vcpu_inv is None:
            continue
        inv_total = _overview_number(vcpu_inv.get("total"))
        inv_ratio = _overview_number(vcpu_inv.get("allocation_ratio"))
        physical_vcpus += inv_total
        allowed_vcpus_total += int(inv_total * inv_ratio)
    return {"physical_vcpus": physical_vcpus, "allowed_vcpus": allowed_vcpus_total}


def _fetch_overview_servers(conn) -> dict:
    """Nova 서버 목록에서 GPU 인스턴스 수 + 상태별 집계."""
    gpu_instances = 0
    instance_stats = {"total": 0, "active": 0, "shutoff": 0, "error": 0, "other": 0}
    for s in list_servers_complete(conn):
        flavor = s.get("flavor") or {}
        fname = (flavor.get("original_name") or flavor.get("id") or "").lower()
        instance_stats["total"] += 1
        st = (s.get("status") or "").upper()
        bucket = {"ACTIVE": "active", "SHUTOFF": "shutoff", "ERROR": "error"}.get(st, "other")
        instance_stats[bucket] += 1
        if "gpu" in fname and st in ("ACTIVE", "SHUTOFF", "PAUSED", "SUSPENDED", "RESIZE"):
            gpu_instances += 1
    return {"gpu_instances": gpu_instances, "instance_stats": instance_stats}


def _fetch_overview_file_storage(conn) -> int | None:
    if not get_settings().service_manila_enabled:
        return None
    return len(manila.list_file_storages(conn, all_tenants=True))


def _fetch_overview_database_instances(conn) -> int | None:
    if not get_settings().service_trove_enabled:
        return None
    from app.services.trove import list_instances_admin_all_projects

    return len(list_instances_admin_all_projects(conn))


def _fetch_overview_object_storage(conn) -> AccountContainerCount | None:
    if not get_settings().service_swift_enabled:
        return None
    from app.services.swift import count_containers_all_projects

    return count_containers_all_projects(conn)


# ---------------------------------------------------------------------------
# 통합 모니터링 카운터 — admin scope cross-project 보장
# ---------------------------------------------------------------------------


def _count_volume_snapshots(conn) -> int:
    try:
        return sum(1 for _ in conn.block_storage.snapshots(details=False, all_projects=True))
    except Exception:
        return 0


def _count_volume_backups(conn) -> int:
    try:
        return sum(1 for _ in conn.block_storage.backups(details=False, all_projects=True))
    except Exception:
        return 0


def _count_share_snapshots(conn) -> int:
    if not get_settings().service_manila_enabled:
        return 0
    try:
        return len(manila.list_share_snapshots(conn, all_tenants=True))
    except Exception:
        return 0


def _count_images(conn) -> int:
    try:
        return sum(1 for _ in conn.image.images())
    except Exception:
        return 0


def _count_subnets(conn) -> int:
    try:
        return sum(1 for _ in conn.network.subnets())
    except Exception:
        return 0


def _count_security_groups(conn) -> int:
    try:
        return sum(1 for _ in conn.network.security_groups())
    except Exception:
        return 0


def _count_load_balancers(conn) -> tuple[int, int]:
    """(total, active) 반환. Octavia 엔드포인트 부재 환경은 try/except로 자동 0."""
    try:
        lbs = list(conn.load_balancer.load_balancers())
    except Exception:
        return 0, 0
    total = len(lbs)
    active = sum(1 for lb in lbs if (getattr(lb, "provisioning_status", "") or "") == "ACTIVE")
    return total, active


def _count_database_instances_admin(conn) -> int:
    """Trove /mgmt/instances로 cross-project 합산. service flag 가드."""
    if not get_settings().service_trove_enabled:
        return 0
    try:
        from app.services.trove import list_instances_admin_all_projects

        return len(list_instances_admin_all_projects(conn))
    except Exception:
        return 0


def _count_identity_users_projects() -> tuple[int, int]:
    """admin Keystone client로 (user_count, project_count) 반환."""
    try:
        from app.services.keystone import _get_admin_ks_client

        ks = _get_admin_ks_client()
        users = len(ks.users.list())
        projects = len(ks.projects.list())
        return users, projects
    except Exception:
        return 0, 0


class OverviewCpu(BaseModel):
    total: float | None
    allowed: float | None
    used: float | None


class OverviewMemory(BaseModel):
    total: float | None
    used: float | None


class OverviewDisk(OverviewMemory):
    volumes: float | None
    images: float | None


class AdminOverviewResponse(BaseModel):
    collected_at: datetime
    unavailable_sections: list[str]
    disabled_sections: list[str]
    hypervisor_count: int | None
    running_vms: int | None
    gpu_instances: int | None
    instance_stats: dict[str, int] | None
    vcpus: OverviewCpu
    ram_gb: OverviewMemory
    disk_gb: OverviewDisk
    file_storage_count: int | None
    database_instances_count: int | None
    object_storage_containers_count: int | None
    object_storage_unreadable_accounts: int | None


@router.get("/overview", dependencies=[Depends(require_admin)], response_model=AdminOverviewResponse)
async def admin_overview(
    conn: openstack.connection.Connection = Depends(get_admin_os_conn), cm: CacheMode = Depends(cache_mode)
):
    """하이퍼바이저 및 전체 리소스 집계."""
    try:

        def _collect():
            with ThreadPoolExecutor(max_workers=8) as executor:
                f_hyp = executor.submit(_fetch_overview_hypervisors, conn)
                f_disk = executor.submit(_fetch_overview_disk, conn)
                f_cpu = executor.submit(_fetch_overview_placement, conn)
                f_srv = executor.submit(_fetch_overview_servers, conn)
                f_fs = executor.submit(_fetch_overview_file_storage, conn)
                f_db = executor.submit(_fetch_overview_database_instances, conn)
                f_os = executor.submit(_fetch_overview_object_storage, conn)

            unavailable: list[str] = []
            settings = get_settings()
            disabled = [
                name
                for name, enabled in (
                    ("file_storage", settings.service_manila_enabled),
                    ("database", settings.service_trove_enabled),
                    ("object_storage", settings.service_swift_enabled),
                )
                if not enabled
            ]

            def observed(name, future):
                try:
                    return future.result(timeout=15)
                except Exception:
                    unavailable.append(name)
                    _logger.warning("Overview %s collection failed", name, exc_info=True)
                    return None

            hyp = observed("hypervisors", f_hyp)
            disk = observed("storage", f_disk)
            cpu = observed("placement", f_cpu)
            srv = observed("instances", f_srv)
            fs = observed("file_storage", f_fs)
            db = observed("database", f_db)
            os_count = observed("object_storage", f_os)
            disk = disk or {"total_disk": None, "used_disk": None, "volume_gb": None, "image_gb": None}
            for key in ("total_disk", "volume_gb", "image_gb"):
                if disk[key] is None:
                    unavailable.append(f"storage.{key}")

            return {
                "collected_at": datetime.now(UTC).isoformat(),
                "unavailable_sections": unavailable,
                "disabled_sections": disabled,
                "hypervisor_count": hyp["host_count"] if hyp else None,
                "running_vms": hyp["running_vms"] if hyp else None,
                "gpu_instances": srv["gpu_instances"] if srv else None,
                "instance_stats": srv["instance_stats"] if srv else None,
                "vcpus": {
                    "total": cpu["physical_vcpus"] if cpu else None,
                    "allowed": cpu["allowed_vcpus"] if cpu else None,
                    "used": hyp["used_vcpus"] if hyp else None,
                },
                "ram_gb": {
                    "total": round(hyp["total_ram_mb"] / 1024, 1) if hyp else None,
                    "used": round(hyp["used_ram_mb"] / 1024, 1) if hyp else None,
                },
                "disk_gb": {
                    "total": disk["total_disk"],
                    "used": disk["used_disk"],
                    "volumes": disk["volume_gb"],
                    "images": disk["image_gb"],
                },
                "file_storage_count": fs,
                "database_instances_count": db,
                "object_storage_containers_count": os_count.container_count if os_count is not None else None,
                "object_storage_unreadable_accounts": os_count.unreadable_accounts if os_count is not None else None,
            }

        return await cached_call(
            "afterglow:admin:overview:v3", ttl_normal(), _collect, enabled=cm.enabled, refresh=cm.refresh
        )
    except Exception:
        _logger.warning("admin overview 조회 실패", exc_info=True)
        raise HTTPException(status_code=500, detail="개요 조회 실패")


def _collect_storage_block(conn) -> dict:
    """Cinder 볼륨 통계 (cross-project)."""
    try:
        vol_ep = conn.block_storage.get_endpoint()
        vol_resp = conn.session.get(
            f"{vol_ep}/volumes/detail",
            params={"all_tenants": "1", "limit": "1000"},
        )
        volumes = vol_resp.json().get("volumes", [])
        vol_by_status: dict = {}
        total_gb = 0
        for v in volumes:
            s = v.get("status", "unknown")
            vol_by_status[s] = vol_by_status.get(s, 0) + 1
            total_gb += v.get("size", 0)
        return {"volume_count": len(volumes), "volume_by_status": vol_by_status, "total_gb": total_gb}
    except Exception:
        return {"volume_count": 0, "volume_by_status": {}, "total_gb": 0}


def _collect_network_block(conn) -> dict:
    """Neutron 핵심 카운트 (cross-project)."""
    try:
        nets = list(conn.network.networks())
        routers = list(conn.network.routers())
        fips = list(conn.network.ips())
        ports = list(conn.network.ports())
        fip_active = sum(1 for f in fips if f.status == "ACTIVE")
        router_active = sum(1 for r in routers if r.status == "ACTIVE")
        return {
            "network_count": len(nets),
            "router_count": len(routers),
            "router_active": router_active,
            "floatingip_count": len(fips),
            "floatingip_active": fip_active,
            "port_count": len(ports),
        }
    except Exception:
        return {
            "network_count": 0,
            "router_count": 0,
            "router_active": 0,
            "floatingip_count": 0,
            "floatingip_active": 0,
            "port_count": 0,
        }


@router.get("/monitoring/summary", dependencies=[Depends(require_admin)])
async def get_monitoring_summary(
    response: Response,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    telemetry_conn: openstack.connection.Connection = Depends(get_os_conn),
    cm: CacheMode = Depends(cache_mode),
):
    """분야별 통합 모니터링 요약 — Compute/Storage/Network/Containers/Data Services/Identity.

    모든 카운트는 admin scope에서 cross-project 합산.
    Trove/Manila/Octavia/Swift는 service_*_enabled 플래그로 가드.
    """

    async def _collect() -> dict:
        unavailable: list[str] = []

        def observed(name, collector):
            try:
                return collector(conn)
            except Exception:
                unavailable.append(name)
                _logger.warning("Monitoring %s collection failed", name, exc_info=True)
                return None

        # 1차: 동기 SDK 호출들을 ThreadPool 병렬로 (asyncio.to_thread + gather)
        (
            hyp_data,
            srv_data,
            storage_block,
            network_block,
            file_storage_count,
            volume_snapshot_count,
            volume_backup_count,
            share_snapshot_count,
            image_count,
            subnet_count,
            security_group_count,
            lb_pair,
            db_instance_count,
            identity_pair,
        ) = await asyncio.gather(
            asyncio.to_thread(_fetch_hypervisors_raw, conn),
            asyncio.to_thread(observed, "instances", _fetch_overview_servers),
            asyncio.to_thread(_collect_storage_block, conn),
            asyncio.to_thread(_collect_network_block, conn),
            asyncio.to_thread(observed, "file_storage", _fetch_overview_file_storage),
            asyncio.to_thread(_count_volume_snapshots, conn),
            asyncio.to_thread(_count_volume_backups, conn),
            asyncio.to_thread(_count_share_snapshots, conn),
            asyncio.to_thread(_count_images, conn),
            asyncio.to_thread(_count_subnets, conn),
            asyncio.to_thread(_count_security_groups, conn),
            asyncio.to_thread(_count_load_balancers, conn),
            asyncio.to_thread(_count_database_instances_admin, conn),
            asyncio.to_thread(_count_identity_users_projects),
        )

        # Drover owns the authoritative cross-project cluster inventory.
        k3s_available = True
        try:
            clusters = await asyncio.to_thread(get_drover_proxy(telemetry_conn).admin_clusters)
        except Exception:
            clusters = []
            k3s_available = False
        k3s_total = len(clusters)
        k3s_active = sum(1 for c in clusters if (c.get("status") or "") == "ACTIVE")

        hyp_up = sum(1 for h in hyp_data if h.get("state") == "up")
        result: dict = {
            "unavailable_sections": unavailable,
            "compute": {
                "hypervisors_total": len(hyp_data),
                "hypervisors_up": hyp_up,
                "vcpus_used": sum(h.get("vcpus_used", 0) or 0 for h in hyp_data),
                "vcpus_total": sum(h.get("vcpus", 0) or 0 for h in hyp_data),
                "memory_used_mb": sum(h.get("memory_mb_used", 0) or 0 for h in hyp_data),
                "memory_total_mb": sum(h.get("memory_mb", 0) or 0 for h in hyp_data),
                "running_vms": sum(h.get("running_vms", 0) or 0 for h in hyp_data),
                "instance_stats": srv_data["instance_stats"] if srv_data is not None else None,
                "gpu_instances": srv_data["gpu_instances"] if srv_data is not None else None,
            },
            "storage": {
                **storage_block,
                "file_storage_count": file_storage_count,
                "volume_snapshot_count": volume_snapshot_count,
                "volume_backup_count": volume_backup_count,
                "share_snapshot_count": share_snapshot_count,
                "image_count": image_count,
            },
            "network": {
                **network_block,
                "subnet_count": subnet_count,
                "security_group_count": security_group_count,
                "load_balancer_count": lb_pair[0],
                "load_balancer_active": lb_pair[1],
            },
            "containers": {
                "k3s_count": k3s_total,
                "k3s_active": k3s_active,
                "k3s_available": k3s_available,
            },
            "data_services": {
                "database_instance_count": db_instance_count,
            },
            "identity": {
                "user_count": identity_pair[0],
                "project_count": identity_pair[1],
            },
        }
        return result

    response.headers["Cache-Control"] = "no-store"
    try:
        now = int(time.time())
        inventory, telemetry = await asyncio.gather(
            cached_call("afterglow:admin:monitoring", ttl_normal(), _collect, enabled=cm.enabled, refresh=cm.refresh),
            native_telemetry.system_series(conn, start_ts=now - 3600, end_ts=now, step_s=60),
        )
        # Keep measurements uncached even with the verified administrator executor.
        return {**inventory, "telemetry": telemetry}
    except Exception:
        _logger.warning("monitoring summary 조회 실패", exc_info=True)
        raise HTTPException(status_code=500, detail="모니터링 요약 조회 실패")


def _collect_hypervisors(conn) -> list[dict]:
    data = _fetch_hypervisors_raw(conn)
    # The rows are cached, so the page can only tell their real age from the read time stored with them.
    collected_at = datetime.now(UTC).isoformat()
    # Placement API에서 allocation_ratio 수집 (root RP만)
    ratios: dict[str, dict] = {}
    try:
        placement_ep = conn.placement.get_endpoint()
        rps_resp = conn.session.get(f"{placement_ep}/resource_providers")
        for rp in rps_resp.json().get("resource_providers", []):
            if rp.get("parent_provider_uuid"):  # child RP(GPU 등) 건너뜀
                continue
            inv_resp = conn.session.get(f"{placement_ep}/resource_providers/{rp['uuid']}/inventories")
            invs = inv_resp.json().get("inventories", {})
            ratios[rp["uuid"]] = {
                "vcpu": invs.get("VCPU", {}).get("allocation_ratio", 1.0),
                "memory": invs.get("MEMORY_MB", {}).get("allocation_ratio", 1.0),
            }
    except Exception:
        _logger.warning("Placement allocation_ratio 조회 실패", exc_info=True)
    return [
        {
            "id": h.get("id", ""),
            "name": h.get("hypervisor_hostname", ""),
            # host-health names compute nodes by this Nova service host and probes this host_ip;
            # hypervisor_hostname may be the full name while the service host is the short one.
            "service_host": (h.get("service") or {}).get("host"),
            "host_ip": h.get("host_ip"),
            "collected_at": collected_at,
            "state": h.get("state", ""),
            "status": h.get("status", ""),
            "disabled_reason": (h.get("service") or {}).get("disabled_reason"),
            "hypervisor_type": h.get("hypervisor_type", ""),
            "vcpus": h.get("vcpus", 0) or 0,
            "vcpus_used": h.get("vcpus_used", 0) or 0,
            "vcpus_allowed": int((h.get("vcpus", 0) or 0) * ratios.get(h.get("id", ""), {}).get("vcpu", 1.0)),
            "memory_size_mb": h.get("memory_mb", 0) or 0,
            "memory_used_mb": h.get("memory_mb_used", 0) or 0,
            "memory_allowed_mb": int((h.get("memory_mb", 0) or 0) * ratios.get(h.get("id", ""), {}).get("memory", 1.0)),
            "local_disk_gb": h.get("local_gb", 0) or 0,
            "local_disk_used_gb": h.get("local_gb_used", 0) or 0,
            "running_vms": h.get("running_vms", 0) or 0,
            "cpu_model": nova.extract_cpu_model(h),
        }
        for h in data
    ]


async def _collect_hypervisors_in_background() -> list[dict]:
    return await run_with_admin_connection(_collect_hypervisors)


@router.get("/hypervisors", dependencies=[Depends(require_admin)])
async def list_hypervisors(
    conn: openstack.connection.Connection = Depends(get_admin_os_conn), cm: CacheMode = Depends(cache_mode)
):
    """컴퓨트 하이퍼바이저 목록.

    Every administrator sees the same snapshot, so it is served for one more ``ttl_normal()`` after
    it goes stale while a background call renews it; a page polling at the cache TTL no longer waits
    for the Nova/Placement round trips whenever the entry has just expired.
    """
    try:
        return await cached_call_stale_while_revalidate(
            "afterglow:admin:hypervisors",
            ttl_normal(),
            lambda: _collect_hypervisors(conn),
            background=_collect_hypervisors_in_background,
            stale_ttl=ttl_normal(),
            enabled=cm.enabled,
            refresh=cm.refresh,
        )
    except Exception:
        _logger.warning("hypervisors 조회 실패", exc_info=True)
        raise HTTPException(status_code=500, detail="하이퍼바이저 조회 실패")


async def _invalidate_host_caches():
    await invalidate("afterglow:admin:hypervisors*")
    await invalidate("afterglow:admin:monitoring*")
    await invalidate("afterglow:admin:overview*")
    await invalidate("afterglow:admin:services*")


@router.post("/hypervisors/{hypervisor_id}/removal-check", dependencies=[Depends(require_admin)])
async def check_hypervisor_removal(
    hypervisor_id: str,
    response: Response,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    token_info: dict = Depends(get_token_info),
):
    """Read uncached host evidence; only a safe snapshot gets a one-use approval."""
    response.headers["Cache-Control"] = "no-store"
    try:
        async with hypervisor_review.host_operation_lock(conn, hypervisor_id) as lease:
            report = await hypervisor_review.host_work(hypervisor_removal.inspect_host, conn, hypervisor_id)
            await hypervisor_review.enrich_uptime(conn, report)
            await lease.assert_owned()
            ticket, expires = None, None
            if report["eligible"]:
                ticket, expires = await hypervisor_review.issue_review(
                    conn, token_info, report, hypervisor_removal.review_fingerprint(report)
                )
    except HTTPException:
        raise
    except Exception:
        _logger.warning("하이퍼바이저 제거 점검 실패: %s", hypervisor_id, exc_info=True)
        raise HTTPException(status_code=502, detail="Nova·Placement 제거 점검을 완료할 수 없습니다") from None
    await rec(
        token_info,
        conn,
        resource_type="hypervisor",
        action="hypervisor.removal_check",
        resource_id=hypervisor_id,
        resource_name=report["hostname"],
        extra={"checked_at": report["checked_at"], "eligible": report["eligible"], "checks": report["checks"]},
    )
    return {"report": report, "review_token": ticket, "expires_at": expires}


class HypervisorRemovalRequest(BaseModel):
    review_token: str = Field(min_length=32, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    confirm_hostname: str = Field(min_length=1, max_length=255)
    reason: str = Field(min_length=1, max_length=1000)
    reviewed_metadata: bool = Field(strict=True)
    compute_stopped: bool = Field(strict=True)


@router.post("/hypervisors/{hypervisor_id}/remove", dependencies=[Depends(require_admin)])
async def remove_hypervisor(
    hypervisor_id: str,
    req: HypervisorRemovalRequest,
    response: Response,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    token_info: dict = Depends(get_token_info),
):
    """Remove only a reviewed, empty, stopped Nova compute registration."""
    response.headers["Cache-Control"] = "no-store"
    if not req.reviewed_metadata or not req.compute_stopped or not req.reason.strip():
        raise HTTPException(
            status_code=422, detail="메타데이터 검토·실제 nova-compute 중지 확인과 제거 사유가 필요합니다"
        )
    review, report, result = None, None, None
    failure = None
    mutation_attempted = False
    try:
        async with hypervisor_review.host_operation_lock(conn, hypervisor_id) as lease:
            review = await hypervisor_review.consume_review(conn, token_info, hypervisor_id, req.review_token)
            if req.confirm_hostname != review["hostname"]:
                raise HTTPException(status_code=409, detail="입력한 호스트명이 점검 대상과 일치하지 않습니다")
            report = await hypervisor_review.host_work(hypervisor_removal.inspect_host, conn, hypervisor_id)
            if not report["eligible"]:
                raise HTTPException(
                    status_code=409, detail="호스트에 제거 차단 조건이 있습니다. 최신 메타데이터를 다시 점검하세요"
                )
            if (
                report["hostname"] != req.confirm_hostname
                or report["service"]["id"] != review["service_id"]
                or hypervisor_removal.review_fingerprint(report) != review["fingerprint"]
            ):
                raise HTTPException(
                    status_code=409, detail="점검 이후 호스트 메타데이터가 변경되었습니다. 다시 점검·승인하세요"
                )
            await lease.assert_owned()
            await rec(
                token_info,
                conn,
                resource_type="hypervisor",
                action="hypervisor.remove",
                status="started",
                resource_id=hypervisor_id,
                resource_name=report["hostname"],
                extra={
                    "reason": req.reason.strip(),
                    "service_id": report["service"]["id"],
                    "reviewed_at": review["checked_at"],
                    "reviewed_checks": review["checks"],
                    "fresh_checked_at": report["checked_at"],
                    "fresh_checks": report["checks"],
                    "reviewed_metadata": True,
                    "compute_stopped": True,
                },
            )
            await lease.assert_owned()
            hypervisor_review.assert_review_current(review)

            def _delete():
                deletion = conn.session.delete(
                    f"{conn.compute.get_endpoint()}/os-services/{report['service']['id']}",
                    headers=nova_hosts.NOVA_HOST_HEADERS,
                )
                deletion.raise_for_status()
                if deletion.status_code != 204:
                    raise HTTPException(status_code=502, detail="Nova 제거 응답을 확인할 수 없습니다")

            mutation_attempted = True
            await hypervisor_review.host_work(_delete)
            try:
                result = await hypervisor_review.host_work(hypervisor_removal.verify_removal, conn, report)
            except Exception:
                _logger.warning("하이퍼바이저 제거 후 검증 실패: %s", hypervisor_id, exc_info=True)
                result = {
                    "status": "removal_unverified",
                    "verified": False,
                    "hypervisor_id": hypervisor_id,
                    "hostname": report["hostname"],
                    "service_id": report["service"]["id"],
                    "detail": "Nova 제거는 접수되었지만 잔여 등록 상태를 검증하지 못했습니다. 수동 확인하세요",
                    "checks": [
                        {
                            "code": "verification",
                            "label": "제거 후 검증",
                            "state": "unknown",
                            "detail": "Nova·Placement 잔여 등록 조회 실패",
                        }
                    ],
                }
            return result
    except HTTPException as exc:
        failure = exc.detail
        raise
    except Exception as exc:
        upstream_status = getattr(exc, "status_code", None) or getattr(
            getattr(exc, "response", None), "status_code", None
        )
        failure = (
            "Nova가 호스트 제거를 거부했습니다. 남은 인스턴스·이주 작업을 다시 확인하세요"
            if upstream_status == 409
            else "Nova 호스트 제거 또는 최신 상태 조회 실패. 재요청 전에 등록 상태를 확인하세요"
        )
        _logger.warning("하이퍼바이저 제거 실패: %s", hypervisor_id, exc_info=True)
        raise HTTPException(status_code=409 if upstream_status == 409 else 502, detail=failure) from None
    finally:
        with CancelScope(shield=True):
            if mutation_attempted:
                try:
                    await _invalidate_host_caches()
                    await invalidate("afterglow:admin:gpu*")
                except Exception:
                    _logger.warning("하이퍼바이저 제거 후 캐시 무효화 실패: %s", hypervisor_id, exc_info=True)
            await rec(
                token_info,
                conn,
                resource_type="hypervisor",
                action="hypervisor.remove",
                status="success" if result and result["verified"] else "failed",
                resource_id=hypervisor_id,
                resource_name=report["hostname"] if report else None,
                error_message=failure or (result["detail"] if result and not result["verified"] else None),
                extra={
                    "reason": req.reason.strip(),
                    "mutation_attempted": mutation_attempted,
                    "reviewed_at": review["checked_at"] if review else None,
                    "reviewed_checks": review["checks"] if review else None,
                    "fresh_checks": report["checks"] if report else None,
                    "result": result,
                },
            )


class HypervisorSchedulingRequest(BaseModel):
    status: Literal["enabled", "disabled"]
    reason: str | None = None


@router.put("/hypervisors/{hypervisor_id}/service", dependencies=[Depends(require_admin)])
async def set_hypervisor_scheduling(
    hypervisor_id: str,
    req: HypervisorSchedulingRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """Change only this hypervisor's verified nova-compute scheduling status."""
    if req.status == "disabled" and not (req.reason or "").strip():
        raise HTTPException(status_code=422, detail="비활성화 사유가 필요합니다")

    def _update():
        hypervisor = nova_hosts.get_hypervisor(conn, hypervisor_id)
        service = nova_hosts.get_compute_service(conn, hypervisor)
        endpoint = conn.compute.get_endpoint()
        body = {"status": req.status}
        if req.status == "disabled":
            body["disabled_reason"] = req.reason.strip()
        if lease.lost:
            raise HTTPException(status_code=409, detail="호스트 작업 잠금을 잃었습니다")
        response = conn.session.put(
            f"{endpoint}/os-services/{service['id']}", json=body, headers=nova_hosts.NOVA_HOST_HEADERS
        )
        response.raise_for_status()
        updated = response.json()["service"]
        return {
            "id": hypervisor_id,
            "service_id": service["id"],
            "service_host": service["host"],
            "status": updated["status"],
            "disabled_reason": updated.get("disabled_reason"),
        }

    try:
        async with hypervisor_review.host_operation_lock(conn, hypervisor_id) as lease:
            await lease.assert_owned()
            result = await hypervisor_review.host_work(_update)
    except HTTPException:
        raise
    except Exception:
        _logger.warning("하이퍼바이저 스케줄링 변경 실패", exc_info=True)
        raise HTTPException(status_code=502, detail="Nova 스케줄링 변경 실패") from None
    await _invalidate_host_caches()
    return result


def _source_ready(hypervisor: dict, service: dict, mode: str) -> bool:
    state = "up" if mode == "migrate" else "down"
    if hypervisor.get("state") != state or service.get("state", state) != state:
        return False
    # An operational host must be disabled before migrations are dispatched.
    # A failed, positively fenced host can be evacuated regardless of its
    # previous scheduling setting (which may still be enabled after failure).
    return mode == "evacuate" or (hypervisor.get("status") == "disabled" and service.get("status") == "disabled")


def _planned_relocation(conn, host: str, servers: list[dict], mode: str) -> dict[str, dict]:
    from app.services import nova as nova_service
    from app.services.flavor_eligibility import parse_gpu_demand
    from app.services.gpu_inventory import (
        build_alias_to_device_name_map,
        is_gpu_flavor,
        normalize_gpu_alias,
    )
    from app.services.host_relocation import collect_host_capacities, plan_relocation

    supported_statuses = ("ACTIVE", "SHUTOFF", "ERROR") if mode == "evacuate" else ("ACTIVE", "SHUTOFF")
    flavor_ids = {
        str((server.get("flavor") or {}).get("id") or "")
        for server in servers
        if server.get("status") in supported_statuses
    }
    flavor_catalog = {}
    for flavor_id in sorted(flavor_ids - {""}):
        flavor = conn.compute.get_flavor(flavor_id)
        flavor_catalog[flavor_id] = {
            "vcpus": flavor.vcpus,
            "ram": flavor.ram,
            "disk": flavor.disk,
            # Local ephemeral disk is claimed as DISK_GB even for volume-backed servers.
            "ephemeral": getattr(flavor, "ephemeral", 0) or 0,
            "extra_specs": nova_service.flavor_extra_specs(conn.compute, flavor),
        }
    alias_map = build_alias_to_device_name_map()
    workloads = []
    for server in servers:
        flavor = server.get("flavor") or {}
        flavor_id = str(flavor.get("id") or "")
        catalog_flavor = flavor_catalog.get(flavor_id)
        if catalog_flavor:
            flavor = {"id": flavor_id, **catalog_flavor}
        status = server.get("status", "")
        workload = {
            "id": server["id"],
            "status": status,
            "vcpus": int(flavor.get("vcpus", 0) or 0),
            "memory_mb": int(flavor.get("ram", 0) or 0),
            # Volume-backed servers (empty image) boot from Cinder; Nova claims no local DISK_GB.
            "disk_gb": (int(flavor.get("disk", 0) or 0) if server.get("image") else 0)
            + int(flavor.get("ephemeral", 0) or 0),
            "gpus": {},
        }
        if status not in (("ACTIVE", "SHUTOFF", "ERROR") if mode == "evacuate" else ("ACTIVE", "SHUTOFF")):
            workload["unsupported"] = "unsupported_state"
        elif not workload["vcpus"] or not workload["memory_mb"]:
            workload["unsupported"] = "resource_demand_unavailable"
        elif is_gpu_flavor(flavor):
            for alias, count in parse_gpu_demand(flavor).items():
                if alias == "GPU":
                    workload["unsupported"] = "gpu_type_unknown"
                    break
                device = alias_map.get(alias) or alias_map.get(normalize_gpu_alias(alias).lower())
                if not device:
                    workload["unsupported"] = "gpu_type_unknown"
                    break
                workload["gpus"][device] = workload["gpus"].get(device, 0) + count
        workloads.append(workload)
    if not any(not item.get("unsupported") for item in workloads):
        return {row["id"]: row for row in plan_relocation(workloads, [], mode=mode)}
    capacities, cpu_models = collect_host_capacities(conn, source_host=host)
    return {
        row["id"]: row
        for row in plan_relocation(workloads, capacities, mode=mode, source_cpu_model=cpu_models.get(host))
    }


_RELOCATION_PROGRESS_LIMIT = 200
_MIGRATION_LIST_HEADERS = {"OpenStack-API-Version": "compute 2.59"}
_FAILED_MIGRATION_STATUSES = frozenset({"error", "failed", "cancelled"})
# Nova and Afterglow clocks are NTP-synced; tolerate small skew around the request time.
_MIGRATION_SINCE_SKEW_S = 5


def _relocation_phase(server: dict | None, source_host: str, migration: dict | None = None) -> dict:
    """Classify one relocated server from a fresh Nova read; acceptance is not completion.

    ``migration`` is the newest migration record created after the relocate request. Nova
    rolls many failures back to ACTIVE on the source host with no task, so only that record
    distinguishes a failed move from a request still waiting to start.
    """
    if server is None:
        return {"phase": "unknown", "host": None, "status": None}
    status = server.get("status")
    host = server.get("OS-EXT-SRV-ATTR:host")
    task = server.get("OS-EXT-STS:task_state")
    if status == "ERROR":
        phase = "failed"
    elif status == "VERIFY_RESIZE":
        phase = "needs_confirm"
    elif host and host != source_host and task is None and status in ("ACTIVE", "SHUTOFF"):
        phase = "completed"
    elif (
        host == source_host
        and task is None
        and migration is not None
        and str(migration.get("status") or "").lower() in _FAILED_MIGRATION_STATUSES
    ):
        phase = "failed"
    else:
        phase = "pending"
    return {"phase": phase, "host": host, "status": status}


def _parse_nova_time(value) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _latest_migration_since(conn, endpoint: str, server_id: str, since: datetime) -> dict | None:
    response = conn.session.get(
        f"{endpoint}/os-migrations",
        params={"instance_uuid": server_id},
        headers=_MIGRATION_LIST_HEADERS,
    )
    response.raise_for_status()
    floor = since.timestamp() - _MIGRATION_SINCE_SKEW_S
    recent = [
        (created, record)
        for record in response.json().get("migrations", [])
        if (created := _parse_nova_time(record.get("created_at"))) is not None and created.timestamp() >= floor
    ]
    return max(recent, key=lambda item: item[0])[1] if recent else None


def _collect_relocation_progress(conn, source_host: str, ids: list[str], since: datetime | None) -> dict[str, dict]:
    endpoint = conn.compute.get_endpoint()
    progress = {}
    for server_id in ids:
        try:
            response = conn.session.get(f"{endpoint}/servers/{server_id}", headers=nova_hosts.NOVA_HOST_HEADERS)
            response.raise_for_status()
            server = response.json()["server"]
        except Exception:
            progress[server_id] = _relocation_phase(None, source_host)
            continue
        migration = None
        if (
            since is not None
            and server.get("OS-EXT-SRV-ATTR:host") == source_host
            and server.get("OS-EXT-STS:task_state") is None
            and server.get("status") not in ("ERROR", "VERIFY_RESIZE")
        ):
            try:
                migration = _latest_migration_since(conn, endpoint, server_id, since)
            except Exception:
                migration = None
        progress[server_id] = _relocation_phase(server, source_host, migration)
    return progress


@router.get("/relocation-progress", dependencies=[Depends(require_admin)])
async def get_relocation_progress(
    response: Response,
    source_host: str = Query(..., min_length=1),
    ids: list[str] = Query(..., min_length=1, max_length=_RELOCATION_PROGRESS_LIMIT),
    since: datetime | None = Query(
        None, description="Relocate request time (`requested_at`); enables rollback detection"
    ),
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """Per-instance relocation progress after host drain or evacuation (fresh Nova read each call)."""
    response.headers["Cache-Control"] = "no-store"
    if since is not None and since.tzinfo is None:
        since = since.replace(tzinfo=UTC)
    return {"items": await asyncio.to_thread(_collect_relocation_progress, conn, source_host, ids, since)}


class HypervisorRelocateRequest(BaseModel):
    mode: Literal["migrate", "evacuate"]
    fenced: bool = False


@router.post("/hypervisors/{hypervisor_id}/relocate", dependencies=[Depends(require_admin)])
async def relocate_hypervisor_servers(
    hypervisor_id: str,
    req: HypervisorRelocateRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """Submit per-server Nova requests; never represent a request as completed migration."""

    def _request():
        hypervisor = nova_hosts.get_hypervisor(conn, hypervisor_id)
        service = nova_hosts.get_compute_service(conn, hypervisor)
        if not _source_ready(hypervisor, service, req.mode):
            raise HTTPException(status_code=409, detail="소스 호스트 상태 또는 스케줄링 상태가 올바르지 않습니다")
        if req.mode == "evacuate" and not req.fenced:
            raise HTTPException(status_code=400, detail="장애 호스트의 격리 확인이 필요합니다")

        host = service["host"]
        endpoint = conn.compute.get_endpoint()
        result = {
            "source_host": host,
            "mode": req.mode,
            "requested_at": datetime.now(UTC).isoformat(),
            "items": [],
        }
        # Fully enumerate before dispatch; a failed page must not cause a partial batch.
        servers = list(nova_hosts.host_servers(conn, host))
        # A long paginated scan can outlive a scheduling or host-state change.
        current = nova_hosts.get_hypervisor(conn, hypervisor_id)
        current_service = nova_hosts.get_compute_service(conn, current)
        if (
            not _source_ready(current, current_service, req.mode)
            or current_service.get("host") != host
            or current_service.get("id") != service["id"]
        ):
            raise HTTPException(status_code=409, detail="목록 조회 중 소스 호스트 상태가 변경되었습니다")
        if lease.lost:
            raise HTTPException(status_code=409, detail="호스트 작업 잠금을 잃었습니다")
        plans = _planned_relocation(conn, host, servers, req.mode)
        for item in servers:
            server_id = item["id"]
            entry = {"id": server_id, "name": item.get("name", "")}
            plan = plans[server_id]
            if plan["outcome"] == "skipped":
                result["items"].append({**entry, "action": None, "outcome": "skipped", "detail": plan["reason"]})
                continue
            if lease.lost:
                result["items"].append(
                    {
                        **entry,
                        "action": None,
                        "outcome": "skipped",
                        "detail": "호스트 작업 잠금을 잃어 요청하지 않았습니다",
                    }
                )
                continue
            action_name = None
            try:
                response = conn.session.get(f"{endpoint}/servers/{server_id}", headers=nova_hosts.NOVA_HOST_HEADERS)
                response.raise_for_status()
                server = response.json()["server"]
                if lease.lost:
                    result["items"].append(
                        {
                            **entry,
                            "action": None,
                            "outcome": "skipped",
                            "detail": "호스트 작업 잠금을 잃어 요청하지 않았습니다",
                        }
                    )
                    continue
                if server.get("id") != server_id or server.get("OS-EXT-SRV-ATTR:host") != host:
                    result["items"].append(
                        {**entry, "action": None, "outcome": "skipped", "detail": "소스 호스트에서 이동되었습니다"}
                    )
                    continue
                if server.get("status") != item.get("status"):
                    result["items"].append(
                        {
                            **entry,
                            "action": None,
                            "outcome": "skipped",
                            "detail": "계획 후 인스턴스 상태가 변경되었습니다",
                        }
                    )
                    continue
                action_name = plan["action"]
                target_host = plan["target_host"]
                if req.mode == "migrate":
                    if action_name == "live-migrate":
                        nova.live_migrate_server(conn, server_id, host=target_host)
                    else:
                        nova.cold_migrate_server(conn, server_id, host=target_host)
                else:
                    action = conn.session.post(
                        f"{endpoint}/servers/{server_id}/action",
                        json={"evacuate": {"host": target_host}},
                        headers=nova_hosts.NOVA_HOST_HEADERS,
                    )
                    action.raise_for_status()
                result["items"].append(
                    {
                        **entry,
                        "action": action_name,
                        "outcome": "requested",
                        "detail": (
                            "CPU 모델이 달라 콜드 마이그레이션; " if plan["reason"] == "cpu_model_mismatch" else ""
                        )
                        + f"대상 {target_host}; Nova 요청 접수, 완료되지 않음",
                    }
                )
            except Exception:
                _logger.warning("호스트 인스턴스 이주 요청 거부: %s", server_id, exc_info=True)
                result["items"].append(
                    {**entry, "action": action_name, "outcome": "failed", "detail": "Nova 이주 요청 실패"}
                )
        return result

    try:
        async with hypervisor_review.host_operation_lock(conn, hypervisor_id) as lease:
            await lease.assert_owned()
            result = await hypervisor_review.host_work(_request)
    except HTTPException:
        raise
    except Exception:
        _logger.warning("호스트 이주 준비 실패", exc_info=True)
        raise HTTPException(status_code=502, detail="Nova 호스트 또는 서버 목록 조회 실패") from None
    if any(item["outcome"] == "requested" for item in result["items"]):
        await _invalidate_host_caches()
    return result


def _server_flavor_display_name(flavor):
    """Display only a CPU flavor proven by this server's native snapshot."""
    if not isinstance(flavor, dict):
        return None
    return canonical_cpu_display_name(
        flavor.get("original_name"), flavor.get("vcpus"), flavor.get("ram"), flavor.get("extra_specs")
    )


@router.get("/hypervisors/{hypervisor_id}", dependencies=[Depends(require_admin)])
async def get_hypervisor_detail(hypervisor_id: str, conn: openstack.connection.Connection = Depends(get_admin_os_conn)):
    """하이퍼바이저 상세 정보 + 해당 호스트의 VM 목록."""
    try:

        def _get():
            endpoint = conn.compute.get_endpoint()
            h = nova_hosts.get_hypervisor(conn, hypervisor_id)
            svc = nova_hosts.get_compute_service(conn, h)
            hostname = h.get("hypervisor_hostname", "")
            directory = inventory_directory(conn)
            host_servers = [
                s for s in nova_hosts.host_servers(conn, svc["host"]) if s.get("OS-EXT-SRV-ATTR:host") == svc["host"]
            ]
            flavors = {}
            if any(not (s.get("flavor") or {}).get("original_name") for s in host_servers):
                try:
                    flavors = {f.id: f.name for f in conn.compute.flavors(details=True, is_public=None)}
                except Exception:
                    _logger.debug("Hypervisor flavor names unavailable; retaining native IDs", exc_info=True)
            servers = [
                {
                    "id": s.get("id", ""),
                    "name": s.get("name", ""),
                    "status": s.get("status", ""),
                    **directory.owner(s),
                    "flavor_id": (s.get("flavor") or {}).get("id"),
                    "flavor_name": (s.get("flavor") or {}).get("original_name")
                    or flavors.get((s.get("flavor") or {}).get("id")),
                    "flavor_display_name": _server_flavor_display_name(s.get("flavor")),
                    "flavor": (s.get("flavor") or {}).get("original_name")
                    or flavors.get((s.get("flavor") or {}).get("id"))
                    or (s.get("flavor") or {}).get("id")
                    or "",
                }
                for s in host_servers
            ]
            # uptime 조회
            uptime_str = ""
            host_time_str = ""
            try:
                ut_resp = conn.session.get(
                    f"{endpoint}/os-hypervisors/{hypervisor_id}/uptime",
                    headers={"OpenStack-API-Version": "compute 2.53"},
                )
                ut_resp.raise_for_status()
                ut_data = ut_resp.json().get("hypervisor", {})
                uptime_str = ut_data.get("uptime", "")
                host_time_str = ut_data.get("host_time", "")
            except Exception:
                pass
            # Placement에서 allocation_ratio 조회
            vcpu_ratio = 1.0
            mem_ratio = 1.0
            try:
                placement_ep = conn.placement.get_endpoint()
                inv_resp = conn.session.get(f"{placement_ep}/resource_providers/{hypervisor_id}/inventories")
                invs = inv_resp.json().get("inventories", {})
                vcpu_ratio = invs.get("VCPU", {}).get("allocation_ratio", 1.0)
                mem_ratio = invs.get("MEMORY_MB", {}).get("allocation_ratio", 1.0)
            except Exception:
                pass
            vcpus_total = h.get("vcpus", 0) or 0
            mem_total = h.get("memory_mb", 0) or 0
            return {
                "id": h.get("id", ""),
                "hypervisor_hostname": hostname,
                "state": h.get("state", ""),
                "status": svc["status"],
                "disabled_reason": svc.get("disabled_reason"),
                "hypervisor_type": h.get("hypervisor_type", ""),
                "hypervisor_version": h.get("hypervisor_version", 0),
                "host_ip": h.get("host_ip", ""),
                "host_time": host_time_str,
                "uptime": uptime_str,
                "service_host": svc["host"],
                "service_id": str(svc["id"]),
                "service_updated_at": svc.get("updated_at"),
                "service_state": svc.get("state"),
                "forced_down": svc.get("forced_down"),
                "vcpus": vcpus_total,
                "vcpus_used": h.get("vcpus_used", 0) or 0,
                "vcpus_allowed": int(vcpus_total * vcpu_ratio),
                "memory_mb": mem_total,
                "memory_mb_used": h.get("memory_mb_used", 0) or 0,
                "memory_allowed_mb": int(mem_total * mem_ratio),
                "local_gb": h.get("local_gb", 0) or 0,
                "local_gb_used": h.get("local_gb_used", 0) or 0,
                "running_vms": h.get("running_vms", 0) or 0,
                "cpu_info": h.get("cpu_info"),
                "cpu_model": nova.extract_cpu_model(h),
                "servers": servers,
            }

        detail = await asyncio.to_thread(_get)
        detail["uptime_observed_at"] = None
        if detail["uptime"]:
            detail["uptime_observed_at"] = await hypervisor_review.remember_uptime(
                conn, hypervisor_id, detail["service_id"], detail["uptime"], detail["host_time"]
            )
        return detail
    except HTTPException:
        raise
    except Exception:
        _logger.warning("하이퍼바이저 상세 조회 실패", exc_info=True)
        raise HTTPException(status_code=500, detail="하이퍼바이저 상세 조회 실패")


ResourceSort = Literal["created_desc", "created_asc", "name_asc", "name_desc"]


def _sort_resource_items(items: list[dict], sort: ResourceSort) -> list[dict]:
    direction = -1 if sort.endswith("_desc") else 1
    if sort.startswith("name_"):
        # Stable ID order remains ascending even when names descend.
        items.sort(key=lambda row: row["id"])
        items.sort(key=lambda row: row["name"].lower(), reverse=direction == -1)
        return items

    def key(row):
        value = row.get("created_at")
        try:
            created = datetime.fromisoformat(value)
            if created.tzinfo is None:
                created = created.replace(tzinfo=UTC)
            return (False, direction * created.timestamp(), row["id"])
        except (TypeError, ValueError, OverflowError):
            return (True, 0, row["id"])

    items.sort(key=key)
    return items


def _server_ips(server: dict) -> dict[str, list[IPv4Address | IPv6Address]] | None:
    """Only a valid Nova addresses map can establish that an instance has no IPs."""
    networks = user_addresses(server.get("addresses"), server.get("metadata"))
    if not isinstance(networks, dict):
        return None
    ips: dict[str, list[IPv4Address | IPv6Address]] = {"fixed": [], "floating": []}
    for addresses in networks.values():
        if not isinstance(addresses, list):
            return None
        for entry in addresses:
            if not isinstance(entry, dict):
                return None
            kind, address = entry.get("OS-EXT-IPS:type"), entry.get("addr")
            if kind not in ("fixed", "floating") or not isinstance(address, str) or "%" in address:
                return None
            try:
                ips[kind].append(ip_address(address))
            except ValueError:
                return None
    return ips


@router.get("/all-instances", dependencies=[Depends(require_admin)])
async def list_all_instances(
    limit: int = Query(default=20, ge=1, le=100),
    marker: str | None = Query(default=None),
    project_id: str | None = Query(default=None),
    domain_id: str | None = Query(None, min_length=1),
    scope: AdminResourceScope = Depends(admin_resource_scope),
    host: str | None = Query(default=None),
    status: str | None = Query(default=None),
    name: str | None = Query(default=None),
    ip: str | None = Query(default=None),
    ip_cidr: str | None = Query(default=None),
    sort: ResourceSort = Query(default="created_desc"),
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """전체 프로젝트의 인스턴스 목록 (페이지네이션)."""
    try:
        if ip is not None and "%" in ip:
            raise ValueError
        address = ip_address(ip.strip()) if ip is not None else None
    except ValueError:
        raise HTTPException(status_code=422, detail="inventory_invalid_ip") from None
    try:
        if ip_cidr is not None:
            prefix = ip_cidr.strip().partition("/")[2]
            if not prefix.isascii() or not prefix.isdecimal() or "%" in ip_cidr:
                raise ValueError
        network = ip_network(ip_cidr.strip()) if ip_cidr is not None else None
    except ValueError:
        raise HTTPException(status_code=422, detail="inventory_invalid_ip_cidr") from None

    try:

        def _list():
            from app.services.openstack_inventory import list_servers_complete

            directory = inventory_directory(conn)
            params: dict = {}
            if project_id:
                params["tenant_id"] = project_id
            if host:
                params["host"] = host
            if status:
                params["status"] = status
            servers = scope.filter(list_servers_complete(conn, params))
            servers = [
                s
                for s in servers
                if (not host or (s.get("OS-EXT-SRV-ATTR:host") or s.get("host")) == host)
                and (not status or (s.get("status") or "").casefold() == status.casefold())
                and (
                    not name
                    or name.casefold() in str(s.get("name") or "").casefold()
                    or name.casefold() in str(s.get("id") or "").casefold()
                )
            ]
            items = []
            for s in servers:
                ips = _server_ips(s)
                if address is not None or network is not None:
                    if ips is None:
                        raise HTTPException(status_code=502, detail="inventory_instance_ips_unavailable")
                    addresses = ips["fixed"] + ips["floating"]
                    if address is not None and address not in addresses:
                        continue
                    if network is not None and not any(candidate in network for candidate in addresses):
                        continue
                fault_info = None
                if (s.get("status") or "").upper() == "ERROR":
                    fault = s.get("fault") or {}
                    if isinstance(fault, dict) and fault.get("message"):
                        fault_info = fault.get("message", "")
                server_host = s.get("OS-EXT-SRV-ATTR:host") or s.get("host")
                flavor = s.get("flavor") or {}
                items.append(
                    {
                        "id": s.get("id", ""),
                        "name": s.get("name") or "",
                        "status": s.get("status") or "",
                        "task_state": s.get("OS-EXT-STS:task_state"),
                        **directory.owner(s),
                        "user_id": s.get("user_id"),
                        "flavor": flavor.get("original_name") or flavor.get("id") or "",
                        "flavor_display_name": _server_flavor_display_name(flavor),
                        "host": server_host,
                        "created_at": s.get("created"),
                        "usage_expires_at": instance_usage.inventory_expiry(s),
                        "usage_never_expires": instance_usage.inventory_never_expires(s),
                        "fault": fault_info,
                        "fixed_ips": list(dict.fromkeys(map(str, ips["fixed"]))) if ips is not None else None,
                        "floating_ips": list(dict.fromkeys(map(str, ips["floating"]))) if ips is not None else None,
                    }
                )
            return page(_sort_resource_items(items, sort), limit, marker)

        return await asyncio.to_thread(_list)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="전체 인스턴스 조회 실패")


@router.get("/volumes/status-summary", dependencies=[Depends(require_admin)])
async def get_volume_status_summary(
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    scope: AdminResourceScope = Depends(admin_resource_scope),
    status: str | None = Query(None),
    name: str | None = Query(None),
    volume_type: str | None = Query(None),
    min_size: int | None = Query(None, ge=0),
    max_size: int | None = Query(None, ge=0),
):
    """전체 프로젝트의 Cinder 볼륨 상태별 개수."""
    try:

        def _collect():
            directory = inventory_directory(conn)
            volumes = scope.filter(conn.block_storage.volumes(details=True, all_projects=True))
            domains = domain_totals(directory, [], volumes, scope)
            counts: dict[str, int] = {}
            for volume in volumes:
                state = (field(volume, "status") or "unknown").lower()
                counts[state] = counts.get(state, 0) + 1
            filtered = _filter_admin_volumes(volumes, status, name, volume_type, min_size, max_size)
            return {
                "total": len(volumes),
                "total_gb": sum(row["volume_gb"] for row in domains),
                "attached_count": sum(row["attached_volumes"] for row in domains),
                "attached_gb": sum(row["attached_gb"] for row in domains),
                "available_count": sum(row["available_volumes"] for row in domains),
                "available_gb": sum(row["available_gb"] for row in domains),
                "filtered_total": len(filtered),
                "filtered_gb": sum(field(v, "size") for v in filtered),
                "domains": domains,
                "statuses": [
                    {"status": state, "count": count}
                    for state, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
                ],
            }

        return await asyncio.to_thread(_collect)
    except HTTPException:
        raise
    except Exception:
        _logger.warning("볼륨 상태 요약 조회 실패", exc_info=True)
        raise HTTPException(status_code=500, detail="볼륨 상태 요약 조회 실패")


def _filter_admin_volumes(volumes, status, name, volume_type, min_size, max_size):
    if min_size is not None and max_size is not None and min_size > max_size:
        raise HTTPException(422, "inventory_size_range_invalid")
    text = name.casefold() if name else None
    return [
        v
        for v in volumes
        if (not status or str(field(v, "status") or "").casefold() == status.casefold())
        and (not text or any(text in str(field(v, key) or "").casefold() for key in ("id", "name")))
        and (not volume_type or str(field(v, "volume_type") or "").casefold() == volume_type.casefold())
        and (min_size is None or field(v, "size") >= min_size)
        and (max_size is None or field(v, "size") <= max_size)
    ]


@router.get("/all-volumes", dependencies=[Depends(require_admin)])
async def list_all_volumes(
    limit: int = Query(default=20, ge=1, le=100),
    marker: str | None = Query(default=None),
    project_id: str | None = Query(default=None),
    domain_id: str | None = Query(None, min_length=1),
    scope: AdminResourceScope = Depends(admin_resource_scope),
    status: str | None = Query(default=None),
    name: str | None = Query(default=None),
    volume_type: str | None = Query(None),
    min_size: int | None = Query(None, ge=0),
    max_size: int | None = Query(None, ge=0),
    sort: ResourceSort = Query(default="created_desc"),
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """전체 프로젝트의 볼륨 목록 (페이지네이션)."""
    try:

        def _list():
            directory = inventory_directory(conn)
            volumes = scope.filter(conn.block_storage.volumes(details=True, all_projects=True))
            volumes = _filter_admin_volumes(volumes, status, name, volume_type, min_size, max_size)
            items = [
                {
                    "id": field(v, "id"),
                    "name": field(v, "name") or "",
                    "status": field(v, "status") or "",
                    "size": field(v, "size"),
                    "volume_type": field(v, "volume_type") or "",
                    **directory.owner(v),
                    "created_at": str(field(v, "created_at")) if field(v, "created_at") else None,
                }
                for v in volumes
            ]
            return page(_sort_resource_items(items, sort), limit, marker)

        return await asyncio.to_thread(_list)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="전체 볼륨 조회 실패")


@router.get("/all-file-storages", dependencies=[Depends(require_admin)])
async def list_all_file_storages(
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    cm: CacheMode = Depends(cache_mode),
    scope: AdminResourceScope = Depends(admin_resource_scope),
):
    """전체 프로젝트의 파일 스토리지 목록 (Manila)."""
    if not get_settings().service_manila_enabled:
        return []
    try:
        result = await cached_call(
            "afterglow:admin:file_storages",
            ttl_normal(),
            lambda: manila.list_file_storages(conn, None, True),
            enabled=cm.enabled,
            refresh=cm.refresh,
        )
        return scope.filter(result)
    except Exception:
        raise HTTPException(status_code=500, detail="파일 스토리지 조회 실패")


@router.get(
    "/file-storage/{file_storage_id}/delete-diagnostics",
    response_model=FileStorageDeleteDiagnostic,
    dependencies=[Depends(require_admin)],
)
async def get_file_storage_delete_diagnostics(
    file_storage_id: str,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """관리자용 Manila share 삭제 실패 진단."""
    try:
        return await asyncio.to_thread(manila.diagnose_file_storage_delete_issue, conn, file_storage_id)
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 404:
            raise HTTPException(status_code=404, detail="파일 스토리지를 찾을 수 없습니다")
        _logger.warning("파일 스토리지 삭제 진단 실패: %s", file_storage_id, exc_info=True)
        raise HTTPException(status_code=500, detail="파일 스토리지 삭제 진단 실패")
    except Exception:
        _logger.warning("파일 스토리지 삭제 진단 실패: %s", file_storage_id, exc_info=True)
        raise HTTPException(status_code=500, detail="파일 스토리지 삭제 진단 실패")


@router.post(
    "/file-storage/{file_storage_id}/force-delete",
    response_model=FileStorageForceDeleteResult,
    status_code=202,
    dependencies=[Depends(require_admin)],
)
async def force_delete_file_storage(
    file_storage_id: str,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    token_info: dict = Depends(get_token_info),
):
    """관리자용 Manila share 강제 삭제."""
    diagnostic: FileStorageDeleteDiagnostic | None = None
    try:
        diagnostic = await asyncio.to_thread(manila.diagnose_file_storage_delete_issue, conn, file_storage_id)
    except Exception:
        _logger.info("파일 스토리지 강제 삭제 전 진단 실패: %s", file_storage_id, exc_info=True)

    try:
        status = await asyncio.to_thread(manila.force_delete_file_storage, conn, file_storage_id)
        await invalidate("afterglow:admin:file_storages")
        await invalidate("afterglow:manila:*:file_storages")
        try:
            await rec(
                token_info,
                conn,
                resource_type="file_storage",
                action="file_storage.force_delete",
                status="success",
                resource_id=file_storage_id,
                extra={"result": status, "diagnostic": diagnostic.root_cause_code if diagnostic else None},
            )
        except Exception:
            pass
        return FileStorageForceDeleteResult(
            file_storage_id=file_storage_id,
            status=status,
            diagnostic=diagnostic,
        )
    except httpx.HTTPStatusError as e:
        try:
            await rec(
                token_info,
                conn,
                resource_type="file_storage",
                action="file_storage.force_delete",
                status="failed",
                resource_id=file_storage_id,
                extra={"status_code": e.response.status_code},
            )
        except Exception:
            pass
        _logger.warning("파일 스토리지 강제 삭제 실패: %s", file_storage_id, exc_info=True)
        raise HTTPException(
            status_code=e.response.status_code,
            detail=f"파일 스토리지 강제 삭제 실패: {manila.format_error_message(e)}",
        )
    except Exception:
        try:
            await rec(
                token_info,
                conn,
                resource_type="file_storage",
                action="file_storage.force_delete",
                status="failed",
                resource_id=file_storage_id,
            )
        except Exception:
            pass
        _logger.warning("파일 스토리지 강제 삭제 실패: %s", file_storage_id, exc_info=True)
        raise HTTPException(status_code=500, detail="파일 스토리지 강제 삭제 실패")


@router.get("/topology", response_model=AdminTopologyData, dependencies=[Depends(require_admin)])
async def admin_topology(
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    cm: CacheMode = Depends(cache_mode),
    scope: AdminResourceScope = Depends(admin_resource_scope),
):
    """전체 프로젝트의 네트워크/라우터/인스턴스 토폴로지 (네트워크에 provider 세그먼트 메타 포함)."""
    fresh_subnets: list | None = None

    def _fetch():
        nonlocal fresh_subnets

        # Trove 미배포/조회 실패는 정상 → 전부 is_database=False.
        def _db_ips() -> set:
            try:
                return trove.topology_database_ips(conn, all_projects=True)
            except Exception:
                _logger.debug("Trove 토폴로지 IP 조회 실패 — is_database 표시 생략", exc_info=True)
                return set()

        # The network snapshot reuses one native port listing for router interfaces
        # and compute NICs; ownership rows remain local to this request.
        snapshot, db_ips, servers = run_parallel(
            lambda: neutron.get_topology_snapshot(conn),
            _db_ips,
            lambda: list(conn.compute.servers(details=True, all_projects=True)),
        )
        topo, port_index, fresh_subnets = snapshot

        def _ip_entry(server_id: str, net_name: str, addr: dict) -> dict:
            port = port_index.get((server_id, addr["addr"]), {})
            return {
                "addr": addr["addr"],
                "type": addr.get("OS-EXT-IPS:type", ""),
                "network_name": net_name,
                "network_id": port.get("network_id"),
                "port_id": port.get("port_id"),
                "mac_addr": port.get("mac_address"),
            }

        instances = []
        for s in servers:
            addresses = user_addresses(getattr(s, "addresses", None), getattr(s, "metadata", None)) or {}
            flavor = getattr(s, "flavor", None)
            image = getattr(s, "image", None)
            ip_entries = [_ip_entry(s.id, net_name, addr) for net_name, addrs in addresses.items() for addr in addrs]
            instances.append(
                TopologyInstance(
                    id=s.id,
                    name=s.name or "",
                    status=s.status or "",
                    project_id=getattr(s, "project_id", None) or getattr(s, "tenant_id", None),
                    network_names=list(set(addresses.keys())),
                    ip_addresses=ip_entries,
                    flavor_name=flavor.get("original_name") if isinstance(flavor, dict) else None,
                    image_id=image.get("id") if isinstance(image, dict) else None,
                    # fixed IP 가 Trove IP 집합에 속하면 DB 인스턴스. floating IP 우연 일치는 제외.
                    is_database=any(e.get("type") == "fixed" and e.get("addr") in db_ips for e in ip_entries),
                )
            )
        topo.instances = instances
        names = {instance.id: instance.name for instance in instances}
        for floating_ip in topo.floating_ips:
            floating_ip.instance_name = names.get(floating_ip.instance_id)
        topo.load_balancers = get_topology_lbs(
            conn,
            project_id=None,
            instances=[inst.model_dump() for inst in instances],
        )
        return topo.model_dump()

    try:
        result, directory = await asyncio.gather(
            cached_call("afterglow:admin:topology", ttl_normal(), _fetch, enabled=cm.enabled, refresh=cm.refresh),
            asyncio.to_thread(inventory_directory, conn),
            return_exceptions=True,
        )
        # Settle both reads before releasing the request-owned connection.
        if isinstance(result, BaseException):
            raise result
        if isinstance(directory, BaseException):
            raise directory
        result = {
            **result,
            "networks": [{**network, **directory.owner(network)} for network in result.get("networks", [])],
        }
        kinds = ("networks", "routers", "instances", "floating_ips", "load_balancers")

        def _owners(rows: dict) -> list[dict]:
            project_ids = {row.get("project_id") for key in kinds for row in rows.get(key, [])} - {None, ""}
            return [directory.owner({"project_id": pid}) for pid in sorted(project_ids)]

        if scope.project_ids is None:
            return {**result, "owners": _owners(result)}
        scoped = {key: scope.filter(result.get(key, [])) for key in kinds}
        # A cache hit still needs fresh native ownership; a miss already collected
        # the exact same request's subnets and must not enumerate them twice.
        if fresh_subnets is None:
            fresh_subnets = await asyncio.to_thread(lambda: list(conn.network.subnets()))
        subnet_ids = {subnet.id for subnet in fresh_subnets if scope.includes(subnet)}
        scoped["networks"] = [
            {
                **network,
                "subnet_details": [
                    subnet for subnet in network.get("subnet_details", []) if subnet.get("id") in subnet_ids
                ],
            }
            for network in scoped["networks"]
        ]
        return {**scoped, "owners": _owners(scoped)}
    except HTTPException:
        raise
    except TopologyLoadBalancersUnavailable as exc:
        _logger.warning("Octavia topology is unavailable", exc_info=True)
        raise HTTPException(503, "topology_load_balancers_unavailable") from exc
    except Exception:
        _logger.exception("토폴로지 조회 실패")
        raise HTTPException(status_code=500, detail="토폴로지 조회 실패")


@router.get("/timeseries/{resource_type}", dependencies=[Depends(require_admin)])
async def get_timeseries(
    resource_type: str,
    range: str = Query(default="7d", pattern="^(1d|2d|7d|30d)$"),
    domain_id: str | None = Query(None, min_length=1),
    project_id: str | None = Query(None, min_length=1),
):
    """리소스 유형별 시계열 스냅샷 반환."""
    from app.services import timeseries

    if domain_id is not None or project_id is not None:
        raise HTTPException(422, "inventory_timeseries_scope_unsupported")

    valid = {"instances", "volumes", "file_storage", "networks", "library_usage"}
    if resource_type not in valid:
        raise HTTPException(status_code=400, detail=f"resource_type은 {valid} 중 하나여야 합니다")
    return await timeseries.get_timeseries(resource_type, range)


@router.get("/all-networks", dependencies=[Depends(require_admin)])
async def list_all_networks(
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    cm: CacheMode = Depends(cache_mode),
    scope: AdminResourceScope = Depends(admin_resource_scope),
):
    """전체 프로젝트의 네트워크 목록."""
    try:
        result = await cached_call(
            "afterglow:admin:networks",
            ttl_normal(),
            lambda: neutron.list_networks(conn, None),
            enabled=cm.enabled,
            refresh=cm.refresh,
        )
        return scope.filter(result)
    except Exception:
        raise HTTPException(status_code=500, detail="네트워크 목록 조회 실패")


@router.get("/all-subnets", dependencies=[Depends(require_admin)])
async def list_all_subnets(
    conn=Depends(get_admin_os_conn),
    scope: AdminResourceScope = Depends(admin_resource_scope),
):
    def _list():
        return [
            {
                "id": subnet.id,
                "name": subnet.name or "",
                "network_id": subnet.network_id,
                "cidr": subnet.cidr,
                "gateway_ip": subnet.gateway_ip,
                "project_id": getattr(subnet, "project_id", None),
            }
            for subnet in conn.network.subnets()
            if scope.includes(subnet)
        ]

    return await asyncio.to_thread(_list)


@router.get("/all-loadbalancers", dependencies=[Depends(require_admin)])
async def list_all_loadbalancers(
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    cm: CacheMode = Depends(cache_mode),
    scope: AdminResourceScope = Depends(admin_resource_scope),
):
    """전체 프로젝트의 로드밸런서 목록."""
    from app.services import octavia

    try:
        result = await cached_call(
            "afterglow:admin:loadbalancers",
            ttl_normal(),
            lambda: octavia.list_load_balancers(conn, project_id=None),
            enabled=cm.enabled,
            refresh=cm.refresh,
        )
        return scope.filter(result)
    except Exception:
        raise HTTPException(status_code=500, detail="로드밸런서 목록 조회 실패")


@router.get("/all-floating-ips", dependencies=[Depends(require_admin)])
async def list_all_floating_ips(
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    cm: CacheMode = Depends(cache_mode),
    scope: AdminResourceScope = Depends(admin_resource_scope),
):
    """전체 프로젝트의 Floating IP 목록."""
    try:
        result = await cached_call(
            "afterglow:admin:floating_ips",
            ttl_fast(),
            lambda: neutron.list_floating_ips(conn, None),
            enabled=cm.enabled,
            refresh=cm.refresh,
        )
        return scope.filter(result)
    except Exception:
        raise HTTPException(status_code=500, detail="Floating IP 목록 조회 실패")


@router.get("/all-routers", dependencies=[Depends(require_admin)])
async def list_all_routers(
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    cm: CacheMode = Depends(cache_mode),
    scope: AdminResourceScope = Depends(admin_resource_scope),
):
    """전체 프로젝트의 라우터 목록."""
    try:
        result = await cached_call(
            "afterglow:admin:routers",
            ttl_normal(),
            lambda: neutron.list_routers(conn, None),
            enabled=cm.enabled,
            refresh=cm.refresh,
        )
        return scope.filter(result)
    except Exception:
        raise HTTPException(status_code=500, detail="라우터 목록 조회 실패")


@router.get("/all-ports", dependencies=[Depends(require_admin)])
async def list_all_ports(
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    network_id: str | None = None,
    device_id: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    marker: str | None = Query(default=None),
    project_id: str | None = Query(default=None),
    domain_id: str | None = Query(None, min_length=1),
    scope: AdminResourceScope = Depends(admin_resource_scope),
):
    """전체 프로젝트의 포트 목록 (페이지네이션)."""
    try:

        def _list():
            kwargs: dict = {"limit": limit}
            if network_id:
                kwargs["network_id"] = network_id
            if device_id:
                kwargs["device_id"] = device_id
            if domain_id:
                kwargs.pop("limit")
            if marker and not domain_id:
                kwargs["marker"] = marker
            if project_id:
                kwargs["project_id"] = project_id
            items = []
            for p in conn.network.ports(**kwargs):
                if domain_id and not scope.includes(p):
                    continue
                items.append(
                    {
                        "id": p.id,
                        "name": p.name or "",
                        "status": p.status or "",
                        "network_id": p.network_id,
                        "device_owner": p.device_owner or "",
                        "device_id": p.device_id or "",
                        "mac_address": p.mac_address or "",
                        "admin_state_up": getattr(p, "is_admin_state_up", None),
                        "port_security_enabled": getattr(p, "is_port_security_enabled", None),
                        "security_group_ids": getattr(p, "security_group_ids", None),
                        "fixed_ips": p.fixed_ips or [],
                        "project_id": getattr(p, "project_id", None),
                    }
                )
                if not domain_id and len(items) >= limit:
                    break
            if domain_id:
                return page(items, limit, marker)
            next_marker = items[-1]["id"] if len(items) == limit else None
            return {"items": items, "next_marker": next_marker, "count": len(items)}

        return await asyncio.to_thread(_list)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="포트 목록 조회 실패")


class CreatePortRequest(BaseModel):
    network_id: str
    name: str = ""
    project_id: str | None = None
    fixed_ip: str | None = None


@router.post("/ports", dependencies=[Depends(require_admin)], status_code=201)
async def create_port(
    req: CreatePortRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """포트 생성 (관리자)."""
    try:

        def _create():
            kwargs: dict = {"network_id": req.network_id}
            if req.name:
                kwargs["name"] = req.name
            if req.project_id:
                kwargs["project_id"] = req.project_id
            if req.fixed_ip:
                kwargs["fixed_ips"] = [{"ip_address": req.fixed_ip}]
            p = conn.network.create_port(**kwargs)
            return {
                "id": p.id,
                "name": p.name or "",
                "status": p.status or "",
                "network_id": p.network_id,
                "device_owner": p.device_owner or "",
                "device_id": p.device_id or "",
                "mac_address": p.mac_address or "",
                "fixed_ips": p.fixed_ips or [],
                "project_id": getattr(p, "project_id", None),
            }

        return await asyncio.to_thread(_create)
    except Exception as e:
        _logger.warning("포트 생성 실패: %s", e)

        raise HTTPException(status_code=400, detail="포트 생성 실패")


@router.get("/overview/domains", dependencies=[Depends(require_admin)])
async def admin_overview_domains(
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    scope: AdminResourceScope = Depends(admin_resource_scope),
):
    """Complete inventory allocation by native project-owning domain, never user home."""
    from app.services.openstack_inventory import list_servers_complete

    def _collect():
        directory = inventory_directory(conn)
        servers = scope.filter(list_servers_complete(conn))
        volumes = scope.filter(conn.block_storage.volumes(details=True, all_projects=True))
        return domain_totals(directory, servers, volumes, scope)

    try:
        return await asyncio.to_thread(_collect)
    except HTTPException:
        raise
    except Exception as exc:
        _logger.warning("도메인 리소스 조회 실패", exc_info=True)
        raise HTTPException(503, "inventory_resources_unavailable") from exc


# ===========================================================================
# 볼륨 관리 (관리자)
# ===========================================================================


@router.get("/volumes/{volume_id}", dependencies=[Depends(require_admin)])
async def get_admin_volume(volume_id: str, conn: openstack.connection.Connection = Depends(get_admin_os_conn)):
    """볼륨 상세 조회 (관리자)."""
    from openstack.exceptions import NotFoundException, ResourceNotFound

    try:

        def _get():
            v = conn.block_storage.get_volume(volume_id)
            return {
                "id": v.id,
                "name": v.name or "",
                "status": v.status or "",
                "size": v.size or 0,
                "volume_type": v.volume_type or "",
                "project_id": getattr(v, "project_id", None) or getattr(v, "os-vol-tenant-attr:tenant_id", None),
                "attachments": [dict(a) for a in (v.attachments or [])],
                "created_at": str(v.created_at) if v.created_at else None,
                "description": v.description or "",
                "bootable": getattr(v, "is_bootable", None),
                "encrypted": getattr(v, "is_encrypted", None),
                "multiattach": getattr(v, "is_multiattach", None),
                "metadata": dict(v.metadata or {}),
            }

        return await asyncio.to_thread(_get)
    except (NotFoundException, ResourceNotFound) as exc:
        raise HTTPException(status_code=404, detail="볼륨을 찾을 수 없습니다") from exc
    except Exception:
        _logger.warning("볼륨 상세 조회 실패", exc_info=True)
        raise HTTPException(status_code=500, detail="볼륨 상세 조회 실패")


class UpdateVolumeRequest(BaseModel):
    name: str | None = None
    description: str | None = None


class ExtendVolumeRequest(BaseModel):
    new_size: int  # GB


class ResetVolumeStatusRequest(BaseModel):
    status: str = "available"


class BulkDeleteVolumesRequest(BaseModel):
    volume_ids: list[str] = Field(..., min_length=1, max_length=50)

    @field_validator("volume_ids")
    @classmethod
    def validate_volume_ids(cls, volume_ids: list[str]) -> list[str]:
        if any(not volume_id.strip() for volume_id in volume_ids):
            raise ValueError("volume_ids에는 빈 ID를 포함할 수 없습니다")
        if len(set(volume_ids)) != len(volume_ids):
            raise ValueError("volume_ids에는 중복 ID를 포함할 수 없습니다")
        return volume_ids


class BulkDeleteVolumeResult(BaseModel):
    id: str
    ok: bool
    error: str | None = None


class BulkDeleteVolumesResponse(BaseModel):
    results: list[BulkDeleteVolumeResult]


@router.patch("/volumes/{volume_id}", dependencies=[Depends(require_admin)])
async def update_volume(
    volume_id: str,
    req: UpdateVolumeRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """볼륨 이름/설명 수정."""

    def _update():
        kwargs: dict = {}
        if req.name is not None:
            kwargs["name"] = req.name
        if req.description is not None:
            kwargs["description"] = req.description
        try:
            v = conn.block_storage.update_volume(volume_id, **kwargs)
            return {
                "id": v.id,
                "name": v.name or "",
                "status": v.status or "",
                "size": v.size,
            }
        except Exception as e:
            _logger.warning("볼륨 수정 실패: %s", e)

            raise HTTPException(status_code=400, detail="볼륨 수정 실패")

    try:
        return await asyncio.to_thread(_update)
    except HTTPException:
        raise


_ERROR_STATUSES = {"error", "deleting", "error_deleting", "error_extending", "error_restoring", "error_managing"}
_VOLUME_RECOVERY_MUTATION_ACTIONS = {
    "reset_state",
    "restore_name_mapping",
    "cleanup_stale_name_mapping",
    "reset_attach_status",
    "force_delete",
}


async def _invalidate_volume_recovery_caches(project_id: str | None) -> None:
    if project_id:
        await invalidate(f"afterglow:cinder:{project_id}:volumes*")
        await invalidate(f"afterglow:cinder:{project_id}:vol_attach:*")
        await cache_invalidation.invalidate_mutation_count("cinder", project_id)
    else:
        await invalidate("afterglow:cinder:*:volumes*")
        await invalidate("afterglow:cinder:*:vol_attach:*")
    await invalidate("afterglow:admin:overview*")
    await invalidate("afterglow:admin:monitoring*")


@router.get(
    "/volumes/{volume_id}/delete-diagnostics",
    response_model=VolumeDeleteDiagnostic,
    dependencies=[Depends(require_admin)],
)
async def get_volume_delete_diagnostics(
    volume_id: str,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """볼륨 삭제 실패 원인과 Cinder/Ceph 안전 조건을 진단한다 (관리자)."""
    try:
        return await asyncio.to_thread(
            volume_delete_recovery.diagnose_volume_delete_issue,
            conn,
            volume_id,
        )
    except Exception:
        _logger.warning("볼륨 삭제 진단 실패: %s", volume_id, exc_info=True)
        raise HTTPException(status_code=500, detail="볼륨 삭제 진단 실패")


class VolumeRecoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    mode: Literal["recover", "force_delete"]
    confirm_volume_id: str | None = Field(default=None, min_length=1, max_length=255)
    expected_status: str | None = Field(default=None, min_length=1, max_length=255)

    @model_validator(mode="after")
    def require_delete_confirmation(self) -> VolumeRecoveryRequest:
        if self.mode == "force_delete" and (self.confirm_volume_id is None or self.expected_status is None):
            raise ValueError("Explicit force-delete requires volume ID and status confirmation")
        return self


@router.post(
    "/volumes/{volume_id}/recover-delete",
    response_model=VolumeDeleteRecoveryResult,
    dependencies=[Depends(require_admin)],
)
async def recover_delete_volume(
    volume_id: str,
    req: VolumeRecoveryRequest | None = None,
    verify_timeout_seconds: int = Query(default=30, ge=0, le=120),
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    token_info: dict = Depends(get_token_info),
):
    """관리자 복구 또는 명시적 force-delete를 잠금과 최신 상태 검증 아래 실행한다."""
    await assert_not_borrowed(volume_id)
    mode = req.mode if req is not None else "force_delete"
    lock_key = f"afterglow:volume-recovery:lock:{volume_id}"
    try:
        redis = await _get_redis()
        acquired = await redis.set(lock_key, token_info.get("user_id", ""), nx=True, ex=600)
    except Exception:
        raise HTTPException(status_code=503, detail="복구 잠금을 확보할 수 없습니다")
    if not acquired:
        raise HTTPException(status_code=409, detail="볼륨 삭제 복구가 이미 진행 중입니다")

    try:
        kwargs = {"verify_timeout_seconds": verify_timeout_seconds}
        if req is not None:
            kwargs.update(req.model_dump())
        result = await asyncio.to_thread(
            volume_delete_recovery.recover_delete_volume,
            conn,
            volume_id,
            **kwargs,
        )
        if result.status in {
            "deleted",
            "already_deleted",
            "delete_submitted",
            "backend_residue",
            "backend_unverified",
            "state_reset",
        } or any(
            step.status == "success" and step.action in _VOLUME_RECOVERY_MUTATION_ACTIONS for step in result.steps
        ):
            await _invalidate_volume_recovery_caches(result.diagnostic.project_id)
        try:
            await rec(
                token_info,
                conn,
                resource_type="volume",
                action="volume.recover_delete",
                status="success" if result.status in {"deleted", "already_deleted", "state_reset"} else "failed",
                resource_id=volume_id,
                error_message=(
                    result.status
                    if result.status in {"blocked", "failed", "backend_residue", "backend_unverified"}
                    else None
                ),
                extra={
                    "mode": mode,
                    "previous_status": result.previous_status,
                    "final_status": result.final_status,
                    "result": result.status,
                    "verified_deleted": result.verified_deleted,
                    "root_cause": result.diagnostic.root_cause_code,
                    "backend_verification": result.backend_verification,
                    "quota_verification": result.quota_verification,
                    "checks": [check.model_dump() for check in result.diagnostic.checks],
                    "steps": [step.model_dump() for step in result.steps],
                },
            )
        except Exception:
            pass
        return result
    except volume_delete_recovery.VolumeRecoveryConflict:
        try:
            await rec(
                token_info,
                conn,
                resource_type="volume",
                action="volume.recover_delete",
                status="failed",
                resource_id=volume_id,
                error_message="volume_recovery_conflict",
                extra={"mode": mode, "previous_status": None},
            )
        except Exception:
            pass
        raise HTTPException(status_code=409, detail="볼륨 상태 또는 확인 정보가 변경되었습니다. 다시 진단하세요.")
    except HTTPException:
        raise
    except Exception:
        try:
            await rec(
                token_info,
                conn,
                resource_type="volume",
                action="volume.recover_delete",
                status="failed",
                resource_id=volume_id,
                extra={"mode": mode, "previous_status": None},
            )
        except Exception:
            pass
        _logger.warning("볼륨 삭제 복구 실패: %s", volume_id, exc_info=True)
        raise HTTPException(status_code=500, detail="볼륨 삭제 복구 실패")
    finally:
        try:
            await redis.delete(lock_key)
        except Exception:
            _logger.warning("볼륨 삭제 복구 잠금 해제 실패: %s", volume_id, exc_info=True)


def _delete_admin_volume(conn, volume_id: str) -> str | None:
    """Delete one admin-scoped volume and return its owning project when known."""
    from openstack.exceptions import ResourceNotFound

    from app.services import cinder

    try:
        volume = conn.block_storage.get_volume(volume_id)
    except ResourceNotFound:
        return None

    project_id = getattr(volume, "project_id", None) or getattr(volume, "os-vol-tenant-attr:tenant_id", None)
    status = (getattr(volume, "status", "") or "").lower()
    attachments = list(getattr(volume, "attachments", []) or [])

    if status in _ERROR_STATUSES and not attachments:
        try:
            cinder.reset_volume_status(conn, volume_id, "error")
        except Exception:
            _logger.warning("reset_volume_status 실패: %s", volume_id)
        try:
            conn.block_storage.delete_volume(volume_id, ignore_missing=True)
            return project_id
        except Exception:
            _logger.info("일반 delete 실패, force_delete 폴백: %s", volume_id)
        try:
            cinder.force_delete_volume(conn, volume_id)
        except Exception:
            _logger.warning("force_delete 실패: %s", volume_id)
            raise HTTPException(status_code=400, detail="볼륨 강제 삭제 실패") from None
        return project_id

    try:
        conn.block_storage.delete_volume(volume_id, ignore_missing=True)
    except Exception:
        _logger.warning("볼륨 삭제 실패: %s", volume_id)
        raise HTTPException(status_code=400, detail="볼륨 삭제 실패") from None
    return project_id


@router.post(
    "/volumes/bulk-delete",
    response_model=BulkDeleteVolumesResponse,
    dependencies=[Depends(require_admin)],
)
async def bulk_delete_admin_volumes(
    body: BulkDeleteVolumesRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    token_info: dict = Depends(get_token_info),
):
    """Delete up to 50 volumes in request order without stopping after an individual failure."""
    results: list[BulkDeleteVolumeResult] = []
    affected_projects: set[str | None] = set()

    for volume_id in body.volume_ids:
        try:
            await assert_not_borrowed(volume_id)
            affected_projects.add(await asyncio.to_thread(_delete_admin_volume, conn, volume_id))
            result = BulkDeleteVolumeResult(id=volume_id, ok=True)
        except Exception:
            _logger.warning("볼륨 일괄 삭제 실패: %s", volume_id)
            result = BulkDeleteVolumeResult(id=volume_id, ok=False, error="볼륨 삭제 실패")
        results.append(result)
        try:
            await rec(
                token_info,
                conn,
                resource_type="volume",
                action="volume.bulk_delete",
                status="success" if result.ok else "failed",
                resource_id=volume_id,
                error_message=result.error,
            )
        except Exception:
            pass

    if any(result.ok for result in results):
        for affected_project in affected_projects:
            await _invalidate_volume_recovery_caches(affected_project)

    return BulkDeleteVolumesResponse(results=results)


@router.delete("/volumes/{volume_id}", dependencies=[Depends(require_admin)], status_code=204)
async def delete_volume(
    volume_id: str,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """볼륨 삭제. error* 상태이면 force-delete로 자동 폴백하여 Cinder DB를 정리한다."""
    await assert_not_borrowed(volume_id)
    try:
        project_id = await asyncio.to_thread(_delete_admin_volume, conn, volume_id)
        await _invalidate_volume_recovery_caches(project_id)
    except HTTPException:
        raise


@router.post("/volumes/{volume_id}/force-delete", dependencies=[Depends(require_admin)], status_code=204)
async def force_delete_admin_volume(
    volume_id: str,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """볼륨을 강제 삭제한다. status 무관, attachments 있으면 거부."""
    from openstack.exceptions import ResourceNotFound

    from app.services import cinder

    await assert_not_borrowed(volume_id)

    def _force_delete():
        try:
            v = conn.block_storage.get_volume(volume_id)
        except ResourceNotFound:
            return
        if list(getattr(v, "attachments", []) or []):
            raise HTTPException(status_code=409, detail="attached 볼륨은 강제 삭제할 수 없습니다. 먼저 detach 하세요.")
        try:
            cinder.reset_volume_status(conn, volume_id, "error")
        except Exception:
            _logger.warning("reset_volume_status 실패: %s", volume_id, exc_info=True)
        try:
            conn.block_storage.delete_volume(volume_id, ignore_missing=True)
            return
        except Exception:
            _logger.info("일반 delete 실패, force_delete 폴백: %s", volume_id, exc_info=True)
        try:
            cinder.force_delete_volume(conn, volume_id)
        except Exception as e:
            _logger.warning("force_delete 실패: %s %s", volume_id, e, exc_info=True)
            raise HTTPException(status_code=400, detail=f"볼륨 강제 삭제 실패: {e}")

    try:
        await asyncio.to_thread(_force_delete)
    except HTTPException:
        raise


@router.post("/volumes/{volume_id}/extend", dependencies=[Depends(require_admin)])
async def extend_volume(
    volume_id: str,
    req: ExtendVolumeRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """볼륨 용량 확장."""

    await assert_not_borrowed(volume_id)

    def _extend():
        try:
            conn.block_storage.extend_volume(volume_id, req.new_size)
            return {"status": "extending"}
        except Exception as e:
            _logger.warning("볼륨 확장 실패: %s", e)

            raise HTTPException(status_code=400, detail="볼륨 확장 실패")

    try:
        return await asyncio.to_thread(_extend)
    except HTTPException:
        raise


@router.post("/volumes/{volume_id}/reset-status", dependencies=[Depends(require_admin)])
async def reset_volume_status(
    volume_id: str,
    req: ResetVolumeStatusRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """볼륨 상태 초기화."""

    def _reset():
        try:
            conn.block_storage.reset_volume_status(volume_id, req.status)
            return {"status": req.status}
        except Exception as e:
            _logger.warning("볼륨 상태 초기화 실패: %s", e)

            raise HTTPException(status_code=400, detail="볼륨 상태 초기화 실패")

    try:
        return await asyncio.to_thread(_reset)
    except HTTPException:
        raise


class LiveMigrateRequest(BaseModel):
    host: str | None = None
    block_migration: str = "auto"


class ColdMigrateRequest(BaseModel):
    host: str | None = None


class EvacuateRequest(BaseModel):
    host: str | None = None
    on_shared_storage: bool = False


@router.get("/compute-hosts", dependencies=[Depends(require_admin)])
async def list_compute_hosts(
    server_id: str | None = Query(None),
    cpu_filter: bool = Query(True),
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """마이그레이션 가능한 컴퓨트 호스트 목록.

    server_id가 주어지면 해당 인스턴스의 현재 호스트를 소스로 삼아 소스 자신을 제외한다.
    cpu_filter=true(기본)이면 동일 CPU 모델 호스트만 반환(라이브 마이그레이션용).
    cpu_filter=false이면 CPU 모델 무관 전체 반환(콜드 마이그레이션용).
    """
    try:
        source_host: str | None = None
        if server_id:
            try:
                srv = await asyncio.to_thread(conn.compute.get_server, server_id)
                source_host = getattr(srv, "compute_host", None)
            except Exception:
                pass
        return await asyncio.to_thread(nova.list_compute_hosts, conn, source_host, cpu_filter)
    except Exception:
        raise HTTPException(status_code=500, detail="컴퓨트 호스트 목록 조회 실패")


_MIGRATION_SKIP_MESSAGES = {
    "insufficient_capacity": "자원이 충분한 대상 호스트가 없습니다",
    "gpu_unavailable": "호환되는 빈 GPU가 있는 대상 호스트가 없습니다",
    "unsupported_state": "현재 상태에서는 이동할 수 없습니다(ACTIVE 또는 SHUTOFF만 가능)",
    "resource_demand_unavailable": "인스턴스 자원 요구량을 확인할 수 없습니다",
    "gpu_type_unknown": "인스턴스 GPU 종류를 확인할 수 없습니다",
}


def _live_migration_decision(conn, server_id: str, requested_host: str | None) -> dict:
    """Choose live or cold migration so a guest never resumes on a different CPU model.

    With ``host-model`` guests a live migration to a host of another CPU generation fails
    after transfer starts (missing CPU features) and leaves the instance in ERROR. An
    explicit target is kept but switched to cold migration when the CPU models differ or
    are unknown. Without a target Afterglow plans one itself (capacity, GPU, CPU model)
    instead of letting the scheduler pick an incompatible host.
    """
    from app.services.openstack_inventory import _fetch_hypervisors_raw

    endpoint = conn.compute.get_endpoint()
    response = conn.session.get(f"{endpoint}/servers/{server_id}", headers=nova_hosts.NOVA_HOST_HEADERS)
    response.raise_for_status()
    server = response.json()["server"]
    source = server.get("OS-EXT-SRV-ATTR:host")
    if not source:
        raise HTTPException(status_code=409, detail="인스턴스가 배정된 호스트가 없어 이동할 수 없습니다")
    if requested_host:
        models: dict[str, str | None] = {}
        for hypervisor in _fetch_hypervisors_raw(conn, strict=True):
            service = hypervisor.get("service") or {}
            name = service.get("host") or hypervisor.get("hypervisor_hostname")
            if name:
                models[name] = nova.extract_cpu_model(hypervisor)
        source_model = models.get(source)
        if source_model is not None and source_model == models.get(requested_host):
            return {"action": "live-migrate", "host": requested_host, "reason": None}
        return {"action": "cold-migrate", "host": requested_host, "reason": "cpu_model_mismatch"}
    plan = _planned_relocation(conn, source, [server], "migrate")[server_id]
    if plan["outcome"] == "skipped":
        raise HTTPException(
            status_code=409,
            detail=_MIGRATION_SKIP_MESSAGES.get(plan["reason"], "이동할 수 있는 대상 호스트가 없습니다"),
        )
    return {"action": plan["action"], "host": plan["target_host"], "reason": plan["reason"]}


@router.post("/instances/{server_id}/live-migrate", dependencies=[Depends(require_admin)])
async def live_migrate_instance(
    server_id: str,
    req: LiveMigrateRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """인스턴스 라이브 마이그레이션. CPU 모델이 다른 대상이면 콜드 마이그레이션으로 바꾼다."""
    try:
        decision = await asyncio.to_thread(_live_migration_decision, conn, server_id, req.host)
        if decision["action"] == "live-migrate":
            await asyncio.to_thread(nova.live_migrate_server, conn, server_id, decision["host"], req.block_migration)
        else:
            await asyncio.to_thread(nova.cold_migrate_server, conn, server_id, decision["host"])
        return {
            "status": "migrating",
            "mode": "live" if decision["action"] == "live-migrate" else "cold",
            "host": decision["host"],
            "reason": decision["reason"],
        }
    except HTTPException:
        raise
    except Exception as e:
        _logger.warning("라이브 마이그레이션 실패: %s", e)
        raise HTTPException(status_code=400, detail=nova._extract_os_error(e))


@router.post("/instances/{server_id}/cold-migrate", dependencies=[Depends(require_admin)])
async def cold_migrate_instance(
    server_id: str,
    req: ColdMigrateRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """인스턴스 콜드 마이그레이션. host를 지정하면 해당 호스트로 이동한다."""
    try:
        await asyncio.to_thread(nova.cold_migrate_server, conn, server_id, req.host)
        return {"status": "migrating"}
    except Exception as e:
        _logger.warning("콜드 마이그레이션 실패: %s", e)
        raise HTTPException(status_code=400, detail=nova._extract_os_error(e))


@router.post("/instances/{server_id}/evacuate", dependencies=[Depends(require_admin)])
async def evacuate_instance(
    server_id: str,
    req: EvacuateRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """호스트 장애 인스턴스 강제 이주(evacuate).

    host가 지정되면 해당 호스트로, 생략하면 Nova 스케줄러가 자동 선택한다.
    """
    try:
        await asyncio.to_thread(nova.evacuate_server, conn, server_id, req.host, req.on_shared_storage)
        return {"status": "evacuating"}
    except Exception as e:
        _logger.warning("evacuate 실패: %s", e)
        raise HTTPException(status_code=400, detail=nova._extract_os_error(e))


@router.get("/instances/{server_id}/migration-status", dependencies=[Depends(require_admin)])
async def get_migration_status(
    server_id: str,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """인스턴스의 현재 호스트 + 진행 중 마이그레이션 상태 조회.

    MIGRATING 중이면 source→dest·메모리 진행률을 포함한다.
    실패 시 실패 사유를 포함한다. 폴링용으로 설계됨(예외는 fail-soft).
    """
    return await asyncio.to_thread(nova.get_server_migration_status, conn, server_id)


@router.post("/instances/{server_id}/live-migrate/abort", dependencies=[Depends(require_admin)])
async def abort_live_migration(
    server_id: str,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """진행 중 라이브 마이그레이션 중단."""
    try:
        await asyncio.to_thread(nova.abort_live_migration, conn, server_id)
        return {"status": "aborted"}
    except Exception as e:
        _logger.warning("라이브 마이그레이션 중단 실패: %s", e)
        raise HTTPException(status_code=400, detail=nova._extract_os_error(e))


@router.post("/instances/{server_id}/live-migrate/force-complete", dependencies=[Depends(require_admin)])
async def force_complete_live_migration(
    server_id: str,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """진행 중 라이브 마이그레이션 강제 완료."""
    try:
        await asyncio.to_thread(nova.force_complete_live_migration, conn, server_id)
        return {"status": "force-completed"}
    except Exception as e:
        _logger.warning("라이브 마이그레이션 강제 완료 실패: %s", e)
        raise HTTPException(status_code=400, detail=nova._extract_os_error(e))


@router.put("/instances/{server_id}/name", dependencies=[Depends(require_admin)])
async def rename_admin_instance(
    server_id: str,
    req: InstanceNameRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    from app.api.compute.instances import _rename_instance

    try:
        server = await asyncio.to_thread(nova.get_server, conn, server_id)
    except Exception as exc:
        raise HTTPException(status_code=404, detail="인스턴스를 찾을 수 없습니다") from exc
    return await _rename_instance(conn, server, req.name)


@router.post("/instances/{server_id}/confirm-resize", dependencies=[Depends(require_admin)])
async def confirm_resize_instance(
    server_id: str,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """콜드 마이그레이션 후 리사이즈 확인."""
    try:
        await asyncio.to_thread(nova.confirm_resize_server, conn, server_id)
        return {"status": "confirmed"}
    except Exception as e:
        _logger.warning("리사이즈 확인 실패: %s", e)

        raise HTTPException(status_code=400, detail="리사이즈 확인 실패")


class ResizeRequest(BaseModel):
    flavor_id: str
    high_performance_reason: HighPerformanceReason | None = None


@router.post("/instances/{server_id}/resize", dependencies=[Depends(require_admin)])
async def resize_instance(
    server_id: str,
    req: ResizeRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    token_info: dict = Depends(get_token_info),
):
    """Apply the target project's eligibility before native cold resize."""
    from app.api.identity.admin_instances import _server
    from app.services import instance_resize
    from app.services.flavor_eligibility import (
        FlavorEligibilityDenied,
        FlavorEligibilityUnavailable,
        is_flavor_frontend_visible,
        require_flavor_eligible,
    )

    server = await asyncio.to_thread(_server, conn, server_id)
    instance_resize.require_resizable(server)
    flavors = await asyncio.to_thread(nova._list_flavors, conn, project_id=server.project_id)
    resize = instance_resize.target_for(server, flavors)
    current = resize.current
    target = next((f for f in flavors if f.id == req.flavor_id and is_flavor_frontend_visible(f)), None)
    if target is None:
        raise HTTPException(400, "Invalid flavor ID")
    blockers = instance_resize.target_blockers(target, resize)
    if blockers:
        raise HTTPException(409, ", ".join(blocker.code for blocker in blockers))
    try:
        await require_flavor_eligible(conn, server.project_id, target, current_flavor=current)
        await high_performance.require_ordinary(
            token_info,
            server.project_id,
            target,
            current=current,
            reason=req.high_performance_reason,
            resource_id=server.id,
            resource_name=server.name,
        )
    except FlavorEligibilityDenied as exc:
        raise HTTPException(409, str(exc)) from exc
    except FlavorEligibilityUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    try:
        await asyncio.to_thread(nova.resize_server, conn, server_id, req.flavor_id)
    except Exception as exc:
        _logger.warning("리사이즈 실패: %s", exc)
        raise HTTPException(status_code=400, detail="리사이즈 실패") from exc
    from app.api.compute.instances import _invalidate_resized_instance

    await _invalidate_resized_instance(server.project_id, server_id)
    return {"status": "resizing"}


@router.post("/instances/{server_id}/revert-resize", dependencies=[Depends(require_admin)])
async def revert_resize_instance(
    server_id: str,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    token_info: dict = Depends(get_token_info),
):
    """리사이즈 취소 — VERIFY_RESIZE 상태에서 이전 플레이버로 복귀."""
    try:
        await asyncio.to_thread(nova.revert_resize_server, conn, server_id)
        project_id = token_info.get("project_id", "")
        await invalidate(f"afterglow:nova:{project_id}:instances:*")
        return {"status": "reverting"}
    except Exception as e:
        _logger.warning("리사이즈 취소 실패: %s", e)
        raise HTTPException(status_code=400, detail="리사이즈 취소 실패")


# ---------------------------------------------------------------------------
# 인스턴스 복구 (관리자 전용)
# ---------------------------------------------------------------------------


@router.get("/instances/{server_id}/recovery-analysis", dependencies=[Depends(require_admin)])
async def get_recovery_analysis(
    server_id: str,
    response: Response,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """ERROR 인스턴스 진단 — 안전 증거, 시나리오 및 복구 계획 반환.

    ERROR 상태가 아닌 경우에도 200을 반환하며 checks의 is_error_state 항목에 반영된다.
    """
    response.headers["Cache-Control"] = "no-store"
    try:
        return await asyncio.to_thread(instance_recovery.analyze_error_instance, conn, server_id)
    except Exception as e:
        _logger.warning("복구 분석 실패: %s", e)
        raise HTTPException(status_code=500, detail="복구 분석 중 오류가 발생했습니다")


@router.get("/instances/{server_id}/recovery-status", dependencies=[Depends(require_admin)])
async def get_instance_recovery_status(
    server_id: str,
    requested_at: AwareDatetime,
    response: Response,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    unconfirmed_action: Literal["hard_reboot", "reset_server_state"] | None = None,
    observation_may_recover: bool = True,
):
    """Read a single fresh Nova state without repeating any recovery action."""
    response.headers["Cache-Control"] = "no-store"
    return await asyncio.to_thread(
        instance_recovery.get_recovery_status,
        conn,
        server_id,
        requested_at,
        unconfirmed_action,
        observation_may_recover,
    )


_ERROR_RECOVERY_LIMIT = 50
_RECOVERY_HISTORY_LIMIT = 20


def _recovery_summary(analysis: dict) -> dict:
    server = analysis["server"]
    return {
        "id": server["id"],
        "name": server["name"],
        "compute_host": server["compute_host"],
        "fault": server["fault"],
        "scenario": analysis["scenario"],
        "scenario_description": analysis["scenario_description"],
        "auto_executable": analysis["auto_executable"],
        "plan_fingerprint": analysis["plan_fingerprint"],
        "failed_checks": [
            {"key": check["key"], "label": check["label"], "detail": check["detail"]}
            for check in analysis["checks"]
            if not check["passed"]
        ],
        "steps": [{"action": step["action"], "description": step["description"]} for step in analysis["steps"]],
    }


def _collect_error_recovery(conn) -> dict:
    """Analyze every ERROR server once; one failed analysis never hides the rest."""
    servers = []
    for server in conn.compute.servers(details=True, all_projects=True, status="ERROR"):
        servers.append(server)
        if len(servers) > _ERROR_RECOVERY_LIMIT:
            break
    items = []
    for server in servers[:_ERROR_RECOVERY_LIMIT]:
        project_id = getattr(server, "project_id", None)
        try:
            item = _recovery_summary(instance_recovery.analyze_error_instance(conn, server.id))
        except Exception:
            _logger.warning("ERROR 인스턴스 분석 실패: %s", server.id)
            item = {
                "id": server.id,
                "name": getattr(server, "name", "") or "",
                "compute_host": getattr(server, "compute_host", None),
                "fault": None,
                "scenario": "analysis_failed",
                "scenario_description": "진단 정보를 수집할 수 없습니다",
                "auto_executable": False,
                "plan_fingerprint": None,
                "failed_checks": [],
                "steps": [],
            }
        items.append({**item, "project_id": project_id})
    return {"items": items, "truncated": len(servers) > _ERROR_RECOVERY_LIMIT}


def _history_entry(row) -> dict:
    extra = row.extra if isinstance(row.extra, dict) else {}
    return {
        "created_at": row.created_at.isoformat(),
        "status": row.status,
        "username": row.username,
        "scenario": extra.get("scenario"),
        "executed": extra.get("executed"),
        "recovered": extra.get("recovered"),
        "observed_status": extra.get("observed_status"),
        "steps": [
            {"action": step.get("action"), "status": step.get("status"), "detail": step.get("detail")}
            for step in extra.get("steps") or ()
            if isinstance(step, dict)
        ],
    }


async def _recovery_history(server_ids: list[str], limit: int) -> dict[str, list[dict]] | None:
    """Recovery attempts recorded by POST /recover; None when the activity store is unavailable."""
    from sqlalchemy import select

    from app.database import get_session_factory, is_db_available
    from app.models.activity import ActivityLog

    factory = get_session_factory() if is_db_available() else None
    if not factory or not server_ids:
        return None if not factory else {}
    history: dict[str, list[dict]] = {server_id: [] for server_id in server_ids}
    try:
        async with factory() as session:
            rows = await session.execute(
                select(ActivityLog)
                .where(
                    ActivityLog.resource_type == "instance",
                    ActivityLog.action == "recover",
                    ActivityLog.resource_id.in_(server_ids),
                )
                .order_by(ActivityLog.id.desc())
                .limit(limit * len(server_ids))
            )
            for row in rows.scalars():
                entries = history[row.resource_id]
                if len(entries) < limit:
                    entries.append(_history_entry(row))
    except Exception:
        _logger.warning("복구 이력 조회 실패", exc_info=True)
        return None
    return history


@router.get("/instance-recovery/errors", dependencies=[Depends(require_admin)])
async def list_error_recovery(
    response: Response,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """All ERROR servers with their fresh recovery plan and latest recorded attempt."""
    response.headers["Cache-Control"] = "no-store"
    try:
        result = await asyncio.to_thread(_collect_error_recovery, conn)
    except Exception:
        _logger.warning("ERROR 인스턴스 목록 조회 실패", exc_info=True)
        raise HTTPException(status_code=503, detail="ERROR 인스턴스 목록을 조회할 수 없습니다") from None
    history = await _recovery_history([item["id"] for item in result["items"]], 1)
    for item in result["items"]:
        item["last_attempt"] = (history.get(item["id"]) or [None])[0] if history is not None else None
    result["history_available"] = history is not None
    return result


@router.get("/instances/{server_id}/recovery-history", dependencies=[Depends(require_admin)])
async def get_instance_recovery_history(server_id: str, response: Response):
    """Recorded recovery attempts, newest first; observations, not guest readiness."""
    response.headers["Cache-Control"] = "no-store"
    history = await _recovery_history([server_id], _RECOVERY_HISTORY_LIMIT)
    if history is None:
        raise HTTPException(status_code=503, detail="복구 이력을 조회할 수 없습니다")
    return {"items": history[server_id]}


class RecoverInstanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    plan_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


_INSTANCE_RECOVERY_LOCK_SECONDS = 600
_INSTANCE_RECOVERY_LOCK_IO_SECONDS = 3


def _recovery_http_error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


@router.post("/instances/{server_id}/recover", dependencies=[Depends(require_admin)])
async def recover_instance(
    server_id: str,
    request: RecoverInstanceRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    token_info: dict = Depends(get_token_info),
):
    """ERROR 인스턴스 복구 실행.

    실행 직전 안전 검사를 서버측에서 재수행한다(fail-closed).
    auto_executable=False이면 409를 반환하고 아무 작업도 수행하지 않는다.
    요청 수락과 Nova에서 관찰한 복구 결과를 구분하여 활동 기록에 남긴다.
    """
    lock_key = f"afterglow:instance-recovery:lock:{server_id.lower()}"
    try:
        async with asyncio.timeout(_INSTANCE_RECOVERY_LOCK_IO_SECONDS):
            redis = await _get_redis()
            lock = redis.lock(lock_key, timeout=_INSTANCE_RECOVERY_LOCK_SECONDS, blocking=False)
            acquired = await lock.acquire(token=uuid4().hex)
    except Exception:
        raise _recovery_http_error(503, "RECOVERY_UNAVAILABLE", "인스턴스 복구 잠금을 확보할 수 없습니다") from None
    if not acquired:
        raise _recovery_http_error(409, "RECOVERY_IN_PROGRESS", "인스턴스 복구가 이미 진행 중입니다")

    async def renew_lock() -> None:
        try:
            async with asyncio.timeout(_INSTANCE_RECOVERY_LOCK_IO_SECONDS):
                await lock.reacquire()
        except LockNotOwnedError:
            raise _recovery_http_error(
                409, "RECOVERY_LOCK_LOST", "인스턴스 복구 잠금이 만료되었습니다. 다시 점검하세요"
            ) from None
        except Exception:
            raise _recovery_http_error(503, "RECOVERY_UNAVAILABLE", "인스턴스 복구 잠금을 확인할 수 없습니다") from None

    loop = asyncio.get_running_loop()

    def before_write() -> None:
        # The SDK work runs in a thread; Redis stays on the request event loop.
        asyncio.run_coroutine_threadsafe(renew_lock(), loop).result()

    async def run_and_record():
        try:
            result = await asyncio.to_thread(
                instance_recovery.execute_recovery,
                conn,
                server_id,
                plan_fingerprint=request.plan_fingerprint,
                before_write=before_write,
            )
            if result["recovered"]:
                status = "success"
            elif (not result["executed"] and not result["unconfirmed_action"]) or (
                result["observation_terminal"] and result["observed_status"] == "ERROR"
            ):
                status = "failed"
            else:
                status = "observed"
            try:
                async with asyncio.timeout(5):
                    await rec(
                        token_info,
                        conn,
                        resource_type="instance",
                        action="recover",
                        status=status,
                        resource_id=server_id,
                        extra={**result, "plan_fingerprint": request.plan_fingerprint},
                    )
            except Exception:
                _logger.warning("인스턴스 복구 활동 기록 실패: %s", server_id)
            return result
        except HTTPException:
            raise
        except instance_recovery.RecoveryConflict as exc:
            raise _recovery_http_error(409, exc.code, str(exc)) from None
        except Exception as exc:
            _logger.warning("복구 실행 실패: %s", exc)
            raise HTTPException(status_code=500, detail="복구 실행 중 오류가 발생했습니다") from None
        finally:
            try:
                # Redis releases atomically only if this token still owns the lock.
                async with asyncio.timeout(_INSTANCE_RECOVERY_LOCK_IO_SECONDS):
                    await lock.release()
            except Exception:
                _logger.warning("인스턴스 복구 잠금 해제 실패: %s", server_id)

    work = asyncio.create_task(run_and_record())
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        # Complete upstream writes, observations and the audit before releasing the lease.
        with CancelScope(shield=True):
            while not work.done():
                try:
                    await asyncio.shield(work)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            if not work.cancelled():
                work.exception()
        raise


_volume_transfer_router = APIRouter(route_class=VolumeTransferRoute)


class AdminCreateVolumeTransferRequest(CreateVolumeTransferRequest):
    model_config = {"extra": "forbid"}


class AdminAcceptVolumeTransferRequest(AcceptVolumeTransferRequest):
    model_config = {"extra": "forbid"}

    target_domain_id: str = Field(..., min_length=1, max_length=64)
    target_project_id: str = Field(..., min_length=1, max_length=64)


async def _admin_transfer_source(conn, volume_id: str):
    await assert_not_borrowed(volume_id)
    volume = await _transfer_call(conn.block_storage.get_volume, volume_id)
    await _transfer_call(volume_transfers.required_id, volume, "id", volume_id)
    owner = await _transfer_call(volume_transfers.volume_owner, volume)
    try:
        await volume_transfers.assert_unmanaged(volume, owner)
    except volume_transfers.TransferError as exc:
        raise HTTPException(exc.status_code, exc.detail) from None
    return owner


async def _record_admin_transfer(admin, conn, action: str, resource_id: str):
    # Audit availability must not discard an already-issued once-only key.
    try:
        await rec(admin, conn, resource_type="volume", action=action, status="success", resource_id=resource_id)
    except Exception:
        _logger.warning("Administrator volume transfer audit recording unavailable")


@_volume_transfer_router.post("/volumes/{volume_id}/transfer", status_code=201)
async def transfer_volume(
    volume_id: str,
    req: AdminCreateVolumeTransferRequest | None = None,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    _admin: dict = Depends(require_admin),
):
    """Issue a native source-owner transfer; expose its key only once, privately."""
    owner = await _admin_transfer_source(conn, volume_id)
    try:
        result = await _transfer_call(
            volume_transfers.create_on_connection, conn, volume_id, owner, req.name if req else None
        )
        await _record_admin_transfer(_admin, conn, "volume.transfer_create", volume_id)
        return result
    finally:
        # An unobserved create may already have locked the source volume.
        await _invalidate_transfer_accept(owner)
        await _invalidate_volume_recovery_caches(owner)


@_volume_transfer_router.post("/volumes/transfer/{transfer_id}/accept")
async def accept_admin_volume_transfer(
    transfer_id: str,
    req: AdminAcceptVolumeTransferRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    admin: dict = Depends(require_admin),
):
    """Accept with the original human's verified target-project credential."""
    await _transfer_call(volume_transfers.exact_transfer_id, transfer_id)
    _, volume, source = await _transfer_call(volume_transfers.pending, conn, transfer_id)
    await _admin_transfer_source(conn, volume_transfers.required_id(volume, "id"))
    target = await _transfer_call(
        volume_transfers.admin_destination, conn, admin, req.target_domain_id, req.target_project_id
    )
    try:
        result, source = await _transfer_call(
            volume_transfers.accept_on_connection,
            target,
            conn,
            req.target_project_id,
            transfer_id,
            req.auth_key,
            accepting=True,
        )
    finally:
        await asyncio.to_thread(target.close)
        await _invalidate_volume_recovery_caches(source)
        await _invalidate_volume_recovery_caches(req.target_project_id)
    await _invalidate_transfer_accept(source)
    await _invalidate_transfer_accept(req.target_project_id)
    await _record_admin_transfer(admin, conn, "volume.transfer_accept", transfer_id)
    return result


@_volume_transfer_router.get("/volumes/{volume_id}/transfers")
async def recover_admin_volume_transfer(
    volume_id: str,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    _admin: dict = Depends(require_admin),
):
    return await _transfer_call(volume_transfers.admin_pending_for_volume, conn, volume_id)


@_volume_transfer_router.delete("/volumes/transfer/{transfer_id}", status_code=204)
async def cancel_admin_volume_transfer(
    transfer_id: str,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    _admin: dict = Depends(require_admin),
):
    await _transfer_call(volume_transfers.exact_transfer_id, transfer_id)
    _, volume, owner = await _transfer_call(volume_transfers.pending, conn, transfer_id)
    await _admin_transfer_source(conn, volume_transfers.required_id(volume, "id"))
    try:
        await _transfer_call(volume_transfers.admin_cancel, conn, transfer_id, owner)
        await _record_admin_transfer(_admin, conn, "volume.transfer_cancel", transfer_id)
    finally:
        await _invalidate_transfer_accept(owner)
        await _invalidate_volume_recovery_caches(owner)


router.include_router(_volume_transfer_router)


# ===========================================================================
# 네트워크 관리 (관리자)
# ===========================================================================


class CreateNetworkRequest(BaseModel):
    name: str
    is_external: bool = False
    is_shared: bool = False
    cidr: str | None = None
    enable_dhcp: bool = True


class UpdateNetworkRequest(BaseModel):
    name: str | None = None
    is_shared: bool | None = None


class CreateRouterRequest(BaseModel):
    name: str
    external_network_id: str | None = None


class UpdateRouterRequest(BaseModel):
    name: str | None = None
    external_network_id: str | None = None


class CreateFloatingIpRequest(BaseModel):
    floating_network_id: str


class UpdatePortRequest(BaseModel):
    name: str | None = None


@router.get("/networks/{network_id}", dependencies=[Depends(require_admin)], response_model=AdminNetworkDetail)
async def get_admin_network(network_id: str, conn: openstack.connection.Connection = Depends(get_admin_os_conn)):
    """네트워크 상세 조회 (관리자)."""
    try:
        return await asyncio.to_thread(neutron.get_admin_network_detail, conn, network_id)
    except Exception:
        raise HTTPException(status_code=404, detail="네트워크를 찾을 수 없습니다")


@router.get("/subnets/{subnet_id}", dependencies=[Depends(require_admin)], response_model=AdminSubnetDetail)
async def get_admin_subnet(subnet_id: str, conn: openstack.connection.Connection = Depends(get_admin_os_conn)):
    """서브넷 상세 조회 (관리자)."""
    from openstack.exceptions import HttpException, NotFoundException, ResourceNotFound

    try:
        return await asyncio.to_thread(neutron.get_admin_subnet_detail, conn, subnet_id)
    except (NotFoundException, ResourceNotFound):
        raise HTTPException(status_code=404, detail="서브넷을 찾을 수 없습니다")
    except HttpException as exc:
        status_code = getattr(exc, "status_code", None) or 500
        if status_code >= 500:
            _logger.error("OpenStack upstream error fetching subnet detail for %s: %s", subnet_id, exc, exc_info=True)
            raise HTTPException(status_code=status_code, detail="OpenStack service error")
        raise HTTPException(status_code=status_code, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        _logger.error("Unexpected error fetching admin subnet detail for %s: %s", subnet_id, exc, exc_info=True)
        raise HTTPException(status_code=500, detail="서브넷 상세 조회 실패")


@router.patch("/subnets/{subnet_id}", status_code=204)
async def update_admin_subnet(
    subnet_id: str,
    req: AdminUpdateSubnetRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
    _admin: dict = Depends(require_admin),
):
    """서브넷 수정 (관리자). 요청에 있는 필드만 바꾼다."""
    from openstack.exceptions import HttpException

    if req.gateway_ip is not None:
        await vpn_reserved_ranges.require_platform_subnet_allowed(gateway_ip=str(req.gateway_ip))
    activity = {"resource_type": "subnet", "action": "admin_update", "resource_id": subnet_id}
    try:
        await asyncio.to_thread(neutron.update_admin_subnet, conn, subnet_id, req)
    except Exception as exc:
        await rec(_admin, conn, **activity, status="failed", error_message=str(exc)[:500])
        status = getattr(exc, "status_code", None) if isinstance(exc, HttpException) else None
        if status == 404:
            raise HTTPException(404, "서브넷을 찾을 수 없습니다") from None
        if status == 412:
            raise HTTPException(
                409, {"code": "subnet_revision_conflict", "message": "The subnet changed; reload and retry"}
            ) from None
        if status in (400, 403, 409):
            # Neutron explains which address, pool or router blocks the change.
            raise HTTPException(status, str(exc.details or exc)[:500]) from None
        _logger.warning("Admin subnet update failed for %s: %s", subnet_id, type(exc).__name__)
        raise public_service_error(502, "subnet_update_outcome_unknown") from None
    await rec(_admin, conn, **activity, extra={"fields": sorted(req.model_fields_set - {"expected_revision"})})


@router.post("/networks", dependencies=[Depends(require_admin)], status_code=201)
async def create_network(
    req: CreateNetworkRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """네트워크 생성 (선택적으로 서브넷 포함)."""
    if req.cidr:
        # Admin networks are provider/platform networks that may be (or later become) shared.
        await vpn_reserved_ranges.require_platform_subnet_allowed(cidr=req.cidr)

    def _create():
        try:
            net_kwargs: dict = {
                "name": req.name,
                "is_router_external": req.is_external,
                "is_shared": req.is_shared,
            }
            n = conn.network.create_network(**net_kwargs)
            if req.cidr:
                conn.network.create_subnet(
                    network_id=n.id,
                    name=f"{req.name}-subnet",
                    cidr=req.cidr,
                    ip_version=4,
                    is_dhcp_enabled=req.enable_dhcp,
                )
            return {
                "id": n.id,
                "name": n.name or "",
                "status": n.status or "",
                "is_external": bool(n.is_router_external),
                "is_shared": bool(n.is_shared),
                "subnets": n.subnet_ids or [],
            }
        except Exception as e:
            _logger.warning("네트워크 생성 실패: %s", e)

            raise HTTPException(status_code=400, detail="네트워크 생성 실패")

    try:
        return await asyncio.to_thread(_create)
    except HTTPException:
        raise


@router.put("/networks/{network_id}", dependencies=[Depends(require_admin)])
async def update_network(
    network_id: str,
    req: UpdateNetworkRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """네트워크 수정."""

    def _update():
        kwargs: dict = {}
        if req.name is not None:
            kwargs["name"] = req.name
        if req.is_shared is not None:
            kwargs["is_shared"] = req.is_shared
        try:
            n = conn.network.update_network(network_id, **kwargs)
            return {
                "id": n.id,
                "name": n.name or "",
                "status": n.status or "",
                "is_external": bool(n.is_router_external),
                "is_shared": bool(n.is_shared),
            }
        except Exception as e:
            _logger.warning("네트워크 수정 실패: %s", e)

            raise HTTPException(status_code=400, detail="네트워크 수정 실패")

    try:
        return await asyncio.to_thread(_update)
    except HTTPException:
        raise


@router.delete("/networks/{network_id}", dependencies=[Depends(require_admin)], status_code=204)
async def delete_network(
    network_id: str,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """네트워크 삭제."""

    def _delete():
        try:
            conn.network.delete_network(network_id, ignore_missing=True)
        except Exception as e:
            _logger.warning("네트워크 삭제 실패: %s", e)

            raise HTTPException(status_code=400, detail="네트워크 삭제 실패")

    try:
        await asyncio.to_thread(_delete)
    except HTTPException:
        raise


@router.post("/floating-ips", dependencies=[Depends(require_admin)], status_code=201)
async def create_floating_ip(
    req: CreateFloatingIpRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """Floating IP 생성."""

    def _create():
        try:
            fip = conn.network.create_ip(floating_network_id=req.floating_network_id)
            return {
                "id": fip.id,
                "floating_ip_address": fip.floating_ip_address or "",
                "fixed_ip_address": fip.fixed_ip_address,
                "status": fip.status or "",
                "port_id": fip.port_id,
                "project_id": getattr(fip, "project_id", None),
            }
        except Exception as e:
            _logger.warning("Floating IP 생성 실패: %s", e)

            raise HTTPException(status_code=400, detail="Floating IP 생성 실패")

    try:
        return await asyncio.to_thread(_create)
    except HTTPException:
        raise


@router.delete("/floating-ips/{fip_id}", dependencies=[Depends(require_admin)], status_code=204)
async def delete_floating_ip(
    fip_id: str,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """Floating IP 삭제."""

    def _delete():
        try:
            conn.network.delete_ip(fip_id, ignore_missing=True)
        except Exception as e:
            _logger.warning("Floating IP 삭제 실패: %s", e)

            raise HTTPException(status_code=400, detail="Floating IP 삭제 실패")

    try:
        await asyncio.to_thread(_delete)
    except HTTPException:
        raise


@router.post("/routers", dependencies=[Depends(require_admin)], status_code=201)
async def create_router(
    req: CreateRouterRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """라우터 생성."""

    def _create():
        try:
            kwargs: dict = {"name": req.name}
            if req.external_network_id:
                kwargs["external_gateway_info"] = {"network_id": req.external_network_id}
            r = conn.network.create_router(**kwargs)
            return {
                "id": r.id,
                "name": r.name or "",
                "status": r.status or "",
                "external_gateway_network_id": (r.external_gateway_info or {}).get("network_id"),
                "project_id": getattr(r, "project_id", None),
            }
        except Exception as e:
            _logger.warning("라우터 생성 실패: %s", e)

            raise HTTPException(status_code=400, detail="라우터 생성 실패")

    try:
        return await asyncio.to_thread(_create)
    except HTTPException:
        raise


@router.put("/routers/{router_id}", dependencies=[Depends(require_admin)])
async def update_router(
    router_id: str,
    req: UpdateRouterRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """라우터 수정."""

    def _update():
        kwargs: dict = {}
        if req.name is not None:
            kwargs["name"] = req.name
        if req.external_network_id is not None:
            kwargs["external_gateway_info"] = {"network_id": req.external_network_id} if req.external_network_id else {}
        try:
            r = conn.network.update_router(router_id, **kwargs)
            return {
                "id": r.id,
                "name": r.name or "",
                "status": r.status or "",
                "external_gateway_network_id": (r.external_gateway_info or {}).get("network_id"),
            }
        except Exception as e:
            _logger.warning("라우터 수정 실패: %s", e)

            raise HTTPException(status_code=400, detail="라우터 수정 실패")

    try:
        return await asyncio.to_thread(_update)
    except HTTPException:
        raise


@router.delete("/routers/{router_id}", dependencies=[Depends(require_admin)], status_code=204)
async def delete_router(
    router_id: str,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """라우터 삭제."""

    def _delete():
        try:
            conn.network.delete_router(router_id, ignore_missing=True)
        except Exception as e:
            _logger.warning("라우터 삭제 실패: %s", e)

            raise HTTPException(status_code=400, detail="라우터 삭제 실패")

    try:
        await asyncio.to_thread(_delete)
    except HTTPException:
        raise


@router.put("/ports/{port_id}", dependencies=[Depends(require_admin)])
async def update_port(
    port_id: str,
    req: UpdatePortRequest,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """포트 수정 (이름)."""

    def _update():
        kwargs: dict = {}
        if req.name is not None:
            kwargs["name"] = req.name
        try:
            p = conn.network.update_port(port_id, **kwargs)
            return {
                "id": p.id,
                "name": p.name or "",
                "status": p.status or "",
                "device_owner": p.device_owner or "",
            }
        except Exception as e:
            _logger.warning("포트 수정 실패: %s", e)

            raise HTTPException(status_code=400, detail="포트 수정 실패")

    try:
        return await asyncio.to_thread(_update)
    except HTTPException:
        raise


@router.delete("/ports/{port_id}", dependencies=[Depends(require_admin)], status_code=204)
async def delete_port(
    port_id: str,
    conn: openstack.connection.Connection = Depends(get_admin_os_conn),
):
    """포트 삭제."""

    def _delete():
        try:
            conn.network.delete_port(port_id, ignore_missing=True)
        except Exception as e:
            _logger.warning("포트 삭제 실패: %s", e)

            raise HTTPException(status_code=400, detail="포트 삭제 실패")

    try:
        await asyncio.to_thread(_delete)
    except HTTPException:
        raise


# ===========================================================================
# GPU Quota 관리 (관리자)
# ===========================================================================


class GpuQuotaRequest(BaseModel):
    gpu_type: str  # PCI alias (예: "RTX3090")
    limit: int  # -1 = 무제한


@router.get("/gpu-aliases", dependencies=[Depends(require_admin)])
async def get_gpu_aliases(conn: openstack.connection.Connection = Depends(get_admin_os_conn)):
    """클러스터의 모든 GPU PCI alias 목록 반환 (flavor + Placement API 통합, admin connection 사용)."""
    from app.services.gpu_inventory import get_all_gpu_aliases

    aliases = await get_all_gpu_aliases(conn)
    return {"aliases": aliases}


@router.get("/gpu-quotas/defaults", dependencies=[Depends(require_admin)])
async def get_default_gpu_quotas(conn: openstack.connection.Connection = Depends(get_admin_os_conn)):
    """전체 프로젝트 기본 GPU quota 조회."""
    try:
        from app.services.gpu_quota import DEFAULT_PROJECT_ID, get_project_gpu_quotas

        return await get_project_gpu_quotas(conn, DEFAULT_PROJECT_ID)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="GPU quota 서비스를 사용할 수 없습니다") from exc


@router.put("/gpu-quotas/defaults", dependencies=[Depends(require_admin)])
async def set_default_gpu_quota(
    req: GpuQuotaRequest, conn: openstack.connection.Connection = Depends(get_admin_os_conn)
):
    """전체 프로젝트 기본 GPU quota 설정 (upsert)."""
    try:
        from app.services.gpu_quota import DEFAULT_PROJECT_ID, set_project_gpu_quota

        quota = await set_project_gpu_quota(conn, DEFAULT_PROJECT_ID, req.gpu_type, req.limit)
        await invalidate("afterglow:nova:*:flavors")
        return quota
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail="GPU quota 서비스를 사용할 수 없습니다") from exc


@router.delete("/gpu-quotas/defaults/{gpu_type}", dependencies=[Depends(require_admin)], status_code=204)
async def delete_default_gpu_quota(gpu_type: str, conn: openstack.connection.Connection = Depends(get_admin_os_conn)):
    """전체 프로젝트 기본 GPU quota 삭제 (기본값 0으로 복귀)."""
    try:
        from app.services.gpu_quota import DEFAULT_PROJECT_ID, delete_project_gpu_quota

        await delete_project_gpu_quota(conn, DEFAULT_PROJECT_ID, gpu_type)
        await invalidate("afterglow:nova:*:flavors")
    except Exception as exc:
        raise HTTPException(status_code=503, detail="GPU quota 서비스를 사용할 수 없습니다") from exc


_PROJECT_GPU_QUOTA = [Depends(require_admin), Depends(space_deps.require_managed_project_path)]


@router.get("/gpu-quotas/{project_id}", dependencies=_PROJECT_GPU_QUOTA)
async def get_gpu_quotas(project_id: str, conn: openstack.connection.Connection = Depends(get_admin_os_conn)):
    """프로젝트의 GPU quota 목록 + 현재 사용량 조회."""
    try:
        from app.services.gpu_quota import get_effective_gpu_quota_status

        return await get_effective_gpu_quota_status(conn, project_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="GPU quota 서비스를 사용할 수 없습니다") from exc


@router.put("/gpu-quotas/{project_id}", dependencies=_PROJECT_GPU_QUOTA)
async def set_gpu_quota(
    project_id: str, req: GpuQuotaRequest, conn: openstack.connection.Connection = Depends(get_admin_os_conn)
):
    """프로젝트의 GPU quota 설정 (upsert)."""
    try:
        from app.services.gpu_quota import set_project_gpu_quota

        quota = await set_project_gpu_quota(conn, project_id, req.gpu_type, req.limit)
        await invalidate(f"afterglow:nova:{project_id}:flavors")
        return quota
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail="GPU quota 서비스를 사용할 수 없습니다") from exc


@router.delete("/gpu-quotas/{project_id}/{gpu_type}", dependencies=_PROJECT_GPU_QUOTA, status_code=204)
async def delete_gpu_quota(
    project_id: str, gpu_type: str, conn: openstack.connection.Connection = Depends(get_admin_os_conn)
):
    """프로젝트의 특정 GPU quota 삭제 (기본값으로 폴백)."""
    try:
        from app.services.gpu_quota import delete_project_gpu_quota

        await delete_project_gpu_quota(conn, project_id, gpu_type)
        await invalidate(f"afterglow:nova:{project_id}:flavors")
    except Exception as exc:
        raise HTTPException(status_code=503, detail="GPU quota 서비스를 사용할 수 없습니다") from exc


# ===========================================================================
# 시스템 버전 정보
# ===========================================================================

_admin_start_time: float = __import__("time").time()


_backend_version: str = read_app_version()


@router.get("/service-versions", response_model=ServiceVersions, dependencies=[Depends(require_admin)])
async def admin_service_versions(
    request: Request,
    token_info: dict = Depends(require_admin),
    conn: openstack.connection.Connection = Depends(get_os_conn),
):
    """Observe advertised native API versions without inferring software releases."""
    return await observe_service_versions(
        conn, token_info, native_access=getattr(request.state, "_afterglow_native_access", None)
    )


@router.get("/version", dependencies=[Depends(require_admin)])
async def admin_version():
    """플랫폼 버전, 런타임, 의존성, Git 정보 반환."""
    import importlib.metadata
    import platform
    import subprocess
    import time

    # 의존성 버전
    deps: dict = {}
    for pkg in ("fastapi", "openstacksdk", "python-keystoneclient", "pydantic", "uvicorn"):
        try:
            deps[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            deps[pkg] = None

    # Git 정보 (Docker 환경에서는 없을 수 있음)
    def _git(args: list[str]) -> str | None:
        try:
            result = subprocess.run(
                ["git"] + args,
                capture_output=True,
                text=True,
                timeout=3,
                cwd="/app",
            )
            return result.stdout.strip() or None
        except Exception:
            return None

    git_commit = _git(["rev-parse", "--short", "HEAD"])
    git_tag = _git(["describe", "--tags", "--abbrev=0"])
    git_branch = _git(["rev-parse", "--abbrev-ref", "HEAD"])

    return {
        "platform": {
            "backend_version": _backend_version,
        },
        "runtime": {
            "python_version": platform.python_version(),
            "uptime_seconds": int(time.time() - _admin_start_time),
        },
        "dependencies": deps,
        "git": {
            "commit": git_commit,
            "tag": git_tag,
            "branch": git_branch,
        },
    }
