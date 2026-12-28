"""Afterglow allocation budgets, not a universal native domain usage cap.

The existing renewable graph lease is always outermost. SQL intent is committed
before each native call; verified provider sections are not rolled back as if
independent cloud services formed a transaction. Crashed in-flight operations
fence later writers until an operator resolves the durable journal.
"""

from __future__ import annotations

import asyncio
import math
from collections import Counter
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select

from app.api.common.errors import public_service_error
from app.database import get_session_factory
from app.models.domain_quotas import DomainQuotaOperation, DomainQuotaPolicy
from app.services import domain_iam, identity_roles, keystone, quota_native
from app.services.backup_quota import derive_backup_gigabytes
from app.services.cache import invalidate

# A provider answer in this set proves the request was refused, not lost. Every
# other failure (transport, 408, 5xx) may still take effect and stays unknown.
_REFUSED_STATUSES = frozenset({400, 401, 403, 404, 405, 409, 413, 422, 429})
# Longest time an abandoned native PUT may still be running behind a proxy. The
# wait keeps it from landing after a later, different edit.
RETRY_SETTLE_SECONDS = 180
_OPEN_STATUSES = ("applying", "unknown")
_RETRYABLE_STATUSES = (*_OPEN_STATUSES, "partial")
# Policy fields added after the first contract. A policy PUT replaces the whole
# map, so a client that predates a field would silently delete its limit.
_LATE_FIELDS = frozenset({"backups"})


def validate_limits(values: dict, *, allow_empty=True, project=False) -> dict[str, int]:
    """Validate a policy map, or with ``project`` one project's wider field set."""
    catalog = quota_native.PROJECT_FIELDS if project else quota_native.QUOTA_FIELDS
    keys = {key for fields in catalog.values() for key in fields}
    if not isinstance(values, dict) or (not values and not allow_empty):
        raise HTTPException(422, "quota_values_required")
    if any(key not in keys or type(value) is not int or value < -1 for key, value in values.items()):
        raise HTTPException(422, "quota_values_invalid")
    return dict(values)


@asynccontextmanager
async def _session():
    factory = get_session_factory()
    if factory is None:
        raise public_service_error(503, "quota_policy_storage_unavailable")
    try:
        async with factory() as session:
            yield session
    except HTTPException:
        raise
    except Exception as exc:
        raise public_service_error(503, "quota_policy_storage_unavailable") from exc


async def _call(fn, *args, **kwargs):
    return await identity_roles._to_completion(asyncio.to_thread(fn, *args, **kwargs))


def _directory(conn, domain_id):
    try:
        domain = conn.identity.get_domain(domain_id)
        if domain is None:
            raise HTTPException(404, "domain_not_found")
        if getattr(domain, "id", None) != domain_id:
            raise public_service_error(503, "quota_domain_unverified")
        from app.services.account_spaces import domain_kind

        if domain_kind(domain) in {"account", "personal"}:
            raise HTTPException(403, "organization_domain_required")
        projects = {}
        for project in conn.identity.projects(domain_id=domain_id):
            if getattr(project, "domain_id", None) != domain_id:
                raise public_service_error(503, "quota_project_directory_unverified")
            pid = getattr(project, "id", None)
            if not isinstance(pid, str) or not pid:
                raise public_service_error(503, "quota_project_directory_unverified")
            projects[pid] = {
                "id": pid,
                "name": getattr(project, "name", "") or "",
                "enabled": bool(getattr(project, "is_enabled", False)),
            }
        return list(projects.values())
    except HTTPException:
        raise
    except Exception as exc:
        raise public_service_error(503, "quota_project_directory_unavailable") from exc


async def project_domain(conn, project_id: str) -> str:
    try:
        obj = await _call(conn.identity.get_project, project_id)
        if obj is None:
            raise HTTPException(404, "project_not_found")
        domain_id = getattr(obj, "domain_id", None)
        if getattr(obj, "id", None) != project_id or not isinstance(domain_id, str) or not domain_id:
            raise public_service_error(503, "quota_project_unverified")
        return domain_id
    except HTTPException:
        raise
    except Exception as exc:
        status = getattr(exc, "status_code", None) or getattr(exc, "http_status", None)
        if status == 404:
            raise HTTPException(404, "project_not_found") from exc
        raise public_service_error(503, "quota_project_unavailable") from exc


