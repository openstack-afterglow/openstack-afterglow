"""One-server admission shared by Drover and Afterglow's domain GPU writers."""

from __future__ import annotations

import asyncio
import re
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import uuid4

from sqlalchemy import or_, select, update
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session_factory, is_db_available, mark_db_unhealthy
from app.models.gpu_admission import GpuAdmissionLock, GpuAdmissionReservation
from app.services import compute_pools, gpu_quota

DROVER = "drover"
DIRECT = "direct"
SERVER_MARKERS = {DROVER: "drover.provisioning_idempotency_key", DIRECT: "afterglow.gpu_admission_key"}
KEY_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,254}")
_SERVER_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
# Do not equate an unallocated BUILD or ERROR row with consumption in Placement.
_STABLE_SERVER_STATES = {"ACTIVE", "SHUTOFF", "PAUSED", "SUSPENDED"}


class ReservationExists(Exception):
    """This key must never authorize another Nova create."""


class NoMatchingFlavor(Exception):
    """No verified GPU demand can be derived from this flavor."""


class NoFreeGpu(Exception):
    """The native fit check found insufficient capacity."""


def _factory():
    factory = get_session_factory()
    if not is_db_available() or factory is None:
        raise gpu_quota.GpuQuotaUnavailable("GPU reservation storage is unavailable")
    return factory


async def _lock(session: AsyncSession) -> None:
    # Upsert also acquires the exclusive row lock when the singleton exists.
    # Do not use a process mutex, a TTL lease or a snapshot read before this.
    if session.get_bind().dialect.name not in {"mysql", "mariadb"}:
        raise gpu_quota.GpuQuotaUnavailable("GPU reservation requires a transactional MariaDB/MySQL database")
    # A real update also enters Galera certification: concurrent writers on
    # separate nodes cannot both commit even though their local locks differ.
    stmt = insert(GpuAdmissionLock).values(id=1, generation=1)
    await session.execute(stmt.on_duplicate_key_update(generation=GpuAdmissionLock.generation + 1))


def _server_candidates(conn, project_id: str, markers: set[tuple[str, str]]) -> dict[tuple[str, str], str]:
    """Exact ownership plus exact marker; duplicate matches do not settle a hold."""
    matches: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    for server in conn.compute.servers(details=True, all_projects=True, project_id=project_id):
        if getattr(server, "project_id", None) != project_id:
            continue
        data = server.metadata
        if not isinstance(data, dict):
            continue
        for source, field in SERVER_MARKERS.items():
            key = data.get(field)
            if isinstance(key, str) and (source, key) in markers:
                matches[source, key].append((server.id, server.status))
    return {
        marker: server_id
        for marker, matches_for_key in matches.items()
        if len(matches_for_key) == 1
        for server_id, status in matches_for_key
        if isinstance(server_id, str) and _SERVER_ID.fullmatch(server_id) and status in _STABLE_SERVER_STATES
    }


def _allocation_covers(client, server_id: str, project_id: str, demand: dict[str, int]) -> bool:
    body = client.request(
        "GET", f"{client.placement}/allocations/{server_id}", version="placement 1.12", missing_ok=True
    )
    if not body or body.get("project_id") != project_id or not isinstance(body.get("allocations"), dict):
        return False
    amounts: Counter[str] = Counter()
    for allocation in body["allocations"].values():
        resources = allocation.get("resources") if isinstance(allocation, dict) else None
        if not isinstance(resources, dict) or any(type(v) is not int or v <= 0 for v in resources.values()):
            return False
        amounts.update(resources)
    return all(amounts[resource] >= amount for resource, amount in demand.items())


