"""Periodic snapshots and backups of the boot disks of managed resident GPU instances.

The policies are ordinary ``auto_snapshot`` and ``auto_backup`` policies and run in those schedulers. This module only
chooses the disk, the retention and a start time, compares the project's quota with what the policies will need, and
gives them two limits: ``quiet`` hours, and a ``queue`` in which one copy runs after another.

A choice made while the instance is created waits in ``instance_request["protection"]`` until its boot disk is proven.
"""

import logging
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from app.config import get_settings
from app.models.db import GpuResidentInstance
from app.models.gpu_reservations import ResidentProtectionChoice
from app.services import (
    activity,
    auto_backup,
    auto_snapshot,
    cinder,
    gpu_resident,
    gpu_resident_capabilities,
    volume_protection,
)
from app.services import gpu_reservations as base
from app.services import gpu_resident_removal as removal
from app.services import gpu_resident_resize as resize
from app.services import gpu_resident_resize_native as native
from app.services.work_dispatcher import DispatcherUnavailable, run_native

LOG = logging.getLogger(__name__)
KEY = "protection"
QUEUE = "gpu-resident"
PREFIX = "gpu_resident_protection_"
LANES = {"snapshot": auto_snapshot, "backup": auto_backup}
TIERS = ("daily", "weekly", "monthly")
DAY, WEEK = 24 * 60, 7 * 24 * 60
# A full copy of a large disk takes hours, so none starts in the last part of the window.
BACKUP_MARGIN = 4 * 60
RETRY = timedelta(minutes=5)
_tried: dict[str, datetime] = {}  # When the boot disk of a resident was last looked for, in this process.


class ProtectionRequest(ResidentProtectionChoice):
    """Set the same policy for one or several residents. Pausing keeps the retention and the start time."""

    resident_ids: list[UUID] = Field(min_length=1, max_length=64)
    enabled: bool = Field(default=True, strict=True)


class PlanRequest(BaseModel):
    """What a policy would need. ``new_disk_gb`` stands for an instance that is about to be created."""

    model_config = ConfigDict(extra="forbid")

    snapshot_daily: int = Field(ge=0, le=30, strict=True)
    backup_weekly: int = Field(ge=0, le=30, strict=True)
    resident_ids: list[UUID] = Field(default_factory=list, max_length=64)
    new_disk_gb: int | None = Field(default=None, ge=1, le=16384)

    @model_validator(mode="after")
    def something_to_plan(self):
        if not self.resident_ids and self.new_disk_gb is None:
            raise ValueError("resident_ids or new_disk_gb is required")
        return self


def error(code: str, status: int = 409) -> HTTPException:
    return HTTPException(status, PREFIX + code)


def _require_account() -> None:
    """The schedulers work as the operator's backup account: without it no policy would ever run."""
    if not get_settings().backup_system_account_enabled:
        raise error("account", 503)


# ---------------------------------------------------------------------------
# Start times
# ---------------------------------------------------------------------------


def _minutes(value: str) -> int:
    hour, minute = map(int, value.split(":"))
    return hour * 60 + minute