async def _policy(session, domain_id, *, create=False, lock=True):
    query = select(DomainQuotaPolicy).where(DomainQuotaPolicy.domain_id == domain_id)
    if lock:
        query = query.with_for_update()
    row = (await session.execute(query)).scalar_one_or_none()
    if row is None and create:
        row = DomainQuotaPolicy(domain_id=domain_id, revision=0, ceilings={}, defaults={})
        session.add(row)
        await session.flush()
    return row


async def _commit(session, lease):
    await lease.assert_owned()
    await session.commit()
    await lease.assert_owned()


def _section_values(section, values):
    selected = {native: values[key] for key, native in quota_native.PROJECT_FIELDS[section].items() if key in values}
    if section == "volume" and "gigabytes" in selected:
        selected["backup_gigabytes"] = derive_backup_gigabytes(selected["gigabytes"])
    return selected


async def _entries(conn, projects, keys):
    """Read only relevant services, but every exact project including disabled.

    Returns ``{(project_id, key): entry | None}``; None means unobserved, which
    is never treated as zero or unlimited.
    """
    located = {
        key: (section, native)
        for section, fields in quota_native.PROJECT_FIELDS.items()
        for key, native in fields.items()
        if key in keys
    }
    if "backup_gigabytes" in keys:
        located["backup_gigabytes"] = ("volume", "backup_gigabytes")
    sections = {section for section, _ in located.values()}
    gate = asyncio.Semaphore(8)

    async def read(project, section):
        async with gate:
            try:
                return project["id"], section, await _call(quota_native.get_section, conn, project["id"], section)
            except Exception:
                return project["id"], section, None

    rows = await asyncio.gather(*(read(project, section) for project in projects for section in sections))
    native = {(pid, section): value for pid, section, value in rows}
    result = {}
    for key, (section, native_key) in located.items():
        for project in projects:
            entries = native.get((project["id"], section))
            entry = entries.get(native_key) if isinstance(entries, dict) else None
            limit = entry.get("limit") if isinstance(entry, dict) else None
            result[project["id"], key] = entry if type(limit) is int and limit >= -1 else None
    return result


def _allocations(entries, projects, keys):
    result = {}
    for key in keys:
        rows = [entries[project["id"], key] for project in projects]
        values = [row["limit"] if row else None for row in rows]
        if None in values:
            result[key] = {"limit": None, "status": "unavailable", "error": "quota_unavailable"}
        elif -1 in values:
            result[key] = {"limit": -1, "status": "unlimited"}
        else:
            result[key] = {"limit": sum(values), "status": "ready"}
    return result


def _usage(entries, projects, keys):
    """Sum real use. One unobserved project makes the total unavailable."""
    result = {}
    for key in keys:
        rows = [entries[project["id"], key] for project in projects]
        if any(row is None or type(row.get("in_use")) is not int for row in rows):
            result[key] = {"in_use": None, "reserved": None, "status": "unavailable"}
            continue
        reserved = [row.get("reserved") for row in rows]
        result[key] = {
            "in_use": sum(row["in_use"] for row in rows),
            "reserved": sum(reserved) if all(type(value) is int for value in reserved) else None,
            "status": "ready",
        }
    return result


def _check_ceilings(changed, allocations, *, confirmed):
    """A limit below the current allocation is possible, but only on purpose."""
    for key, ceiling in changed.items():
        current = allocations[key]
        if current["status"] == "unavailable":
            # Nobody can confirm an excess that cannot be measured.
            raise HTTPException(409, f"quota_budget_unverifiable:{key}")
        if confirmed:
            continue
        if current["status"] == "unlimited":
            raise HTTPException(409, f"quota_budget_unlimited:{key}")
        if current["limit"] > ceiling:
            raise HTTPException(409, f"quota_budget_exceeded:{key}")


