"""Keep the exporter security groups on every GPU server, whichever path created or resized it.

Creation attaches node_exporter and dcgm_exporter groups, but a server can still lack them: the attach failed
and creation continued, the server was resized onto a GPU flavor, it predates the groups, or another client
created it. This background role re-attaches the missing groups so Prometheus can reach the guest exporters.
The guest installer itself cannot be pushed into a running server; its owner runs ``afterglow-gpu``.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.config import get_settings
from app.services import neutron
from app.services.gpu_inventory import is_gpu_flavor
from app.services.work_dispatcher import checkpoint, close_connection, open_connection, run_native

_logger = logging.getLogger(__name__)

RECONCILE_INTERVAL_SECONDS = 600
# Servers still being built or failed have no stable ports to change.
_SKIPPED_STATUSES = frozenset({"BUILD", "ERROR", "DELETED", "SOFT_DELETED"})


def _is_gpu_server(server: Any, settings) -> bool:
    flavor = server.flavor or {}
    name = flavor.get("original_name") or ""
    prefix = settings.gpu_flavor_prefix
    return bool(prefix and name.startswith(prefix)) or is_gpu_flavor(flavor or None)


def _attached_group_names(server: Any) -> set[str]:
    return {group.get("name") for group in server.security_groups or [] if isinstance(group, dict)}


def gpu_servers_missing_exporter_groups(conn, settings) -> list[tuple[str, str]]:
    """Return (server_id, project_id) of every GPU server, in any project, lacking an exporter group."""
    required = {settings.node_exporter_sg_name, settings.dcgm_exporter_sg_name}
    missing: list[tuple[str, str]] = []
    for server in conn.compute.servers(details=True, all_projects=True):
        if server.status in _SKIPPED_STATUSES or not server.project_id or not _is_gpu_server(server, settings):
            continue
        if not required <= _attached_group_names(server):
            missing.append((server.id, server.project_id))
    return missing


def attach_exporter_groups(conn, settings, server_id: str, project_id: str) -> list[str]:
    """Ensure the project's exporter groups and add the ones the server lacks. Returns the added group names."""
    group_ids = neutron.ensure_gpu_monitoring_sg_ids(conn, project_id, settings)
    server = conn.compute.get_server(server_id)
    attached = _attached_group_names(server)
    added: list[str] = []
    for group_id, name in zip(group_ids, (settings.node_exporter_sg_name, settings.dcgm_exporter_sg_name), strict=True):
        if name in attached:
            continue
        # By ID: Nova resolves a group name in the admin caller's project, not in the server's project.
        conn.compute.add_security_group_to_server(server, {"name": group_id})
        added.append(name)
    return added


async def reconcile(conn, settings) -> int:
    """Attach missing exporter groups to every GPU server; one server's failure never stops the others."""
    missing = await run_native(gpu_servers_missing_exporter_groups, conn, settings)
    repaired = 0
    for server_id, project_id in missing:
        await checkpoint()
        try:
            added = await run_native(attach_exporter_groups, conn, settings, server_id, project_id)
        except Exception:
            _logger.warning("GPU exporter security groups could not be attached (server=%s)", server_id, exc_info=True)
            continue
        if added:
            repaired += 1
            _logger.info("Attached GPU exporter security groups %s (server=%s)", ",".join(added), server_id)
    return repaired


async def reconciliation_loop() -> None:
    """Dispatcher-owned role; runs only while automatic monitoring security groups are configured."""
    from app.services.keystone import get_admin_project_connection

    while True:
        try:
            settings = get_settings()
            if settings.monitoring_auto_sg_enabled and settings.monitoring_scrape_cidr:
                await checkpoint()
                conn = await open_connection(get_admin_project_connection)
                try:
                    await reconcile(conn, settings)
                finally:
                    await close_connection(conn)
        except asyncio.CancelledError:
            raise
        except Exception:
            _logger.warning("GPU exporter security group reconciliation unavailable", exc_info=True)
        await asyncio.sleep(RECONCILE_INTERVAL_SECONDS)
