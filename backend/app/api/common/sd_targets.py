"""Prometheus http_sd 타깃 엔드포인트 — GET /api/sd/prometheus/targets.

GPU 게스트의 설치기는 POST /api/v1/sd/dcgm/register 로 스스로 보고한다. 서버는 요청 값을 신뢰하지 않고
Nova에서 인스턴스·IP를 읽어 dcgm_exporter 포트를 직접 확인한 뒤에만 등록한다.
"""

from __future__ import annotations

import asyncio
import hmac
import ipaddress
import json
import logging
import time
from uuid import UUID

import httpx
import openstack as openstack_lib
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.config import get_settings
from app.rate_limit import limiter
from app.services.cache import cached_call, ttl_slow
from app.services.gpu_inventory import is_gpu_flavor

_logger = logging.getLogger(__name__)

router = APIRouter()

# instance_id → JSON({"registered_at": epoch}) 해시. 존재하지 않는 인스턴스는 SD 조회 때 정리한다.
_REGISTERED_KEY = "afterglow:sd:dcgm:registered"
_PROBE_TIMEOUT_SECONDS = 5.0
_DCGM_SAMPLE_MARKER = "DCGM_FI_DEV_GPU_UTIL"
_STALE_REGISTRATION_SECONDS = 600


def _verify_sd_token(request: Request) -> None:
    settings = get_settings()
    expected = settings.monitoring_sd_token
    if not expected:
        raise HTTPException(status_code=503, detail="monitoring_sd_token이 설정되지 않았습니다")
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authorization Bearer 토큰이 필요합니다")
    token = auth[len("Bearer ") :]
    if not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=401, detail="유효하지 않은 SD 토큰")