async def _proposal(conn, projects, ceilings, project_id, proposed, *, admitting=False):
    """Check growth against the domain limits and return the current entries.

    The requested value replaces the current one BEFORE summing. Only growth is
    checked: a reduction or an unchanged value never makes an existing excess
    worse, so it passes even while the domain is over its limit or a sibling is
    unlimited or unreadable. ``admitting`` treats the whole project as growth
    (creation and enabling); there every limited key counts, also a native
    default the domain did not choose.
    """
    entries = await _entries(conn, projects, set(ceilings) | set(proposed))
    if any(entries.get((project_id, key)) is None for key in proposed):
        # Unsupported/disabled services and omitted native fields must fail
        # before the first effect, even when no ceiling constrains that key.
        raise public_service_error(503, "quota_native_preflight_unavailable")
    for key, ceiling in ceilings.items():
        if ceiling == -1 or (key not in proposed and not admitting):
            continue
        entry = entries.get((project_id, key))
        before = entry["limit"] if entry else None
        after = proposed.get(key, before)
        if admitting:
            if after == 0:
                continue
        elif after == before or (after != -1 and (before == -1 or after < before)):
            continue
        if after == -1:
            raise HTTPException(409, f"quota_unlimited_not_allowed:{key}")
        peers = [entries[project["id"], key] for project in projects if project["id"] != project_id]
        values = [after, *(peer["limit"] if peer else None for peer in peers)]
        if None in values or -1 in values:
            raise HTTPException(409, f"quota_budget_unverifiable:{key}")
        if sum(values) > ceiling:
            raise HTTPException(409, f"quota_budget_exceeded:{key}")
    return entries


async def _operations(session, domain_id):
    query = (
        select(DomainQuotaOperation)
        .where(DomainQuotaOperation.domain_id == domain_id)
        .order_by(
            DomainQuotaOperation.status.in_(("applying", "unknown")).desc(),
            DomainQuotaOperation.created_at.desc(),
        )
        .limit(50)
    )
    return list((await session.execute(query)).scalars())


async def _assert_settled(session, domain_id, *, project_id=None, except_id=None):
    # A transport timeout does not prove a native controller stopped working.
    # Only an explicit system-admin settlement acknowledgement plus readback
    # may release this fence, or an explicit retry of exactly that operation
    # after the settle interval (``except_id``). Nothing retries by itself.
    query = (
        select(DomainQuotaOperation.id)
        .where(
            DomainQuotaOperation.domain_id == domain_id,
            DomainQuotaOperation.status.in_(("applying", "unknown")),
        )
        .limit(1)
    )
    if project_id is not None:
        query = query.where(DomainQuotaOperation.project_id == project_id)
    if except_id is not None:
        query = query.where(DomainQuotaOperation.id != except_id)
    if (await session.execute(query)).first() is not None:
        raise HTTPException(409, "quota_native_operation_unresolved")


async def _invalidate(project_id):
    for suffix in (
        f"afterglow:dashboard:{project_id}:quotas",
        f"afterglow:dashboard:{project_id}:quotas:native-v2",
        f"afterglow:dashboard:{project_id}:quotas:overview",
        f"afterglow:nova:{project_id}:quota:strict",
        f"afterglow:cinder:{project_id}:quota:strict",
    ):
        await invalidate(suffix)


def _refused(exc) -> bool:
    status = getattr(exc, "http_status", None) or getattr(getattr(exc, "response", None), "status_code", None)
    return status in _REFUSED_STATUSES