async def _observe(session: AsyncSession, client, domain_id: str, projects: set[str]):
    result = await session.scalars(
        select(GpuAdmissionReservation)
        .where(
            or_(GpuAdmissionReservation.domain_id == domain_id, GpuAdmissionReservation.project_id.in_(projects)),
            GpuAdmissionReservation.state == "pending",
        )
        .with_for_update()
    )
    pending = list(result)
    by_project: dict[str, dict[tuple[str, str], GpuAdmissionReservation]] = defaultdict(dict)
    for row in pending:
        if row.project_id in projects:
            by_project[row.project_id][row.source, row.provisioning_key] = row

    proven = {}
    # Evidence is optional for new admissions: an unproven reservation is still charged in full.
    # Bound reconciliation work per decision and leave any not-yet-visited hold charged.
    for project_id, rows in list(by_project.items())[:8]:
        try:
            candidates = await asyncio.to_thread(_server_candidates, client.conn, project_id, set(rows))
            for marker, server_id in list(candidates.items())[:32]:
                if await asyncio.to_thread(_allocation_covers, client, server_id, project_id, rows[marker].demand):
                    proven[marker] = server_id
        except Exception:
            # Even provider timeouts are not evidence of release or conversion.
            continue
    if proven:
        already_converted = set(
            await session.scalars(
                select(GpuAdmissionReservation.server_id).where(
                    GpuAdmissionReservation.server_id.in_(set(proven.values())),
                    GpuAdmissionReservation.state == "converted",
                )
            )
        )
        proven = {marker: server_id for marker, server_id in proven.items() if server_id not in already_converted}
    return pending, proven


def _remaining_holds(snapshot, pending, proven):
    """Settle only distinct consumers whose allocations precede the aggregate usage read."""
    candidates = Counter(proven.values())
    all_usage = snapshot["_project_usages"]
    converted: dict[str, Counter[str]] = defaultdict(Counter)
    domain_held: Counter[str] = Counter()
    project_held: Counter[str] = Counter()
    for row in pending:
        server_id = proven.get((row.source, row.provisioning_key))
        usage = all_usage.get(row.project_id, {})
        if (
            server_id
            and candidates[server_id] == 1
            and all(
                usage.get(resource, 0) >= converted[row.project_id][resource] + amount
                for resource, amount in row.demand.items()
            )
        ):
            row.state = "converted"
            row.server_id = server_id
            converted[row.project_id].update(row.demand)
        else:
            domain_held.update(row.demand)
            if row.project_id == snapshot["project_id"]:
                project_held.update(row.demand)
    return domain_held, project_held


def _check_limits(snapshot, demand, domain_held, project_held, quotas):
    # Group configured quota aliases by native class; a quota shared by multiple
    # classes is charged their combined demand/usage, never once per class.
    quota_resources: dict[str, set[str]] = defaultdict(set)
    for alias in snapshot["_aliases"]:
        for label in (alias["name"], alias.get("profile_name")):
            key = gpu_quota.normalize_gpu_alias(label)
            if key in quotas:
                quota_resources[key].add(alias["resource_class"])
    covered = set().union(*quota_resources.values())
    for rc, amount in demand.items():
        if rc not in snapshot["limits"] or rc not in snapshot["project_limits"] or rc not in covered:
            raise gpu_quota.GpuQuotaUnavailable("GPU pool, project cap or project quota is not set")
        domain_remaining = snapshot["available"].get(rc)
        project_remaining = snapshot["project_available"].get(rc)
        if type(domain_remaining) is not int or type(project_remaining) is not int:
            raise gpu_quota.GpuQuotaUnavailable("GPU pool usage is unavailable")
        if (domain_remaining != -1 and domain_held[rc] + amount > domain_remaining) or (
            project_remaining != -1 and project_held[rc] + amount > project_remaining
        ):
            raise gpu_quota.GpuQuotaDenied("Domain GPU pool or project cap exceeded")
    for key, resources in quota_resources.items():
        requested = sum(demand.get(rc, 0) for rc in resources)
        if not requested:
            continue
        limit = quotas[key]
        if type(limit) is not int or limit < -1:
            raise gpu_quota.GpuQuotaUnavailable("Project GPU quota is invalid")
        usage = sum(snapshot["project_usage"].get(rc, 0) + project_held[rc] for rc in resources)
        if limit != -1 and usage + requested > limit:
            raise gpu_quota.GpuQuotaDenied("Project GPU quota exceeded")


