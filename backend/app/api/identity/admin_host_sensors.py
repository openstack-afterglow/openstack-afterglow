"""Admin-only host temperatures and GPU readings of the hypervisor page."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import CacheMode, cache_mode, get_admin_os_conn, require_admin, run_with_admin_connection
from app.services import host_sensors
from app.services.cache import cached_call_stale_while_revalidate, ttl_normal
from app.services.host_sensors import HostSensorsResponse

if TYPE_CHECKING:
    import openstack

_logger = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(require_admin)])


async def _collect_in_background() -> dict:
    return await host_sensors.collect(lambda: run_with_admin_connection(host_sensors.read_instances))


@router.get("/host-sensors", response_model=HostSensorsResponse)
async def get_host_sensors(
    conn: openstack.connection.Connection = Depends(get_admin_os_conn), cm: CacheMode = Depends(cache_mode)
) -> dict:
    """Host temperatures and the GPU readings that guests report, from Prometheus.

    All administrators share one snapshot, so the number of open pages does not change the query load.
    """

    async def collect() -> dict:
        return await host_sensors.collect(lambda: asyncio.to_thread(host_sensors.read_instances, conn))

    try:
        return await cached_call_stale_while_revalidate(
            host_sensors.CACHE_KEY,
            ttl_normal(),
            collect,
            background=_collect_in_background,
            stale_ttl=ttl_normal(),
            enabled=cm.enabled,
            refresh=cm.refresh,
        )
    except host_sensors.SensorsUnavailable:
        raise HTTPException(status_code=503, detail="prometheus_unavailable") from None
    except Exception:
        _logger.warning("Host sensor snapshot failed", exc_info=True)
        raise HTTPException(status_code=500, detail="호스트 온도·GPU 실측 조회 실패") from None
