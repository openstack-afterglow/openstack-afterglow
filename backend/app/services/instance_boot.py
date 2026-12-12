"""Read the latest guest boot observation for an authorized Nova server."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from time import time
from uuid import UUID

from app.services.prom_query import is_safe_label_value, query_instant_multi

_MAX_SAMPLE_AGE_SECONDS = 120
_QUERY_TIMEOUT_SECONDS = 2


async def guest_last_boot_at(instance_id: str, project_id: str | None) -> str | None:
    """Return UTC boot time only when current, exactly scoped series agree."""
    if not is_safe_label_value(instance_id) or not is_safe_label_value(project_id):
        return None
    try:
        if str(UUID(instance_id)) != instance_id:
            return None
    except ValueError:
        return None

    metric = f'node_boot_time_seconds{{instance_id="{instance_id}",project_id="{project_id}"}}'
    age = f"(time() - timestamp({metric}))"
    # Prometheus instant vectors can reuse old samples within the lookback window.
    # Filter on the source sample time, not the time at which the query evaluated.
    query = f"{metric} and (({age} >= 0) <= {_MAX_SAMPLE_AGE_SECONDS})"
    try:
        async with asyncio.timeout(_QUERY_TIMEOUT_SECONDS):
            series = await query_instant_multi(query)
    except Exception:
        # Telemetry is optional; an upstream error or malformed response must not fail the detail.
        return None

    boot_time = None
    now = time()
    for labels, value in series:
        if labels.get("instance_id") != instance_id or labels.get("project_id") != project_id:
            return None
        if not (0 < value <= now) or (boot_time is not None and value != boot_time):
            return None
        boot_time = value
    return datetime.fromtimestamp(boot_time, UTC).isoformat() if boot_time is not None else None