def _build_admin_conn() -> openstack_lib.connection.Connection:
    """admin 자격으로 admin 프로젝트에 스코프된 연결 반환."""
    s = get_settings()
    return openstack_lib.connect(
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


def _ipv4(values: list[str]) -> list[ipaddress.IPv4Address]:
    found = []
    for value in values:
        try:
            parsed = ipaddress.ip_address(value)
        except ValueError:
            continue
        if parsed.version == 4:
            found.append(parsed)
    return found


def _scrape_address(addresses: dict | None) -> str:
    """Pick the address Prometheus scrapes.

    1. A private fixed IPv4 on a network without a floating IP: a provider network Afterglow routes to directly.
       A VM on both a public provider network and an internal one is scraped on the internal address: the
       exporter security group admits the scrape CIDR, and traffic to the public address leaves through the
       gateway.
    2. A floating IPv4: a tenant network behind a router is reachable only through its floating IP.
    3. Any fixed address: the first private IPv4, else the first IPv4, else the first.
    """
    direct: list[str] = []
    fixed: list[str] = []
    floating: list[str] = []
    for net_addrs in (addresses or {}).values():
        net_fixed = [a["addr"] for a in net_addrs if a.get("OS-EXT-IPS:type") == "fixed" and a.get("addr")]
        net_floating = [a["addr"] for a in net_addrs if a.get("OS-EXT-IPS:type") == "floating" and a.get("addr")]
        fixed += net_fixed
        floating += net_floating
        if not net_floating:
            direct += net_fixed
    direct_private = next((str(item) for item in _ipv4(direct) if item.is_private), None)
    if direct_private:
        return direct_private
    floating_ipv4 = _ipv4(floating)
    if floating_ipv4:
        return str(floating_ipv4[0])
    fixed_ipv4 = _ipv4(fixed)
    private = next((str(item) for item in fixed_ipv4 if item.is_private), None)
    return private or (str(fixed_ipv4[0]) if fixed_ipv4 else (fixed[0] if fixed else ""))


def _collect_targets() -> list[dict]:
    """모든 VM의 node_exporter + dcgm_exporter 타깃 그룹 반환.

    admin 연결로 all_tenants 조회. limit=100으로 페이지 크기를 제한하며
    openstacksdk가 자동 페이지네이션으로 전체 결과를 순회한다.
    각 그룹의 "active"는 Nova 상태가 ACTIVE인지다. 응답에서는 ACTIVE 그룹만 내보내지만(정지·shelve VM은
    수집해도 항상 실패한다) 등록 정리는 Nova에 존재하는지로 판단하므로 비활성 그룹도 수집 결과에 남긴다.
    """
    settings = get_settings()
    conn = _build_admin_conn()
    groups: list[dict] = []
    for s in conn.compute.servers(details=True, all_tenants=True, limit=100):
        flavor_name = ""
        if s.flavor:
            flavor_name = s.flavor.get("original_name") or s.flavor.get("id") or ""
        # The embedded flavor carries extra_specs, so GPU flavors without the configured name prefix count too.
        is_gpu = flavor_name.startswith(settings.gpu_flavor_prefix) or is_gpu_flavor(s.flavor or None)

        ip = _scrape_address(s.addresses)
        if not ip:
            continue

        base_labels = {
            "instance": s.name or s.id,
            "instance_id": s.id,
            "project_id": s.project_id or "",
            "flavor": flavor_name,
            # Not "gpu": a target label would overwrite DCGM's per-device `gpu` index on every sample.
            "gpu_flavor": "true" if is_gpu else "false",
        }
        active = s.status == "ACTIVE"
        groups.append(
            {
                "targets": [f"{ip}:{settings.node_exporter_port}"],
                "labels": {**base_labels, "job": "node_exporter"},
                "active": active,
            }
        )
        if is_gpu:
            groups.append(
                {
                    "targets": [f"{ip}:{settings.dcgm_exporter_port}"],
                    "labels": {**base_labels, "job": "dcgm_exporter"},
                    "active": active,
                }
            )
    return groups


async def _registered_instances() -> dict[str, int]:
    """등록 저장소 조회(instance_id → 등록 epoch). 저장소 장애는 flavor 기반 기본 타깃을 막지 않도록 빈 값으로 처리한다."""
    try:
        from app.services.cache import _get_client

        raw = await _get_client().hgetall(_REGISTERED_KEY)
    except Exception:
        _logger.warning("SD registration store unavailable", exc_info=True)
        return {}
    registered: dict[str, int] = {}
    for key, value in raw.items():
        instance_id = key.decode() if isinstance(key, bytes) else str(key)
        try:
            registered[instance_id] = int(json.loads(value)["registered_at"])
        except (ValueError, KeyError, TypeError):
            registered[instance_id] = 0
    return registered


async def _forget_registrations(instance_ids: set[str]) -> None:
    if not instance_ids:
        return
    try:
        from app.services.cache import _get_client

        await _get_client().hdel(_REGISTERED_KEY, *instance_ids)
    except Exception:
        _logger.warning("SD registration prune failed", exc_info=True)


def _merge_registered(groups: list[dict], registered: dict[str, int]) -> tuple[list[dict], set[str]]:
    """등록된 인스턴스에 dcgm_exporter 그룹을 추가한다. (병합 결과, 정리할 stale id) 반환.

    IP·label은 같은 인스턴스의 node_exporter 그룹(Nova 유래)에서 복사하므로 보고된 값은 쓰지 않는다.
    Nova 목록(캐시 최대 TTL)에 없는 id는 등록 후 10분이 지난 경우에만 stale로 본다.
    """
    settings = get_settings()
    nodes = {g["labels"]["instance_id"]: g for g in groups if g["labels"].get("job") == "node_exporter"}
    has_dcgm = {g["labels"]["instance_id"] for g in groups if g["labels"].get("job") == "dcgm_exporter"}
    merged = list(groups)
    for instance_id in sorted(registered.keys() & nodes.keys() - has_dcgm):
        node = nodes[instance_id]
        host = node["targets"][0].rsplit(":", 1)[0]
        merged.append(
            {
                "targets": [f"{host}:{settings.dcgm_exporter_port}"],
                "labels": {**node["labels"], "job": "dcgm_exporter", "registered": "true"},
                "active": node.get("active", True),
            }
        )
    now = time.time()
    stale = (
        {i for i, at in registered.items() if i not in nodes and now - at > _STALE_REGISTRATION_SECONDS}
        if nodes
        else set()
    )
    return merged, stale


def _lookup_registration_target(instance_id: str) -> tuple[str, str]:
    """Nova에서 인스턴스를 읽어 (status, fixed IP) 반환. 없으면 ('', '')."""
    conn = _build_admin_conn()
    server = conn.compute.find_server(instance_id, ignore_missing=True)
    if server is None:
        return "", ""
    return server.status or "", _scrape_address(server.addresses)


class DcgmRegistration(BaseModel):
    instance_id: UUID


@router.post("/dcgm/register")
@limiter.limit("10/minute")
async def register_dcgm_exporter(request: Request, body: DcgmRegistration):
    """GPU 게스트 설치기가 호출한다. 인증 값은 없다.

    서버가 Nova에서 해당 인스턴스의 fixed IP를 읽고 dcgm_exporter 포트에서 GPU 샘플을 직접 확인한 경우에만
    등록한다. 요청 본문의 값은 인스턴스 식별에만 쓰이며 IP·label은 전부 Nova에서 가져온다.
    """
    instance_id = str(body.instance_id)
    settings = get_settings()
    try:
        status, ip = await asyncio.to_thread(_lookup_registration_target, instance_id)
    except Exception:
        _logger.exception("SD registration Nova lookup failed")
        raise HTTPException(status_code=503, detail="인스턴스를 조회할 수 없습니다") from None
    if not status:
        raise HTTPException(status_code=404, detail="인스턴스를 찾을 수 없습니다")
    if status != "ACTIVE":
        raise HTTPException(status_code=409, detail=f"인스턴스 상태가 ACTIVE가 아닙니다: {status}")
    if not ip:
        raise HTTPException(status_code=409, detail="인스턴스에 fixed IP가 없습니다")

    url = f"http://{ip}:{settings.dcgm_exporter_port}/metrics"
    try:
        async with httpx.AsyncClient(timeout=_PROBE_TIMEOUT_SECONDS, trust_env=False) as probe:
            response = await probe.get(url)
        ready = response.status_code == 200 and _DCGM_SAMPLE_MARKER in response.text
    except httpx.HTTPError:
        ready = False
    if not ready:
        error = HTTPException(
            status_code=502,
            detail="Afterglow가 dcgm_exporter 포트에서 GPU 메트릭을 확인하지 못했습니다. 보안 그룹과 exporter 상태를 확인하세요",
        )
        # Fixed text only (the caller is anonymous): safe to show the installer.
        error._afterglow_safe_public_detail = True
        raise error

    try:
        from app.services.cache import _get_client

        await _get_client().hset(_REGISTERED_KEY, instance_id, json.dumps({"registered_at": int(time.time())}))
    except Exception:
        _logger.exception("SD registration store write failed")
        raise HTTPException(status_code=503, detail="등록 저장소를 사용할 수 없습니다") from None
    return {"instance_id": instance_id, "target": f"{ip}:{settings.dcgm_exporter_port}", "registered": True}


def _collect_libvirt_targets() -> list[dict]:
    """모든 compute 노드의 libvirt_exporter 타깃 반환.

    Nova admin 연결로 hypervisors 목록을 조회, host_ip:libvirt_exporter_port 를 단일 그룹으로 노출.
    libvirt_exporter가 hypervisor 측에서 실행되므로 게스트 OS의 node_exporter 설치 여부와 무관하게
    모든 VM의 메트릭을 커버한다.
    """
    settings = get_settings()
    conn = _build_admin_conn()
    targets: list[str] = []
    for hv in conn.compute.hypervisors(details=True):
        host_ip = getattr(hv, "host_ip", None) or hv.name
        if host_ip:
            targets.append(f"{host_ip}:{settings.libvirt_exporter_port}")
    return [{"targets": targets, "labels": {"job": "libvirt_exporter"}}] if targets else []


@router.get("/prometheus/targets")
async def prometheus_sd_targets(request: Request):
    """Prometheus http_sd_config 호환 타깃 목록 반환.

    Nova 상태가 ACTIVE인 VM의 fixed IP:node_exporter_port + fixed IP:dcgm_exporter_port (GPU flavor 또는 설치기
    자가 등록 VM) 노출. SHUTOFF·SHELVED 등 비활성 VM은 제외하되 설치기 등록은 유지한다.
    Nova 수집 결과는 60초 Redis 캐시로 부하를 제어하며, 등록 목록은 매 요청 병합하므로 즉시 반영된다.
    인증: Bearer 토큰 (monitoring_sd_token 설정값).
    """
    _verify_sd_token(request)
    try:
        groups = await cached_call(
            "afterglow:sd:prometheus:targets",
            ttl_slow(),
            _collect_targets,
        )
    except HTTPException:
        raise
    except Exception:
        _logger.exception("SD 타깃 수집 실패")
        raise HTTPException(status_code=503, detail="SD 타깃 수집 실패")
    merged, stale = _merge_registered(groups, await _registered_instances())
    await _forget_registrations(stale)
    # Prometheus http_sd format: targets and labels only. A group cached before "active" existed counts as active.
    return [{"targets": g["targets"], "labels": g["labels"]} for g in merged if g.get("active", True)]


@router.get("/prometheus/libvirt-targets")
async def prometheus_libvirt_sd_targets(request: Request):
    """Prometheus http_sd_config 호환 libvirt_exporter 타깃 목록 반환.

    compute 노드별 host_ip:libvirt_exporter_port 를 단일 그룹으로 노출.
    kolla `enable_prometheus_libvirt_exporter: yes` 설정 후 reconfigure 필요.
    인증: Bearer 토큰 (monitoring_sd_token 설정값).
    """
    _verify_sd_token(request)
    try:
        return await cached_call(
            "afterglow:sd:prometheus:libvirt-targets",
            ttl_slow(),
            _collect_libvirt_targets,
        )
    except HTTPException:
        raise
    except Exception:
        _logger.exception("libvirt SD 타깃 수집 실패")
        raise HTTPException(status_code=503, detail="libvirt SD 타깃 수집 실패")