def _clock(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def window(lane: str) -> tuple[int, int, ZoneInfo]:
    """First and last minute of the day in which a run of this lane may start."""
    settings = get_settings()
    start = _minutes(settings.gpu_resident_protection_window_start)
    end = _minutes(settings.gpu_resident_protection_window_end) - (BACKUP_MARGIN if lane == "backup" else 0)
    try:
        zone = ZoneInfo(settings.gpu_resident_protection_timezone)
    except (KeyError, ValueError, OSError):
        raise error("window_invalid", 503) from None
    if end - start < 120:
        raise error("window_invalid", 503)
    return start, end, zone


def _starts(config: dict, zone: ZoneInfo, *, weekly: bool) -> list[int]:
    """Local start minutes of a policy in the day, or in the week when the new policy runs weekly."""
    if not config.get("enabled") or not config.get("next_run_at"):
        return []
    try:
        run = datetime.fromisoformat(config["next_run_at"]).astimezone(zone)
    except (TypeError, ValueError):
        return []
    minute = run.hour * 60 + run.minute
    if not weekly:
        return [minute]
    if config.get("max_daily") or config.get("max_monthly"):
        return [day * DAY + minute for day in range(7)]
    return [run.weekday() * DAY + minute]


async def choose_start(lane: str, project_id: str, volume_id: str) -> dict:
    """The start farthest from every other policy of the lane, in all projects: they share the same storage."""
    start, end, zone = window(lane)
    weekly = lane == "backup"
    period = WEEK if weekly else DAY
    taken = [
        minute
        for config in await LANES[lane].list_policies()
        if (config["project_id"], config["volume_id"]) != (project_id, volume_id)
        for minute in _starts(config, zone, weekly=weekly)
    ]
    # Runs start a little after the quiet hours, when the slots that had to wait are used first.
    minutes = range(start + 30, end - 29, 30)
    offered = [day * DAY + minute for day in (range(7) if weekly else [0]) for minute in minutes]

    def distance(candidate: int) -> int:
        gaps = [abs(candidate - other) for other in taken]
        return min((min(gap, period - gap) for gap in gaps), default=period)

    best = max(offered, key=distance)  # The earliest of equally good ones.
    return {"schedule_time": _clock(best % DAY), "timezone": zone.key, "weekly_day": best // DAY}


def limits(lane: str) -> dict:
    start, end, zone = window(lane)
    return {"quiet": {"start": _clock(end), "end": _clock(start), "timezone": zone.key}, "queue": QUEUE}


def _kept_start(lane: str, config: dict | None) -> dict | None:
    """The start time that an earlier choice here was given, as long as it is still inside the window."""
    if not config or config.get("queue") != QUEUE:
        return None
    start, end, zone = window(lane)
    if config["timezone"] != zone.key or not start <= _minutes(config["schedule_time"]) < end:
        return None
    return {key: config[key] for key in ("schedule_time", "timezone", "weekly_day")}


def _retention(lane: str, choice) -> dict:
    return {
        "max_daily": choice.snapshot_daily if lane == "snapshot" else 0,
        "max_weekly": choice.backup_weekly if lane == "backup" else 0,
        "max_monthly": 0,
    }


async def _config(lane: str, project_id: str, volume_id: str) -> dict | None:
    if lane == "snapshot":
        return await auto_snapshot.get_auto_snapshot_config(project_id, volume_id)
    return await auto_backup.get_auto_backup_config(project_id, volume_id)


# ---------------------------------------------------------------------------
# Quota
# ---------------------------------------------------------------------------


async def _limits(conn) -> dict:
    """Limit and use of the project that the connection is scoped to. A missing number is never taken for no limit."""
    try:
        found = (await run_native(conn.block_storage.get_limits)).absolute
        rows = {
            "snapshots": (found.max_total_snapshots, found.total_snapshots_used),
            "gigabytes": (found.max_total_volume_gigabytes, found.total_gigabytes_used),
            "backups": (found.max_total_backups, found.total_backups_used),
            "backup_gigabytes": (found.max_total_backup_gigabytes, found.total_backup_gigabytes_used),
        }
        return {key: (int(limit), int(used)) for key, (limit, used) in rows.items()}
    except DispatcherUnavailable:
        raise
    except Exception:
        LOG.warning("Cinder limits are unavailable for boot disk protection", exc_info=True)
        raise error("quota_unavailable", 503) from None


async def _missing(conn, lane: str, wanted: dict[str, tuple[int, dict]]) -> dict[str, tuple[int, int]]:
    """{volume: (recovery points still to come, their GB)} until every policy of the lane is full."""
    rows = await run_native(cinder.list_snapshots if lane == "snapshot" else cinder.list_backups, conn)
    result = {}
    for volume_id, (size, config) in wanted.items():
        tiers = [row.get("auto_tier") for row in rows if row["volume_id"] == volume_id]
        count = sum(max(0, config.get(f"max_{tier}", 0) - tiers.count(tier)) for tier in TIERS)
        result[volume_id] = count, count * size
    return result


async def quota_plan(conn, project_id: str, disks: dict[str, int], choice, *, new_disk_gb: int = 0) -> dict:
    """Compare the quota with this choice, the unfilled promises of the project's other policies, and one spare point.

    The spare: the oldest point is deleted only after its replacement is complete. The queue makes one enough. Cinder
    counts a snapshot with the full size of its disk against the same gigabytes as the disks.
    """
    quota = await _limits(conn)
    try:
        sizes = {row.id: int(row.size) for row in await run_native(lambda: list(conn.block_storage.volumes()))}
    except DispatcherUnavailable:
        raise
    except Exception:
        LOG.warning("Volumes are unavailable for boot disk protection", exc_info=True)
        raise error("quota_unavailable", 503) from None
    chosen = {**disks, **({"new": new_disk_gb} if new_disk_gb else {})}
    rows = []
    for lane, counter, gigabytes in (("snapshot", "snapshots", "gigabytes"), ("backup", "backups", "backup_gigabytes")):
        retention = _retention(lane, choice)
        if not any(retention.values()):
            continue
        others = {
            config["volume_id"]: (sizes[config["volume_id"]], config)
            for config in await LANES[lane].list_policies()
            if config["project_id"] == project_id
            and config.get("enabled")
            and config["volume_id"] in sizes
            and config["volume_id"] not in chosen
        }
        missing = await _missing(conn, lane, {**others, **{key: (size, retention) for key, size in chosen.items()}})
        largest = max([size for size, _ in others.values()] + list(chosen.values()))
        for index, (resource, spare) in enumerate(((counter, 1), (gigabytes, largest))):
            limit, used = quota[resource]
            needed = sum(missing[key][index] for key in chosen)
            reserved = sum(missing[key][index] for key in others)
            if resource == "gigabytes":
                needed += new_disk_gb
            total = used + reserved + needed + spare
            rows.append(
                {
                    "resource": resource,
                    "limit": limit if limit >= 0 else None,
                    "used": used,
                    "other_policies": reserved,
                    "needed": needed,
                    "spare": spare,
                    "fits": limit < 0 or total <= limit,
                }
            )
    return {"project_id": project_id, "rows": rows, "fits": all(row["fits"] for row in rows)}


def boot_disk_gb(size: int | None) -> int:
    """What the instance creation uses when the form leaves the size open."""
    return size or get_settings().boot_volume_size_gb


async def require_creation_fits(conn, project_id: str, request) -> None:
    """Before a new resident with protection is accepted."""
    if request.protection is None:
        return
    _require_account()
    for lane in LANES:
        window(lane)
    size = boot_disk_gb(request.boot_volume_size_gb)
    if not (await quota_plan(conn, project_id, {}, request.protection, new_disk_gb=size))["fits"]:
        raise error("quota")


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


async def _residents(principal) -> list[GpuResidentInstance]:
    _, domain, _ = gpu_resident._scope(principal)
    async with base._storage() as session:
        return list(
            await session.scalars(
                select(GpuResidentInstance)
                .where(GpuResidentInstance.domain_id == domain, GpuResidentInstance.management == "managed")
                .order_by(GpuResidentInstance.name)
            )
        )


async def _lane(lane: str, project_id: str, volume_id: str, now: datetime) -> dict | None:
    config = await _config(lane, project_id, volume_id)
    if config is None:
        return None
    redis = await auto_backup._get_redis()
    running = bool(await redis.exists(LANES[lane]._key("active", project_id, volume_id)))
    due = config.get("next_run_at")
    return {
        "enabled": bool(config["enabled"]),
        **{f"keep_{tier}": config.get(f"max_{tier}", 0) for tier in TIERS},
        "next_run_at": due,
        # Due, but held back by the quiet hours or by another instance's copy.
        "waiting": bool(config["enabled"] and due and not running and datetime.fromisoformat(due) <= now),
        "running": running,
        "last_run_at": config.get("last_run_at"),
        "last_status": config.get("last_status"),
        "last_error_code": config.get("last_error_code")
        or ("failed" if config.get("last_status") == "error" else None),
    }


async def _entry(row: GpuResidentInstance, now: datetime) -> dict:
    pending = row.instance_request.get(KEY) or {}
    volume_id = removal.recorded_volume(row)
    lanes = {lane: await _lane(lane, row.project_id, volume_id, now) if volume_id else None for lane in LANES}
    present = [lane for lane in lanes.values() if lane]
    failures = [lane["last_error_code"] for lane in present if lane["last_error_code"]]
    if present:
        state = "on" if any(lane["enabled"] for lane in present) else "paused"
    elif pending:
        state = pending["state"]
    else:
        state = "off"
    return {
        "resident_id": row.resident_id,
        "name": row.name,
        "project_id": row.project_id,
        "status": row.status,
        "state": state,
        "error_code": failures[0] if failures else pending.get("error_code") if not present else None,
        **lanes,
    }


def options() -> dict:
    settings = get_settings()
    return {
        "defaults": {
            "snapshot_daily": settings.gpu_resident_protection_snapshot_daily,
            "backup_weekly": settings.gpu_resident_protection_backup_weekly,
        },
        "window": {
            "start": settings.gpu_resident_protection_window_start,
            "end": settings.gpu_resident_protection_window_end,
            "timezone": settings.gpu_resident_protection_timezone,
        },
    }


async def overview(principal) -> dict:
    """Every managed resident of the domain, from the database and the policy store only."""
    now = base._clock()
    return {**options(), "residents": [await _entry(row, now) for row in await _residents(principal)]}


async def detail(principal, resident_id: str) -> dict:
    """One resident with its existing recovery points, read from Cinder."""
    row = await removal.read_resident(principal, resident_id)
    gpu_resident_capabilities.require(row, "disk_protection")
    if row.management != "managed":
        raise HTTPException(422, "gpu_resident_disk_linked")
    points = {"boot_volume": None, "snapshots": [], "backups": [], "points_available": False}
    try:
        async with gpu_resident._resident_connection(row) as conn:
            volume = await removal.boot_volume(conn, row)
            if volume is not None:
                points = {
                    "boot_volume": {"id": volume.id, "name": volume.name or "", "size_gb": volume.size},
                    "snapshots": [removal.point(item) for item in await removal.snapshots_of(conn, volume.id)],
                    "backups": [
                        removal.point(item) | {"incremental": item.get("is_incremental")}
                        for item in await run_native(cinder.list_backups, conn, volume_id=volume.id)
                        if item["volume_id"] == volume.id
                    ],
                    "points_available": True,
                }
                if removal.recorded_volume(row) != volume.id:
                    await _record(row, volume.id)
                    row = await removal.read_resident(principal, resident_id)
    except DispatcherUnavailable:
        raise
    except HTTPException:
        raise
    except Exception:
        # The schedule and its last result are still worth showing.
        LOG.warning("Resident recovery points could not be read (resident=%s)", resident_id, exc_info=True)
    return {**options(), **await _entry(row, base._clock()), **points}


# ---------------------------------------------------------------------------
# Changing
# ---------------------------------------------------------------------------


async def _record(row: GpuResidentInstance, volume_id: str, *, drop: bool = False, failed: str | None = None) -> bool:
    """Save the proven boot disk and settle the choice made at creation. False when the resident is being removed."""
    async with base._storage() as session:
        current = await session.get(GpuResidentInstance, row.resident_id, with_for_update=True)
        if (
            current is None
            or current.status in gpu_resident_capabilities.LEAVING
            or (volume_id and current.instance_id != row.instance_id)
        ):
            return False
        request = {**current.instance_request, **({removal.BOOT: volume_id} if volume_id else {})}
        if failed and KEY not in request:
            return False  # The manager chose something else meanwhile.
        if drop:
            request.pop(KEY, None)
        elif failed:
            request[KEY] = {**request[KEY], "state": "failed", "error_code": failed}
        if request != current.instance_request:
            current.instance_request = request
            await session.commit()
    return True


async def _prove(principal, resident_ids) -> tuple[dict[str, list], list[dict]]:
    """{project: [(resident, volume)]} for every resident with a proven boot disk, and why the others have none."""
    projects, refused = {}, []
    for resident_id in dict.fromkeys(map(str, resident_ids)):
        row = await removal.read_resident(principal, resident_id)
        gpu_resident_capabilities.require(row, "disk_protection")
        if row.management != "managed":
            raise HTTPException(422, "gpu_resident_disk_linked")
        code = "disk_unproven"
        try:
            if row.status in gpu_resident_capabilities.LEAVING:
                raise native.Unsafe(code)
            async with gpu_resident._resident_connection(row) as conn:
                volume = await removal.boot_volume(conn, row)
            async with base._storage() as session:
                if volume is None or await removal.is_data_volume(session, volume.id):
                    raise native.Unsafe(code)
            projects.setdefault(row.project_id, []).append((row, volume))
            continue
        except DispatcherUnavailable:
            raise
        except (native.Unsafe, gpu_resident.ResidentDelegationMissing):
            pass
        except Exception:
            LOG.warning("Resident boot disk could not be read (resident=%s)", resident_id, exc_info=True)
            code = "unavailable"
        refused.append({"resident_id": resident_id, "name": row.name, "error_code": PREFIX + code})
    return projects, refused


async def plan(principal, request: PlanRequest, conn=None) -> dict:
    """What the choice needs in each project. Reads only."""
    _require_account()
    projects, refused = await _prove(principal, request.resident_ids)
    plans = []
    for project_id, rows in projects.items():
        async with gpu_resident._resident_connection(rows[0][0]) as trusted:
            plans.append(await quota_plan(trusted, project_id, {v.id: v.size for _, v in rows}, request))
    if request.new_disk_gb is not None:
        project_id, _, _ = gpu_resident._scope(principal)
        plans.append(await quota_plan(conn, project_id, {}, request, new_disk_gb=request.new_disk_gb))
    return {"projects": plans, "refused": refused, "fits": all(item["fits"] for item in plans) and not refused}


async def _enable(row: GpuResidentInstance, volume_id: str, request: ProtectionRequest) -> None:
    for lane, enable in (
        ("snapshot", auto_snapshot.enable_auto_snapshot),
        ("backup", auto_backup.enable_auto_backup),
    ):
        retention = _retention(lane, request)
        if not any(retention.values()):
            if lane == "snapshot":
                await auto_snapshot.disable_auto_snapshot(row.project_id, volume_id)
            else:
                await auto_backup.disable_auto_backup(row.project_id, volume_id)
            continue
        start = _kept_start(lane, await _config(lane, row.project_id, volume_id))
        await enable(
            row.project_id,
            volume_id,
            **retention,
            **(start or await choose_start(lane, row.project_id, volume_id)),
            enabled=request.enabled,
            force=request.force,
            extra=limits(lane),
        )


async def _note(row, user_id: str, action: str, volume_id: str, **extra) -> None:
    await activity.record(
        project_id=row.project_id,
        user_id=user_id,
        username=user_id,
        resource_type="volume",
        action=action,
        status="success",
        resource_id=volume_id,
        resource_name=resize.display_name(row)[:255],
        service="cinder",
        source="afterglow",
        extra={"resident_id": row.resident_id, **extra},
    )


async def configure(principal, request: ProtectionRequest) -> dict:
    """Nothing is saved unless every disk is proven and every project has room; then one resident after another."""
    _, _, user_id = gpu_resident._scope(principal)
    if request.enabled:
        _require_account()
    for lane in LANES:
        window(lane)
    projects, refused = await _prove(principal, request.resident_ids)
    if refused:
        raise HTTPException(409, refused[0]["error_code"])
    for project_id, rows in projects.items():
        await base._verify_project_writer(project_id, user_id)
        if request.enabled:
            async with gpu_resident._resident_connection(rows[0][0]) as conn:
                if not (await quota_plan(conn, project_id, {v.id: v.size for _, v in rows}, request))["fits"]:
                    raise error("quota")
    results = []
    for row, volume in (item for rows in projects.values() for item in rows):
        code = None
        try:
            # First the row: from here on, the choice made at creation is replaced and the worker leaves it alone.
            if await _record(row, volume.id, drop=True):
                await _enable(row, volume.id, request)
                current = await removal.read_resident(principal, row.resident_id)
                if current.status in gpu_resident_capabilities.LEAVING:
                    await removal.stop_schedule(row.project_id, volume.id)
                    code = PREFIX + "disk_unproven"
            else:
                code = PREFIX + "disk_unproven"
        except DispatcherUnavailable:
            raise
        except Exception:
            LOG.warning("Boot disk protection could not be saved (resident=%s)", row.resident_id, exc_info=True)
            code = PREFIX + "unavailable"
        if code is None:
            await _note(
                row,
                user_id,
                "volume.resident_protection_set",
                volume.id,
                enabled=request.enabled,
                snapshot_daily=request.snapshot_daily,
                backup_weekly=request.backup_weekly,
                force=request.force,
            )
        results.append({"resident_id": row.resident_id, "name": row.name, "error_code": code})
    return {"results": results}


async def turn_off(principal, resident_id: str) -> dict:
    """Remove the policies. Existing snapshots and backups stay and are no longer deleted by age."""
    _, _, user_id = gpu_resident._scope(principal)
    row = await removal.read_resident(principal, resident_id)
    gpu_resident_capabilities.require(row, "disk_protection")
    if row.management != "managed":
        raise HTTPException(422, "gpu_resident_disk_linked")
    await base._verify_project_writer(row.project_id, user_id)
    # Not proven again: the policies must also go when the instance is unreachable or gone.
    volume_id = removal.recorded_volume(row)
    await _record(row, "", drop=True)
    if volume_id:
        await removal.stop_schedule(row.project_id, volume_id)
        await _note(row, user_id, "volume.resident_protection_off", volume_id)
    return await _entry(await removal.read_resident(principal, resident_id), base._clock())


# ---------------------------------------------------------------------------
# Worker: record the boot disk, and start the policy chosen at creation
# ---------------------------------------------------------------------------


async def settle(row: GpuResidentInstance, now: datetime) -> None:
    """For a ready resident. Safe to repeat: the policies are created together or not at all, and only once."""
    pending = row.instance_request.get(KEY) or {}
    waiting = pending.get("state") == "pending"
    if row.management != "managed" or not row.instance_id or (row.instance_request.get(removal.BOOT) and not waiting):
        return
    if now - _tried.get(row.resident_id, now - RETRY) < RETRY:
        return
    _tried[row.resident_id] = now
    try:
        async with gpu_resident._resident_connection(row) as conn:
            volume = await run_native(removal.attached_boot_volume, conn, row, row.instance_id)
            if not waiting:
                await _record(row, volume.id)
                return
            choice = ResidentProtectionChoice(
                snapshot_daily=pending["snapshot_daily"], backup_weekly=pending["backup_weekly"], force=pending["force"]
            )
            if not any([await _config(lane, row.project_id, volume.id) for lane in LANES]):
                if not (await quota_plan(conn, row.project_id, {volume.id: volume.size}, choice))["fits"]:
                    await _record(row, volume.id, failed="quota")
                    return
                await _register(conn, row, volume.id, choice)
            if not await _settled(row, volume.id):
                return
    except DispatcherUnavailable:
        raise
    except (native.Unsafe, gpu_resident.ResidentDelegationMissing):
        if waiting:
            await _record(row, "", failed="disk_unproven")
        return
    _tried.pop(row.resident_id, None)


async def _register(conn, row, volume_id: str, choice) -> None:
    policies = {}
    for lane in LANES:
        retention = _retention(lane, choice)
        if any(retention.values()):
            start = await choose_start(lane, row.project_id, volume_id)
            policies[lane] = {**retention, **start, "extra": limits(lane)}
    await volume_protection.register_volume_protection(
        conn,
        row.project_id,
        volume_id,
        auto_snapshot="snapshot" in policies,
        auto_backup="backup" in policies,
        registration_id=_registration(row),
        policies=policies,
    )


def _registration(row) -> str:
    return f"gpu-resident:{row.resident_id}"


async def _settled(row, volume_id: str) -> bool:
    """Take back what was just registered when the manager removed the instance or turned protection off meanwhile."""
    async with base._storage() as session:
        current = await session.get(GpuResidentInstance, row.resident_id)
    chosen = (
        current is not None
        and current.status not in gpu_resident_capabilities.LEAVING
        and current.instance_request.get(KEY)
    )
    if chosen and await _record(row, volume_id, drop=True):
        return True
    await volume_protection.rollback_volume_protection(row.project_id, volume_id, _registration(row))
    return False