async def _apply(conn, domain_id, project_id, values, *, lease, require_disabled=False, supersedes=None):
    await lease.assert_owned()
    from app.services.account_spaces import domain_kind

    domain = await _call(conn.identity.get_domain, domain_id)
    if identity_roles._field(domain, "id") != domain_id:
        raise public_service_error(503, "quota_domain_unverified")
    kind = domain_kind(domain)
    if kind == "account":
        raise HTTPException(403, "account_domain_is_identity_only")
    personal = kind == "personal"
    if personal:
        project = await _call(conn.identity.get_project, project_id)
        if identity_roles._field(project, "id") != project_id:
            raise public_service_error(503, "quota_project_unverified")
        projects = [
            {
                "id": project_id,
                "enabled": identity_roles._field(project, "is_enabled", identity_roles._field(project, "enabled")),
            }
        ]
    else:
        projects = await _call(_directory, conn, domain_id)
    target = next((project for project in projects if project["id"] == project_id), None)
    if target is None or await project_domain(conn, project_id) != domain_id:
        raise HTTPException(403, "quota_project_domain_mismatch")
    if require_disabled and target["enabled"]:
        raise HTTPException(409, "quota_defaults_require_disabled_project")
    async with _session() as session:
        policy = None if personal else await _policy(session, domain_id)
        ceilings = validate_limits(policy.ceilings) if policy else {}
        await _assert_settled(session, domain_id, project_id=project_id if personal else None, except_id=supersedes)
        current = await _proposal(conn, projects, ceilings, project_id, values, admitting=require_disabled)
        previous = {key: current[project_id, key]["limit"] for key in values}
        if not values:
            return {
                "project_id": project_id,
                "domain_id": domain_id,
                "status": "updated",
                "updated": [],
                "errors": {},
                "previous": {},
                "operation_id": None,
            }
        requested = validate_limits(values, allow_empty=False, project=True)
        sections = {
            section: {"status": "pending"}
            for section in quota_native.QUOTA_FIELDS
            if _section_values(section, requested)
        }
        operation = DomainQuotaOperation(
            id=str(uuid4()),
            domain_id=domain_id,
            project_id=project_id,
            status="applying",
            requested=requested,
            sections=sections,
        )
        session.add(operation)
        if supersedes is not None:
            # Same transaction as the new intent: the domain is never unfenced
            # between the abandoned call and the repeated one.
            replaced = await session.get(DomainQuotaOperation, supersedes)
            replaced.status = "superseded"
            replaced.updated_at = datetime.now(UTC)
        await _commit(session, lease)
        updated, errors = [], {}
        try:
            for section in sections:
                kwargs = _section_values(section, requested)
                operation.sections = {**operation.sections, section: {"status": "writing"}}
                await _commit(session, lease)
                failure = None
                await lease.assert_owned()
                try:
                    await _call(quota_native.update_section, conn, project_id, section, kwargs)
                except Exception as exc:
                    failure = exc
                refused = failure is not None and _refused(failure)
                # Even an exception may follow a committed native effect. Read
                # back this service instead of declaring failure or retrying.
                await lease.assert_owned()
                try:
                    entries = await _call(quota_native.get_section, conn, project_id, section)
                    observed = {key: entries[key]["limit"] for key in kwargs}
                    if refused:
                        # The provider answered and changed nothing. Keep going:
                        # the other services do not depend on this refusal.
                        errors[section] = "native_request_refused"
                        state = {"status": "failed", "error": errors[section], "observed": observed}
                    elif failure is not None:
                        # A timed-out native controller may still complete
                        # after this read. Matching current limits are useful
                        # evidence, not proof the original call has settled.
                        errors[section] = "native_outcome_unknown"
                        state = {"status": "unknown", "error": errors[section], "observed": observed}
                    elif observed == kwargs:
                        state = {"status": "verified", "observed": observed}
                        updated.append(section)
                    else:
                        errors[section] = "native_readback_mismatch"
                        state = {"status": "partial", "error": errors[section], "observed": observed}
                except Exception:
                    errors[section] = "native_request_refused" if refused else "native_readback_unavailable"
                    state = {"status": "failed" if refused else "unknown", "error": errors[section]}
                operation.sections = {**operation.sections, section: state}
                operation.updated_at = datetime.now(UTC)
                await _commit(session, lease)
                if state["status"] == "unknown":
                    # Stop new effects when the current provider result cannot
                    # be bounded. Unattempted services remain explicit pending.
                    break
            operation.status = (
                "unknown"
                if any(s["status"] == "unknown" for s in operation.sections.values())
                else "partial"
                if errors
                else "updated"
            )
            for section, state in operation.sections.items():
                if state["status"] == "pending":
                    errors[section] = "not_attempted"
            await _commit(session, lease)
        finally:
            await _invalidate(project_id)
        return {
            "project_id": project_id,
            "domain_id": domain_id,
            "operation_id": operation.id,
            "status": operation.status,
            "updated": updated,
            "errors": errors,
            "previous": previous,
        }


