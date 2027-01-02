"""Limits, project allocations and real use of every domain in one bounded answer.

The native services have no "quota of all projects" call, so the totals need two
reads per project. They run behind the request: at most ``_NATIVE_READS`` at once
in this process, once per domain, cached for a short time. The answer waits a
moment and marks the rest ``pending``; the page asks again only for those.

``None`` always means "could not be read". It is never zero or unlimited.
"""

from __future__ import annotations

import asyncio
import logging
import weakref
from collections import defaultdict
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select

from app.api.common.errors import public_service_error
from app.models.domain_quotas import DomainQuotaOperation, DomainQuotaPolicy
from app.services import domain_quotas, identity_directory, keystone, space_policy
from app.services.cache import cached_call

_logger = logging.getLogger(__name__)

# The resources people plan with. Everything else is shown for one opened domain.
SUMMARY_FIELDS = ("cores", "ram", "gigabytes", "instances")
PROJECT_PAGE = 50
TTL_SECONDS = 60
WAIT_SECONDS = 2.5
_NATIVE_READS = 8
_DOMAINS_AT_ONCE = 4
_UNMANAGED = frozenset({"account", "personal"})

_gates: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def _gate():
    """Shared by all requests of one event loop, so several open pages do not add up."""
    loop = asyncio.get_running_loop()
    if loop not in _gates:
        _gates[loop] = (asyncio.Semaphore(_NATIVE_READS), asyncio.Semaphore(_DOMAINS_AT_ONCE))
    return _gates[loop]


async def _read(projects, keys):
    """Native entries of these projects on an own connection; the request may be gone already."""
    reads, domains = _gate()
    async with domains:
        conn = await domain_quotas._call(keystone.get_admin_project_connection, shared_token=True)
        try:
            return await domain_quotas._entries(conn, projects, set(keys), gate=reads)
        finally:
            await domain_quotas._call(conn.close)


async def _totals(projects):
    entries = await _read(projects, SUMMARY_FIELDS) if projects else {}
    unread = sum(any(entries[project["id"], key] is None for key in SUMMARY_FIELDS) for project in projects)
    allocations = domain_quotas._allocations(entries, projects, SUMMARY_FIELDS)
    usage = domain_quotas._usage(entries, projects, SUMMARY_FIELDS)
    return {
        "allocated": {key: allocations[key]["limit"] for key in SUMMARY_FIELDS},
        "in_use": {key: usage[key]["in_use"] for key in SUMMARY_FIELDS},
        "unread_projects": unread,
        "observed_at": datetime.now(UTC).isoformat(),
    }


async def _policies():
    """Stored limits and domains with an unsettled native call."""
    async with domain_quotas._session() as session:
        rows = (await session.execute(select(DomainQuotaPolicy))).scalars().all()
        unsettled = await session.execute(
            select(DomainQuotaOperation.domain_id)
            .where(DomainQuotaOperation.status.in_(domain_quotas._OPEN_STATUSES))
            .distinct()
        )
        return {row.domain_id: dict(row.ceilings) for row in rows}, set(unsettled.scalars())


async def _collect(tasks, wait):
    if tasks:
        await asyncio.wait(tasks.values(), timeout=wait)
    result = {}
    for domain_id, task in tasks.items():
        if not task.done():
            # The shared cache flight goes on; only this caller stops waiting for it.
            task.cancel()
            result[domain_id] = {"state": "pending"}
        elif task.exception() is not None:
            _logger.warning("Quota totals of one domain are unavailable", exc_info=task.exception())
            result[domain_id] = {"state": "unavailable"}
        else:
            result[domain_id] = {"state": "ready", **task.result()}
    return result


async def summary(conn, *, domain_ids=None, refresh=False, wait=WAIT_SECONDS) -> dict:
    """Every domain, or only ``domain_ids`` when the page asks again for unfinished rows."""
    directory, policies = await asyncio.gather(
        identity_directory.project_directory(conn, refresh=refresh and not domain_ids),
        _policies(),
        return_exceptions=True,
    )
    if isinstance(directory, BaseException):
        raise directory
    if not directory["domains"] and not directory["domains_complete"]:
        raise public_service_error(503, "quota_domain_directory_unavailable")
    limits, unsettled = (None, None) if isinstance(policies, BaseException) else policies
    if limits is None:
        _logger.warning("Stored domain quota limits are unavailable", exc_info=policies)
    # A cut project list would make every total too small, so nothing is summed then.
    projects = defaultdict(list) if directory["complete"] else None
    if projects is not None:
        for project in directory["items"]:
            projects[project["domain_id"]].append(project)
    # System spaces offer no quota management, so they are not listed at all.
    wanted = [
        row
        for row in directory["domains"]
        if row["kind"] not in _UNMANAGED and (domain_ids is None or row["id"] in domain_ids)
    ]
    tasks = {}
    if projects is not None:
        for row in wanted:
            if row["kind"] in _UNMANAGED:
                continue
            own = [{"id": project["id"]} for project in projects[row["id"]]]

            async def load(own=own):
                return await _totals(own)

            tasks[row["id"]] = asyncio.create_task(
                cached_call(domain_quotas.summary_key(row["id"]), TTL_SECONDS, load, refresh=refresh)
            )
    totals = await _collect(tasks, wait)
    items = []
    for row in wanted:
        managed = row["kind"] not in _UNMANAGED
        items.append(
            {
                **row,
                "managed": managed,
                "project_count": None if projects is None else len(projects[row["id"]]),
                "limits": {} if not managed else None if limits is None else limits.get(row["id"], {}),
                "unsettled": None if unsettled is None else row["id"] in unsettled,
                "allocated": None,
                "in_use": None,
                "unread_projects": None,
                "observed_at": None,
                **({"state": "unmanaged"} if not managed else totals.get(row["id"], {"state": "unavailable"})),
            }
        )
    return {
        "fields": list(SUMMARY_FIELDS),
        "items": items,
        "complete": directory["domains_complete"] and directory["complete"],
        "limits_available": limits is not None,
        "pending": sum(item["state"] == "pending" for item in items),
    }


async def project_page(conn, domain_id: str, *, offset: int = 0, limit: int = PROJECT_PAGE, refresh=False) -> dict:
    """One page of projects with limit and use. Also for the personal domain, which has no domain limit."""
    directory = await identity_directory.project_directory(conn, refresh=refresh)
    domain = next((row for row in directory["domains"] if row["id"] == domain_id), None)
    if domain is None:
        if not directory["domains_complete"]:
            raise public_service_error(503, "quota_domain_directory_unavailable")
        raise HTTPException(404, "domain_not_found")
    if domain["kind"] in _UNMANAGED:
        raise HTTPException(403, space_policy.UNAVAILABLE)
    own = sorted(
        (project for project in directory["items"] if project["domain_id"] == domain_id),
        key=lambda project: (project["name"].casefold(), project["id"]),
    )
    page = own[offset : offset + limit]
    entries = await _read(page, SUMMARY_FIELDS) if page else {}
    return {
        "domain_id": domain_id,
        "total": len(own),
        "complete": directory["complete"],
        "offset": offset,
        "items": [
            {
                "id": project["id"],
                "name": project["name"],
                "enabled": project["enabled"],
                "quotas": {key: entries[project["id"], key] for key in SUMMARY_FIELDS},
            }
            for project in page
        ],
    }
