"""A managed resident GPU instance never expires unless somebody chose an expiry.

Releases up to 1.58.10 filled in one calendar month for a resident instance. That default is recognised by its exact
values and replaced once; afterwards it cannot match again. A linked instance belongs to a user and keeps the schedule
of an ordinary instance. The identity proof is the registry row, never the label on the server alone.
"""

from __future__ import annotations

import logging
import secrets
from collections.abc import Mapping
from typing import Any

from fastapi import HTTPException

from app.models.db import GpuResidentInstance
from app.models.instance_usage import aware_timestamp
from app.services import gpu_reservations as base
from app.services import instance_usage as usage
from app.services.cache import invalidate
from app.services.work_dispatcher import DispatcherUnavailable

_logger = logging.getLogger(__name__)
_RESIDENT = "afterglow_gpu_resident_id"
REASON = "GPU resident instance; kept running for scheduled reservations."


def _label(server: Any) -> str | None:
    metadata = base._native_field(server, "metadata", {})
    label = metadata.get(_RESIDENT) if isinstance(metadata, Mapping) else None
    return label if isinstance(label, str) and label else None


def is_default(server: Any) -> bool:
    """Whether the schedule is exactly what an earlier release filled in, or was removed altogether.

    Every explicit change leaves another expiry, action or reason, or an attribution.
    """
    try:
        schedule = usage.parse_schedule(server)
    except HTTPException:
        return False
    if schedule is None:
        return True
    return (
        schedule.source == "gpu-reservation"
        and schedule.expiry_action == "warn"
        and schedule.reason == REASON
        and schedule.state in {"active", "complete"}
        and schedule.extended_at is None
        and schedule.expires_at is not None
        and aware_timestamp(schedule.expires_at) == usage.calendar_month_after(aware_timestamp(schedule.starts_at))
    )


async def _registered(server: Any) -> bool:
    """The registry names exactly this server as a managed resident of its project."""
    label = _label(server)
    if label is None or base.get_session_factory() is None:
        return False
    async with base._storage() as session:
        row = await session.get(GpuResidentInstance, label)
    return (
        row is not None
        and row.management == "managed"
        and row.status != "removing"
        and row.instance_id == base._native_field(server, "id")
        and row.project_id == base._native_field(server, "project_id")
    )


async def apply_locked(conn, server: Any, lease) -> bool:
    """Replace the default under the caller's usage lease. True when the server now has no expiry."""
    if not is_default(server) or not await _registered(server):
        return False
    from app.services.gpu_resident import _resident_usage_schedule

    changes = usage.creation_metadata({}, _resident_usage_schedule())
    if usage.parse_schedule(server) is not None:
        # An enrolled schedule keeps its version, start and source.
        changes = {
            usage.METADATA_PREFIX + "expires_at": usage.NEVER,
            usage.METADATA_PREFIX + "state": "active",
            usage.METADATA_PREFIX + "last_error": "",
            usage.METADATA_PREFIX + "revision": secrets.token_hex(16),
        }
    await usage.write_schedule_metadata(conn, server, changes, lease=lease)
    server_id, project_id = base._native_field(server, "id"), base._native_field(server, "project_id")
    _logger.info("Removed the default expiry of a resident GPU instance (server=%s)", server_id)
    from app.services.instance_usage_governance import close_deleted_instance_requests

    await close_deleted_instance_requests(conn, project_id, server_id, status="stale")
    for pattern in ("instances", "servers"):
        await invalidate(f"afterglow:nova:{project_id}:{pattern}")
    await invalidate("afterglow:admin:instances*")
    return True


async def remove_default(conn, row: GpuResidentInstance, server: Any) -> None:
    """Worker entry: correct one instance; a failure is retried on the next tick and never blocks the instance."""
    if row.management != "managed" or _label(server) != row.resident_id or not is_default(server):
        return
    from app.services import gpu_resident_resize

    try:
        async with usage.usage_lease(conn, row.project_id, row.instance_id) as lease:
            if lease is None or await gpu_resident_resize.changing(server):
                return
            fresh = await usage.sdk_call(usage.safe_compute_proxy(conn).get_server, row.instance_id)
            usage.require_server_scope(conn, fresh, row.instance_id)
            await apply_locked(conn, fresh, lease)
    except DispatcherUnavailable:
        raise
    except Exception:
        _logger.warning("Resident expiry could not be corrected (resident=%s)", row.resident_id, exc_info=True)