@identity_roles._complete_mutation
async def update_project(conn, project_id, values, *, domain_id=None, token_info=None):
    values = validate_limits(values, allow_empty=False, project=True)
    # Background reconcilers hold this lease for whole passes and only yield to
    # registered waiters, so a fail-fast writer was rejected for the full pass.
    async with identity_roles._graph_lock(conn, wait=True) as lease:
        if token_info is not None:
            context = await domain_iam.context(token_info)
            if context["domain_id"] != domain_id:
                raise HTTPException(403, "quota_domain_mismatch")
        native_domain = await project_domain(conn, project_id)
        if domain_id is not None and domain_id != native_domain:
            raise HTTPException(403, "quota_project_domain_mismatch")
        return await _apply(conn, native_domain, project_id, values, lease=lease)


def _age_seconds(value) -> float:
    value = value.replace(tzinfo=UTC) if value.tzinfo is None else value
    return (datetime.now(UTC) - value).total_seconds()


@identity_roles._complete_mutation
async def retry_operation(conn, domain_id, operation_id, *, token_info=None):
    """Repeat only the unfinished services of the latest operation of a project.

    The caller asked for it explicitly. Budgets are checked again because the
    domain limit or a sibling may have changed since the first attempt.
    """
    async with identity_roles._graph_lock(conn, wait=True) as lease:
        if token_info is not None:
            context = await domain_iam.context(token_info)
            if context["domain_id"] != domain_id:
                raise HTTPException(403, "quota_domain_mismatch")
        async with _session() as session:
            operation = (
                await session.execute(
                    select(DomainQuotaOperation).where(
                        DomainQuotaOperation.id == operation_id, DomainQuotaOperation.domain_id == domain_id
                    )
                )
            ).scalar_one_or_none()
            if operation is None:
                raise HTTPException(404, "quota_operation_not_found")
            if operation.status not in _RETRYABLE_STATUSES:
                raise HTTPException(409, "quota_operation_not_retryable")
            newer = select(DomainQuotaOperation.id).where(
                DomainQuotaOperation.domain_id == domain_id,
                DomainQuotaOperation.project_id == operation.project_id,
                DomainQuotaOperation.created_at > operation.created_at,
            )
            if (await session.execute(newer.limit(1))).first() is not None:
                # Its values are stale; repeating them would undo a later edit.
                raise HTTPException(409, "quota_operation_not_latest")
            if operation.status in _OPEN_STATUSES and _age_seconds(operation.updated_at) < RETRY_SETTLE_SECONDS:
                raise HTTPException(409, "quota_operation_retry_too_early")
            project_id = operation.project_id
            # Everything verified but still open means the process stopped before
            # its final commit; writing the same values again proves the result.
            values = {
                key: operation.requested[key]
                for section, state in operation.sections.items()
                if state["status"] != "verified"
                for key in quota_native.PROJECT_FIELDS[section]
                if key in operation.requested
            } or dict(operation.requested)
        if await project_domain(conn, project_id) != domain_id:
            raise HTTPException(403, "quota_project_domain_mismatch")
        return await _apply(conn, domain_id, project_id, values, lease=lease, supersedes=operation_id)


async def apply_project_defaults(conn, domain_id: str, project_id: str, *, lease) -> dict:
    """Caller holds graph lease and must not enable project before success."""
    await lease.assert_owned()
    async with _session() as session:
        row = await _policy(session, domain_id)
        defaults = validate_limits(row.defaults) if row else {}
    result = await _apply(conn, domain_id, project_id, defaults, lease=lease, require_disabled=True)
    if result["status"] != "updated":
        raise public_service_error(503, "quota_defaults_not_verified")
    if "gigabytes" not in defaults:
        await lease.assert_owned()
        try:
            changed = await _call(quota_native.ensure_project_backup_quota, conn, project_id)
        except Exception as exc:
            raise public_service_error(503, "quota_defaults_not_verified") from exc
        await lease.assert_owned()
        if changed:
            if "volume" not in result["updated"]:
                result["updated"].append("volume")
            await _invalidate(project_id)
    return result