async def reserve(
    conn: Any,
    project_id: str,
    flavor_id: str,
    *,
    source: str,
    provisioning_key: str,
    load_flavor: Callable[[], Awaitable[Any]],
    check_fit: Callable[[Any], Awaitable[None]] | None = None,
    exclude_booking: str | None = None,
) -> None:
    """Return only after a new pending reservation has been committed."""
    denial = None
    try:
        async with _factory()() as session, session.begin():
            await _lock(session)
            if await session.get(GpuAdmissionReservation, (source, provisioning_key), with_for_update=True):
                raise ReservationExists
            flavor = await load_flavor()
            pending, proven = [], {}

            async def before_usage(client, domain_id, projects):
                nonlocal pending, proven
                pending, proven = await _observe(session, client, domain_id, projects)

            snapshot = await compute_pools.project_pool_snapshot(conn, project_id, before_usage=before_usage)
            if snapshot["state"] == "paused":
                raise gpu_quota.GpuQuotaDenied("Domain GPU pool is paused")
            if not snapshot["enabled"] or snapshot["policy_ready"] is not True:
                raise gpu_quota.GpuQuotaUnavailable("Domain GPU pool is unavailable")
            try:
                requirements = await compute_pools.flavor_pool_requirements(conn, flavor, snapshot=snapshot)
            except compute_pools.ComputePoolUnavailable as exc:
                raise NoMatchingFlavor from exc
            demand = {
                rc: count
                for rc, count in requirements.items()
                if count > 0 and snapshot["_resource_kinds"].get(rc) == "gpu"
            }
            if not demand:
                raise NoMatchingFlavor
            domain_held, project_held = _remaining_holds(snapshot, pending, proven)
            from app.services.gpu_reservations import reserve_unlaunched_gpu_capacity

            snapshot = await reserve_unlaunched_gpu_capacity(snapshot, demand, exclude_reservation_id=exclude_booking)
            quotas = await gpu_quota.get_effective_gpu_quotas(conn, project_id, session=session, for_update=True)
            try:
                _check_limits(snapshot, demand, domain_held, project_held, quotas)
                if check_fit is not None:
                    await check_fit(flavor)
            except (gpu_quota.GpuQuotaDenied, gpu_quota.GpuQuotaUnavailable, NoFreeGpu) as exc:
                denial = exc
            else:
                session.add(
                    GpuAdmissionReservation(
                        source=source,
                        provisioning_key=provisioning_key,
                        domain_id=snapshot["domain_id"],
                        project_id=project_id,
                        flavor_id=flavor_id,
                        demand=demand,
                        state="pending",
                    )
                )
        if denial is not None:
            raise denial
    except (ReservationExists, NoMatchingFlavor, NoFreeGpu, gpu_quota.GpuQuotaDenied, gpu_quota.GpuQuotaUnavailable):
        raise
    except Exception as exc:
        mark_db_unhealthy(exc)
        raise gpu_quota.GpuQuotaUnavailable("GPU reservation could not be committed") from exc


async def reserve_direct(conn, project_id, flavor, *, exclude_booking=None) -> str:
    async def load_flavor():
        return flavor

    key = str(uuid4())
    try:
        await reserve(
            conn,
            project_id,
            flavor.id,
            source=DIRECT,
            provisioning_key=key,
            load_flavor=load_flavor,
            exclude_booking=exclude_booking,
        )
    except (NoMatchingFlavor, ReservationExists) as exc:
        raise gpu_quota.GpuQuotaUnavailable("Direct GPU admission could not verify the flavor or key") from exc
    return key


async def release_unsubmitted_direct(key: str) -> None:
    """Only the original local caller can prove it never handed work to Nova."""
    try:
        async with _factory()() as session, session.begin():
            await _lock(session)
            await session.execute(
                update(GpuAdmissionReservation)
                .where(
                    GpuAdmissionReservation.source == DIRECT,
                    GpuAdmissionReservation.provisioning_key == key,
                    GpuAdmissionReservation.state == "pending",
                )
                .values(state="released")
            )
    except Exception as exc:
        mark_db_unhealthy(exc)
        raise gpu_quota.GpuQuotaUnavailable("GPU reservation could not be released") from exc