async def assert_project_allocation(conn, domain_id: str, project_id: str, *, lease) -> dict:
    """Verify an existing project's allocation before enable, without defaults.

    Caller holds the shared graph lease across this read and native enable.
    Unlike creation, re-enabling must never reapply future-project defaults.
    """
    await lease.assert_owned()
    from app.services.account_spaces import domain_kind

    domain = await _call(conn.identity.get_domain, domain_id)
    if identity_roles._field(domain, "id") != domain_id:
        raise public_service_error(503, "quota_domain_unverified")
    if domain_kind(domain) == "personal":
        if await project_domain(conn, project_id) != domain_id:
            raise HTTPException(403, "quota_project_domain_mismatch")
        async with _session() as session:
            await _assert_settled(session, domain_id, project_id=project_id)
        await lease.assert_owned()
        return {"domain_id": domain_id, "project_id": project_id, "status": "verified"}
    projects = await _call(_directory, conn, domain_id)
    if not any(project["id"] == project_id for project in projects):
        raise HTTPException(403, "quota_project_domain_mismatch")
    if await project_domain(conn, project_id) != domain_id:
        raise HTTPException(403, "quota_project_domain_mismatch")
    async with _session() as session:
        row = await _policy(session, domain_id)
        ceilings = validate_limits(row.ceilings) if row else {}
        await _assert_settled(session, domain_id)
        # An excess elsewhere does not lock out a project that holds nothing
        # of the exceeded resource; one that does would add to the excess.
        await _proposal(conn, projects, ceilings, project_id, {}, admitting=True)
        await lease.assert_owned()
        return {"domain_id": domain_id, "project_id": project_id, "status": "verified"}


async def directory(conn, *, refresh: bool = False) -> dict:
    """What is stored for every domain, in one answer.

    Cost: one Keystone domain listing, the cached project listing and two queries. Native use is
    left out on purpose: it needs several calls per project and is read for one opened domain.
    """
    from app.services import compute_pools, identity_directory
    from app.services.account_spaces import domain_kind

    def native():
        domains, complete = identity_directory._collection(conn, "/domains", "domains")
        return identity_directory._identified(
            [{**row, "domain_id": row.get("id")} for row in domains], "domain"
        ), complete

    async def stored():
        async with _session() as session:
            policies = (await session.execute(select(DomainQuotaPolicy))).scalars().all()
            unsettled = await session.execute(
                select(DomainQuotaOperation.domain_id)
                .where(DomainQuotaOperation.status.in_(_OPEN_STATUSES))
                .group_by(DomainQuotaOperation.domain_id)
            )
            return {row.domain_id: dict(row.ceilings) for row in policies}, set(unsettled.scalars())

    names, projects, policies = await asyncio.gather(
        asyncio.to_thread(native),
        identity_directory.project_directory(conn, refresh=refresh),
        stored(),
        return_exceptions=True,
    )
    if isinstance(names, BaseException):
        raise public_service_error(503, "quota_domain_directory_unavailable") from names
    counts = None
    if not isinstance(projects, BaseException) and projects["complete"]:
        counts = Counter(project["domain_id"] for project in projects["items"])
    limits, unsettled = (None, None) if isinstance(policies, BaseException) else policies
    items = []
    for row in names[0]:
        kind = domain_kind(row)
        managed = kind not in {"account", "personal"}
        pool = None
        if managed:
            try:
                pool = {
                    "state": compute_pools.domain_pool_state(row),
                    "limits": compute_pools.parse_domain_policy(row)["limits"],
                }
            except compute_pools.ComputePoolUnavailable:
                pool = {"state": "unavailable", "limits": {}}
        items.append(
            {
                "id": row["id"],
                "name": identity_directory.domain_name(row),
                "enabled": row.get("enabled") is True,
                "kind": kind,
                "managed": managed,
                # None always means "could not be read", never zero or unlimited.
                "projects": None if counts is None else counts[row["id"]],
                "ceilings": None if limits is None else limits.get(row["id"], {}) if managed else {},
                "unsettled": None if unsettled is None else row["id"] in unsettled,
                "pool": pool,
            }
        )
    items.sort(key=lambda item: (item["name"].casefold(), item["id"]))
    return {
        "items": items,
        "complete": names[1],
        "projects_complete": counts is not None,
        "limits_complete": limits is not None,
    }


async def snapshot(conn, domain_id):
    projects = await _call(_directory, conn, domain_id)
    domain = await _call(conn.identity.get_domain, domain_id)
    if identity_roles._field(domain, "id") != domain_id:
        raise public_service_error(503, "quota_domain_unverified")
    # A read must not hold the policy row while it waits for native services.
    async with _session() as session:
        row = await _policy(session, domain_id, lock=False)
        ceilings, defaults = (validate_limits(row.ceilings), validate_limits(row.defaults)) if row else ({}, {})
        rows = await _operations(session, domain_id)
    keys = {key for fields in quota_native.QUOTA_FIELDS.values() for key in fields}
    entries = await _entries(conn, projects, keys | {"backup_gigabytes"})
    allocations = _allocations(entries, projects, keys)
    over = {}
    for key, metric in allocations.items():
        ceiling = ceilings.get(key, -1)
        metric["within_budget"] = (
            None
            if metric["status"] == "unavailable"
            else ceiling == -1 or (metric["status"] == "ready" and metric["limit"] <= ceiling)
        )
        if metric["within_budget"] is False:
            # None: a project is unlimited, so the excess has no number.
            over[key] = metric["limit"] - ceiling if metric["status"] == "ready" else None
    backup = _usage(entries, projects, ("backup_gigabytes",))["backup_gigabytes"]
    derived = {
        "ceiling": derive_backup_gigabytes(ceilings["gigabytes"]) if "gigabytes" in ceilings else None,
        **_allocations(entries, projects, ("backup_gigabytes",))["backup_gigabytes"],
        "in_use": backup["in_use"],
        "reserved": backup["reserved"],
    }
    latest = {}
    for op in rows:
        if op.project_id not in latest or op.created_at > latest[op.project_id].created_at:
            latest[op.project_id] = op
    present = {project["id"] for project in projects}
    retryable = {op.id for op in latest.values() if op.project_id in present and op.status in _RETRYABLE_STATUSES}
    operations = [
        {
            "id": op.id,
            "project_id": op.project_id,
            "status": op.status,
            "requested": op.requested,
            "sections": op.sections,
            "created_at": op.created_at.isoformat(),
            "retryable": op.id in retryable,
            "retry_after_seconds": max(0, math.ceil(RETRY_SETTLE_SECONDS - _age_seconds(op.updated_at)))
            if op.id in retryable and op.status in _OPEN_STATUSES
            else 0,
        }
        for op in rows
    ]
    blocking = next((op["id"] for op in operations if op["status"] in {"applying", "unknown"}), None)
    return {
        "domain_id": domain_id,
        "revision": row.revision if row else 0,
        "ceilings": ceilings,
        "defaults": defaults,
        "enforcement_scope": "afterglow_project_allocations",
        "allocations": allocations,
        "usage": _usage(entries, projects, keys),
        "over_allocated": over,
        "derived": {"backup_gigabytes": derived},
        "project_allocations": {
            project["id"]: {
                key: {name: entry[name] for name in ("limit", "in_use", "reserved") if name in entry}
                for key in sorted(keys)
                if (entry := entries[project["id"], key])
            }
            for project in projects
        },
        "projects": projects,
        "operations": operations,
        "allocation_blocked": blocking is not None,
        "blocking_operation_id": blocking,
        "drift": any(metric["within_budget"] is False for metric in allocations.values()),
        "defaults_future_only": True,
    }


@identity_roles._complete_mutation
async def update_policy(
    conn,
    domain_id,
    revision,
    values,
    *,
    defaults=False,
    token_info=None,
    confirm_over_allocation=False,
    cleared=(),
):
    values = validate_limits(values)
    async with identity_roles._graph_lock(conn, wait=True) as lease:
        if token_info is not None:
            context = await domain_iam.context(token_info)
            if context["domain_id"] != domain_id:
                raise HTTPException(403, "quota_domain_mismatch")
        projects = await _call(_directory, conn, domain_id)
        domain = await _call(conn.identity.get_domain, domain_id)
        if identity_roles._field(domain, "id") != domain_id:
            raise public_service_error(503, "quota_domain_unverified")
        async with _session() as session:
            row = await _policy(session, domain_id, create=True)
            if row.revision != revision:
                raise HTTPException(409, "quota_policy_revision_conflict")
            await _assert_settled(session, domain_id)
            stored = row.defaults if defaults else row.ceilings
            values = {
                **{key: stored[key] for key in _LATE_FIELDS if key in stored and key not in cleared},
                **values,
            }
            if defaults:
                for key, value in values.items():
                    ceiling = row.ceilings.get(key, -1)
                    if ceiling != -1 and (value == -1 or value > ceiling):
                        raise HTTPException(409, f"quota_default_exceeds_ceiling:{key}")
                row.defaults = values
            else:
                # Unchanged limits need no new proof: an existing excess or an
                # unreadable service must not block an unrelated limit.
                changed = {
                    key: value for key, value in values.items() if value != -1 and value != row.ceilings.get(key, -1)
                }
                allocations = _allocations(await _entries(conn, projects, changed), projects, changed)
                _check_ceilings(changed, allocations, confirmed=confirm_over_allocation)
                for key, value in row.defaults.items():
                    # A confirmed lower limit keeps the manager's default; until
                    # that is lowered too, creation is refused, never overdrawn.
                    if confirm_over_allocation or key not in changed:
                        continue
                    if value == -1 or value > changed[key]:
                        raise HTTPException(409, f"quota_default_exceeds_ceiling:{key}")
                row.ceilings = values
            row.revision += 1
            row.updated_at = datetime.now(UTC)
            await _commit(session, lease)
        return await snapshot(conn, domain_id)


@asynccontextmanager
async def manager_connection(token_info):
    context = await domain_iam.context(token_info)
    conn = await _call(keystone.get_admin_project_connection)
    try:
        yield conn, context["domain_id"]
    finally:
        await _call(conn.close)


@identity_roles._complete_mutation
async def reconcile_operation(conn, domain_id, operation_id):
    """Admin has confirmed the original native calls are no longer in flight.

    This accepts current measured limits, not the original requested outcome.
    Drift remains visible and future growth remains budget-checked. No provider
    write or automatic replay is performed by recovery.
    """
    async with identity_roles._graph_lock(conn) as lease:
        from app.services.account_spaces import domain_kind

        domain = await _call(conn.identity.get_domain, domain_id)
        if identity_roles._field(domain, "id") != domain_id:
            raise public_service_error(503, "quota_domain_unverified")
        personal = domain_kind(domain) == "personal"
        projects = [] if personal else await _call(_directory, conn, domain_id)
        async with _session() as session:
            operation = (
                await session.execute(
                    select(DomainQuotaOperation)
                    .where(DomainQuotaOperation.id == operation_id, DomainQuotaOperation.domain_id == domain_id)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if operation is None:
                raise HTTPException(404, "quota_operation_not_found")
            deleted = False
            try:
                native_domain = await project_domain(conn, operation.project_id)
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
                # Creation compensation may remove a disabled project after
                # defaults fail. Prove both native GET absence and directory
                # absence; do not strand that domain's durable safety fence.
                if any(project["id"] == operation.project_id for project in projects):
                    raise public_service_error(503, "quota_project_directory_unverified") from exc
                if personal:
                    remaining = await _call(lambda: list(conn.identity.projects(domain_id=domain_id)))
                    if any(identity_roles._field(project, "id") == operation.project_id for project in remaining):
                        raise public_service_error(503, "quota_project_directory_unverified") from exc
                deleted = True
            else:
                if native_domain != domain_id:
                    raise HTTPException(403, "quota_project_domain_mismatch")
            sections = {}
            for section, state in operation.sections.items():
                if deleted:
                    sections[section] = {"status": "project_deleted"}
                    continue
                if state["status"] == "pending":
                    sections[section] = {"status": "not_attempted"}
                    continue
                try:
                    entries = await _call(quota_native.get_section, conn, operation.project_id, section)
                    observed = {key: entries[key]["limit"] for key in _section_values(section, operation.requested)}
                except Exception as exc:
                    raise public_service_error(503, "quota_native_readback_unavailable") from exc
                sections[section] = {"status": "observed", "observed": observed}
            operation.sections = sections
            operation.status = "reconciled"
            operation.updated_at = datetime.now(UTC)
            await _commit(session, lease)
            await _invalidate(operation.project_id)
        if personal:
            return {
                "domain_id": domain_id,
                "project_id": operation.project_id,
                "operation_id": operation.id,
                "status": "reconciled",
                "sections": sections,
            }
        return await snapshot(conn, domain_id)
