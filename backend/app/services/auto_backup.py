"""Calendar-based Cinder backups with durable submission fences.

Policies and operation journals are authoritative Redis data, not expiring cache.
A slot is claimed before contacting Cinder and is never replayed after an ambiguous
submission. Daily backups extend Cinder's chain when a full base is available;
weekly/monthly backups are full. Retention runs only after completion.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
from contextlib import asynccontextmanager, contextmanager, nullcontext, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apscheduler.triggers.cron import CronTrigger
from keystoneauth1.exceptions.http import Forbidden, Unauthorized
from openstack.exceptions import HttpException
from pydantic import BaseModel, Field, field_validator, model_validator

from app.services import cinder
from app.services.cache import _get_redis, invalidate, invalidation
from app.services.work_dispatcher import DispatcherUnavailable, WorkDispatcher

_logger = logging.getLogger(__name__)
_PREFIX = "afterglow:auto_backup"
_ALL_KEY = f"{_PREFIX}:all_configs"
_POLL_SECONDS = 15
_LEASE_SECONDS = 90
_FAILURE_BACKOFF_SECONDS = 300
_RETENTION_DRAIN_SECONDS = 300
# A claimed submission shows in the volume's own state within this time; afterwards that state decides.
_SUBMISSION_SECONDS = 600
# How long an operation without a confirmed end keeps other policies of the same queue waiting.
_QUEUE_SECONDS = 12 * 3600
_AUTH_ERROR = "Scheduled protection cannot authenticate to this project; operator authorization is required."


@dataclass(frozen=True)
class RecoveryPointEngine:
    """Immutable provider lane; task-local binding keeps concurrent lanes isolated."""

    prefix: str
    resource: str


_ENGINE: ContextVar[RecoveryPointEngine | None] = ContextVar("cinder_recovery_engine", default=None)


@contextmanager
def using_engine(engine: RecoveryPointEngine):
    token = _ENGINE.set(engine)
    try:
        yield
    finally:
        _ENGINE.reset(token)


def _resource() -> str:
    engine = _ENGINE.get()
    return engine.resource if engine else "backup"


def _prefix() -> str:
    engine = _ENGINE.get()
    return engine.prefix if engine else _PREFIX


def _all_key() -> str:
    return f"{_prefix()}:all_configs" if _ENGINE.get() else _ALL_KEY


def _id_field() -> str:
    return f"{_resource()}_id"


def _provider(action: str):
    return getattr(cinder, f"{action}_{_resource()}{'s' if action == 'list' else ''}")


# Compare/renew/release follows hypervisor_review's renewable operation lease.
_RENEW = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('expire', KEYS[1], ARGV[2])
end
return 0
"""
_RELEASE = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('del', KEYS[1])
end
return 0
"""
_SAVE = """
if (redis.call('get', KEYS[1]) or '') ~= ARGV[1] then return 0 end
redis.call('set', KEYS[1], ARGV[2])
redis.call('sadd', KEYS[2], ARGV[3])
return 1
"""
_REMOVE = """
redis.call('del', KEYS[1])
if not redis.call('get', KEYS[3]) then redis.call('srem', KEYS[2], ARGV[1]) end
return 1
"""
_CLAIM = """
if redis.call('get', KEYS[1]) ~= ARGV[1] then return 0 end
if redis.call('get', KEYS[2]) ~= ARGV[2] then return 0 end
if redis.call('exists', KEYS[3]) == 1 or redis.call('exists', KEYS[4]) == 1 then return 0 end
if redis.call('exists', KEYS[5]) == 1 then return 0 end
if KEYS[6] then
  local holder = redis.call('get', KEYS[6])
  if holder and holder ~= ARGV[5] and redis.call('exists', ARGV[6] .. holder) == 1 then return 0 end
  redis.call('set', KEYS[6], ARGV[5], 'EX', ARGV[7])
end
redis.call('set', KEYS[3], ARGV[3])
redis.call('set', KEYS[4], ARGV[3])
redis.call('set', KEYS[1], ARGV[4])
return 1
"""
_RESULT = """
if redis.call('get', KEYS[2]) ~= ARGV[1] then return 0 end
if (redis.call('get', KEYS[1]) or '') ~= ARGV[2] then return 0 end
if redis.call('get', KEYS[3]) ~= ARGV[3] then return 0 end
if ARGV[4] ~= '' then redis.call('set', KEYS[1], ARGV[4]) end
redis.call('set', KEYS[4], ARGV[5])
if ARGV[6] == 'done' then
  redis.call('del', KEYS[3])
  if ARGV[4] == '' then redis.call('srem', KEYS[5], ARGV[7]) end
else redis.call('set', KEYS[3], ARGV[5]) end
return 1
"""
_FENCE = """
if redis.call('get', KEYS[1]) ~= ARGV[1] then return 0 end
local raw = redis.call('get', KEYS[2])
if not raw then return 0 end
local cfg = cjson.decode(raw)
if cfg.revision ~= ARGV[2] or cfg.enabled ~= true then return 0 end
return 1
"""
_AUTH_FAILURE = """
if redis.call('get', KEYS[2]) ~= ARGV[1] then return 0 end
if (redis.call('get', KEYS[1]) or '') ~= ARGV[2] then return 0 end
if redis.call('exists', KEYS[3]) == 1 then return 0 end
if ARGV[3] ~= '' then redis.call('set', KEYS[1], ARGV[3]) end
redis.call('set', KEYS[3], ARGV[4], 'EX', ARGV[5])
return 1
"""
_AUTH_CLEAR = """
if redis.call('get', KEYS[2]) ~= ARGV[1] then return 0 end
if redis.call('get', KEYS[1]) ~= ARGV[2] then return 0 end
redis.call('set', KEYS[1], ARGV[3])
return 1
"""


class PolicySettings(BaseModel):
    max_daily: int = Field(default=2, ge=0, le=30, strict=True)
    max_weekly: int = Field(default=2, ge=0, le=30, strict=True)
    max_monthly: int = Field(default=1, ge=0, le=30, strict=True)
    enabled: bool = Field(default=True, strict=True)
    schedule_time: str = "03:00"
    timezone: str = "UTC"
    weekly_day: int = Field(default=0, ge=0, le=6, strict=True)
    monthly_day: int = Field(default=1, ge=1, le=28, strict=True)
    force: bool = Field(default=False, strict=True)

    @field_validator("schedule_time")
    @classmethod
    def valid_time(cls, value: str) -> str:
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
            raise ValueError("schedule_time must be HH:mm")
        return value

    @field_validator("timezone")
    @classmethod
    def valid_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("timezone must be an IANA timezone") from None
        return value

    @model_validator(mode="after")
    def positive_enabled_tier(self):
        if self.enabled and not (self.max_daily or self.max_weekly or self.max_monthly):
            raise ValueError("An enabled policy needs at least one positive retention tier")
        return self


def _now(now: datetime | None) -> datetime:
    value = now or datetime.now(UTC)
    if value.tzinfo is None:
        raise ValueError("The scheduler clock must be timezone-aware")
    return value.astimezone(UTC)


def _time(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("Schedule timestamp must be a string")
    return _now(datetime.fromisoformat(value.replace("Z", "+00:00")))


def next_event(config: dict, now: datetime) -> tuple[str | None, str | None]:
    """Next strictly future UTC calendar event; monthly > weekly > daily on ties."""
    if not config["enabled"]:
        return None, None
    hour, minute = map(int, config["schedule_time"].split(":"))
    events = []
    for priority, tier in enumerate(("monthly", "weekly", "daily")):
        if config[f"max_{tier}"] == 0:
            continue
        args = (
            {"day": config["monthly_day"]}
            if tier == "monthly"
            else ({"day_of_week": config["weekly_day"]} if tier == "weekly" else {})
        )
        trigger = CronTrigger(hour=hour, minute=minute, timezone=ZoneInfo(config["timezone"]), **args)
        event = trigger.get_next_fire_time(None, _now(now) + timedelta(microseconds=1))
        if event is not None:
            events.append((event.astimezone(UTC), priority, tier))
    if not events:
        return None, None
    event, _, tier = min(events)
    return event.isoformat(), tier


def in_quiet_hours(config: dict, now: datetime) -> bool:
    """Whether a policy with ``quiet`` hours must keep a due slot waiting, for example during storage scrubbing."""
    quiet = config.get("quiet")
    if not isinstance(quiet, dict):
        return False
    try:
        start, end = quiet["start"], quiet["end"]
        local = _now(now).astimezone(ZoneInfo(quiet["timezone"])).strftime("%H:%M")
    except (KeyError, TypeError, ValueError, ZoneInfoNotFoundError):
        return False
    return start <= local < end if start <= end else local >= start or local < end


def _key(kind: str, project_id: str, volume_id: str) -> str:
    return f"{_prefix()}:{kind}:{project_id}:{volume_id}"


def _dump(value: dict) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True)


def _text(raw) -> str:
    return raw.decode() if isinstance(raw, bytes) else raw or ""


def _normalize(raw: str, project_id: str, volume_id: str, now: datetime) -> dict:
    config = json.loads(raw)
    if not isinstance(config, dict) or config.get("project_id") != project_id or config.get("volume_id") != volume_id:
        raise ValueError("Policy identity is invalid")
    if config.get("schema_version") not in (None, 1, 2):
        raise ValueError("Policy schema version is not supported")
    settings = PolicySettings.model_validate(config).model_dump()
    config.update(settings)
    if config.get("schema_version") != 2:
        config.update(schema_version=2, revision=secrets.token_hex(16), updated_at=now.isoformat())
        config["next_run_at"], config["next_tier"] = next_event(config, now)
    config.setdefault("created_at", now.isoformat())
    config.setdefault("last_run_at", None)
    config.setdefault("last_status", "never")
    config.setdefault(f"last_{_id_field()}", None)
    config.setdefault("last_error", None)
    config.setdefault("last_error_code", None)
    if not isinstance(config.get("revision"), str) or not config["revision"]:
        raise ValueError("Policy revision is invalid")
    if config["enabled"]:
        _time(config["next_run_at"])
        if config.get("next_tier") not in ("daily", "weekly", "monthly"):
            raise ValueError("Policy next tier is invalid")
        if config[f"max_{config['next_tier']}"] == 0:
            raise ValueError("Policy next tier is disabled")
    return config


def build_policy(
    project_id: str, volume_id: str, *, now: datetime | None = None, extra: dict | None = None, **settings
) -> dict:
    """Build a fresh durable policy without writing; registration can atomically save both lanes."""
    clock = _now(now)
    config = PolicySettings(**settings).model_dump()
    config.update(
        extra or {},
        project_id=project_id,
        volume_id=volume_id,
        schema_version=2,
        revision=secrets.token_hex(16),
        created_at=clock.isoformat(),
        updated_at=clock.isoformat(),
        last_run_at=None,
        last_status="never",
        last_error=None,
        last_error_code=None,
    )
    config[f"last_{_id_field()}"] = None
    config["next_run_at"], config["next_tier"] = next_event(config, clock)
    return config


async def get_auto_backup_config(project_id: str, volume_id: str, *, now: datetime | None = None) -> dict | None:
    redis = await _get_redis()
    key = _key("config", project_id, volume_id)
    while True:
        raw = _text(await redis.get(key))
        if not raw:
            return None
        try:
            config = _normalize(raw, project_id, volume_id, _now(now))
        except (ValueError, TypeError, KeyError):
            # Preserve the original bytes. A corrupt policy must not execute or disappear.
            try:
                saved = json.loads(raw)
            except ValueError:
                saved = {}
            config = PolicySettings().model_dump()
            if isinstance(saved, dict):
                config.update(saved)
            for field, default in (
                ("created_at", None),
                ("updated_at", None),
                ("last_run_at", None),
                (f"last_{_id_field()}", None),
            ):
                config.setdefault(field, default)
            config["identity_verified"] = (
                isinstance(saved, dict)
                and saved.get("project_id") == project_id
                and saved.get("volume_id") == volume_id
            )
            config.update(
                project_id=project_id,
                volume_id=volume_id,
                enabled=False,
                next_run_at=None,
                next_tier=None,
                last_status="error",
                last_error=f"Saved {_resource()} policy is invalid; edit it before resuming.",
            )
            return config
        normalized = _dump(config)
        if normalized == raw:
            return config
        if await redis.eval(_SAVE, 2, key, _all_key(), raw, normalized, f"{project_id}:{volume_id}"):
            return config


async def enable_auto_backup(
    project_id: str,
    volume_id: str,
    max_daily: int = 2,
    max_weekly: int = 2,
    max_monthly: int = 1,
    *,
    enabled: bool = True,
    schedule_time: str = "03:00",
    timezone: str = "UTC",
    weekly_day: int = 0,
    monthly_day: int = 1,
    force: bool = False,
    extra: dict | None = None,
    now: datetime | None = None,
) -> dict:
    """Upsert a policy, preserving history and beginning at the next future event.

    ``extra`` holds scheduling limits of the owner of the policy (``quiet``, ``queue``); an edit without it keeps them.
    """
    settings = PolicySettings(
        max_daily=max_daily,
        max_weekly=max_weekly,
        max_monthly=max_monthly,
        enabled=enabled,
        schedule_time=schedule_time,
        timezone=timezone,
        weekly_day=weekly_day,
        monthly_day=monthly_day,
        force=force,
    ).model_dump()
    clock = _now(now)
    redis = await _get_redis()
    key = _key("config", project_id, volume_id)
    while True:
        raw = _text(await redis.get(key))
        try:
            saved = json.loads(raw) if raw else {}
        except ValueError:
            # Explicit edits can repair corrupt data without losing the original payload.
            saved = {"invalid_legacy_payload": raw}
        config = dict(saved) if isinstance(saved, dict) else {"invalid_legacy_payload": saved}
        # An explicit policy edit supersedes instance-creation compensation ownership.
        config.pop("registration_id", None)
        config.update(
            {**settings, **(extra or {})},
            volume_id=volume_id,
            project_id=project_id,
            schema_version=2,
            revision=secrets.token_hex(16),
            updated_at=clock.isoformat(),
        )
        config.setdefault("created_at", clock.isoformat())
        for field, default in (
            ("last_run_at", None),
            ("last_status", "never"),
            (f"last_{_id_field()}", None),
            ("last_error", None),
            ("last_error_code", None),
        ):
            config.setdefault(field, default)
        config["next_run_at"], config["next_tier"] = next_event(config, clock)
        if await redis.eval(_SAVE, 2, key, _all_key(), raw, _dump(config), f"{project_id}:{volume_id}"):
            from app.services.backup_system_account import ensure_project

            await ensure_project(project_id)
            return config


async def disable_auto_backup(project_id: str, volume_id: str) -> None:
    """Remove only the policy, never Cinder backups or a submission journal."""
    redis = await _get_redis()
    await redis.eval(
        _REMOVE,
        3,
        _key("config", project_id, volume_id),
        _all_key(),
        _key("active", project_id, volume_id),
        f"{project_id}:{volume_id}",
    )


async def list_auto_backup_configs(project_id: str) -> list[dict]:
    redis = await _get_redis()
    configs = []
    for member in await redis.smembers(_all_key()):
        pid, separator, vid = _text(member).partition(":")
        if separator and pid == project_id:
            config = await get_auto_backup_config(pid, vid)
            if config is not None:
                configs.append(config)
    return configs


async def list_policies() -> list[dict]:
    """Every readable policy of this lane, of all projects, to spread start times. Never returned to a user."""
    redis = await _get_redis()
    policies = []
    for member in await redis.smembers(_all_key()):
        project_id, _, volume_id = _text(member).partition(":")
        try:
            config = json.loads(_text(await redis.get(_key("config", project_id, volume_id))) or "null")
        except ValueError:
            continue
        if isinstance(config, dict) and (config.get("project_id"), config.get("volume_id")) == (project_id, volume_id):
            policies.append(config)
    return policies


async def in_flight(project_id: str, volume_id: str, *, now: datetime | None = None) -> bool:
    """Whether an automatic backup or snapshot of this volume was just requested or is known to be running."""
    from app.services import auto_snapshot

    redis = await _get_redis()
    clock = _now(now)
    for prefix in (_PREFIX, auto_snapshot._PREFIX):
        raw = _text(await redis.get(f"{prefix}:active:{project_id}:{volume_id}"))
        if not raw:
            continue
        operation = json.loads(raw)
        if operation["status"] == "creating":
            return True
        if operation["status"] == "unknown" and clock - _time(operation["submitted_at"]) < timedelta(
            seconds=_SUBMISSION_SECONDS
        ):
            return True
    return False


class VolumeLease:
    def __init__(self, redis, key: str, owner: str):
        self.redis, self.key, self.owner = redis, key, owner
        self.lost = False

    async def renew(self):
        while True:
            await asyncio.sleep(_LEASE_SECONDS / 3)
            try:
                if not await self.redis.eval(_RENEW, 1, self.key, self.owner, _LEASE_SECONDS):
                    self.lost = True
                    return
            except Exception:
                self.lost = True
                return

    async def current(self, project_id: str, volume_id: str, revision: str) -> bool:
        return not self.lost and bool(
            await self.redis.eval(_FENCE, 2, self.key, _key("config", project_id, volume_id), self.owner, revision)
        )


@asynccontextmanager
async def _volume_lease(redis, project_id: str, volume_id: str, *, owner: str | None = None):
    lease = VolumeLease(redis, _key("lease", project_id, volume_id), owner or secrets.token_hex(24))
    acquired = (
        _text(await redis.get(lease.key)) == owner
        if owner is not None
        else await redis.set(lease.key, lease.owner, nx=True, ex=_LEASE_SECONDS)
    )
    if not acquired:
        yield None
        return
    renewal = asyncio.create_task(lease.renew())
    try:
        yield lease
    finally:
        renewal.cancel()
        with suppress(asyncio.CancelledError):
            await renewal
        await redis.eval(_RELEASE, 1, lease.key, lease.owner)


def _make_proxy(project_id):
    """Authenticate the real target project; Cinder creates in the token's project."""
    from app.services.backup_system_account import get_connection_for_project
    from app.services.instance_usage import prove_project_scope

    conn = get_connection_for_project(project_id)
    try:
        # An operator target binding cannot authorize creation in another project.
        if vars(conn).get("_afterglow_usage_operator_scope") is not None:
            raise RuntimeError("Scheduled recovery points require exact-project credentials")
        prove_project_scope(conn, project_id)
        conn._afterglow_exact_project_scope = True
    except BaseException:
        conn.close()
        raise
    return conn


async def _backed_off(redis, project_id, volume_id, clock):
    raw = await redis.get(_key("retry", project_id, volume_id))
    return bool(raw and _time(_text(raw)) > clock)


async def _record_auth_failure(redis, lease, project_id, volume_id, raw, clock, exc):
    retry_at = clock + timedelta(seconds=_FAILURE_BACKOFF_SECONDS)
    config = json.loads(raw) if raw else None
    if config is not None:
        config.update(last_status="error", last_error=_AUTH_ERROR, last_error_code="account")
    if not lease.lost and await redis.eval(
        _AUTH_FAILURE,
        3,
        _key("config", project_id, volume_id),
        lease.key,
        _key("retry", project_id, volume_id),
        lease.owner,
        raw,
        _dump(config) if config is not None else "",
        retry_at.isoformat(),
        _FAILURE_BACKOFF_SECONDS,
    ):
        _logger.warning(
            "Scheduled %s project authentication rejected; retry deferred for %s seconds; "
            "check whether service account has no role in project",
            _resource(),
            _FAILURE_BACKOFF_SECONDS,
            extra={
                "project_id": project_id,
                "exception_type": type(exc).__name__,
                "retry_after_seconds": _FAILURE_BACKOFF_SECONDS,
            },
        )


async def _clear_auth_failure(redis, lease, project_id, volume_id, revision):
    raw = _text(await redis.get(_key("config", project_id, volume_id)))
    config = json.loads(raw) if raw else None
    if lease.lost or not config or config["revision"] != revision or config.get("last_error") != _AUTH_ERROR:
        return
    # Do not invent a completed recovery point if this cycle only deferred its slot.
    config.update(
        last_status="never" if config.get("last_run_at") is None else "unknown", last_error=None, last_error_code=None
    )
    await redis.eval(
        _AUTH_CLEAR,
        2,
        _key("config", project_id, volume_id),
        lease.key,
        lease.owner,
        raw,
        _dump(config),
    )


async def _sdk(fn, *args, **kwargs):
    # Do not close a connection or release its lease while a worker thread is submitting.
    work = asyncio.create_task(asyncio.to_thread(fn, *args, **kwargs))
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        with suppress(Exception):
            await work
        raise


async def _result(redis, lease, project_id, volume_id, operation, *, done=False) -> bool:
    active_key = _key("active", project_id, volume_id)
    active_raw = _text(await redis.get(active_key))
    if not active_raw or json.loads(active_raw)["slot"] != operation["slot"] or lease.lost:
        return False
    config_key = _key("config", project_id, volume_id)
    while True:
        raw = _text(await redis.get(config_key))
        config = json.loads(raw) if raw else None
        if config is not None:
            config.update(
                last_run_at=operation["submitted_at"],
                last_status=operation["status"],
                **{f"last_{_id_field()}": operation.get(_id_field())},
                last_error=operation.get("error"),
                last_error_code=operation.get("error_code"),
            )
            if _resource() == "backup":
                config.update(
                    last_backup_method=operation.get("backup_method"),
                    last_full_fallback=operation.get("full_fallback", False),
                )
                if "retained_over_limit" in operation:
                    config["retained_over_limit"] = operation["retained_over_limit"]
        if await redis.eval(
            _RESULT,
            5,
            config_key,
            lease.key,
            active_key,
            operation["slot"],
            _all_key(),
            lease.owner,
            raw,
            active_raw,
            _dump(config) if config is not None else "",
            _dump(operation),
            "done" if done else "active",
            f"{project_id}:{volume_id}",
        ):
            return True
        if _text(await redis.get(lease.key)) != lease.owner or _text(await redis.get(active_key)) != active_raw:
            return False


def _owned(backup: dict, project_id: str, volume_id: str) -> bool:
    if _resource() == "snapshot":
        metadata = backup.get("metadata")
        return (
            bool(project_id and volume_id)
            and backup.get("project_id") == project_id
            and backup.get("volume_id") == volume_id
            and isinstance(metadata, dict)
            and metadata.get("afterglow_policy_kind") == "auto_snapshot"
            and metadata.get("afterglow_project_id") == project_id
            and metadata.get("afterglow_volume_id") == volume_id
            and metadata.get("afterglow_tier") in ("daily", "weekly", "monthly")
            and bool(metadata.get("afterglow_revision"))
            and bool(metadata.get("afterglow_slot"))
        )
    return (
        bool(project_id and volume_id)
        and backup.get("project_id") == project_id
        and backup.get("volume_id") == volume_id
    )


def _tier(backup: dict, project_id: str, volume_id: str) -> str | None:
    if not _owned(backup, project_id, volume_id):
        return None
    if _resource() == "snapshot":
        metadata = backup["metadata"]
        tier = metadata["afterglow_tier"]
        slot_prefix = _key("slot", project_id, volume_id) + ":"
        slot = metadata["afterglow_slot"]
        if not isinstance(slot, str) or not slot.startswith(slot_prefix):
            return None
        try:
            due = _time(slot[len(slot_prefix) :])
        except ValueError:
            return None
        return tier if backup.get("name") == _point_name(project_id, volume_id, tier, due) else None
    name = backup.get("name") or ""
    for tier in ("monthly", "weekly", "daily"):
        # Legacy names are considered only with exact source/project metadata, never prefix alone.
        if re.fullmatch(rf"auto_{re.escape(volume_id[:8])}_{tier}_\d{{8}}", name):
            return tier
        prefix = re.escape(f"afterglow_auto_{project_id}_{volume_id}_{tier}_")
        if re.fullmatch(rf"{prefix}\d{{8}}T\d{{6}}Z", name):
            return tier
    return None


def classify_recovery_point(point: dict, project_id: str, *, resource: str = "backup") -> str | None:
    """Return an automatic tier only after the scheduler's exact ownership proof."""
    if resource not in ("backup", "snapshot"):
        raise ValueError("Unsupported recovery point resource")
    prefix = "afterglow:auto_snapshot" if resource == "snapshot" else _PREFIX
    with using_engine(RecoveryPointEngine(prefix, resource)):
        return _tier(point, project_id, point.get("volume_id") or "")


def _created_time(backup: dict) -> datetime | None:
    value = backup.get("created_at")
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        # Cinder's offset-free created_at representation is UTC.
        return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    except ValueError:
        return None


def _point_name(project_id, volume_id, tier, due):
    kind = "afterglow_auto_snapshot" if _resource() == "snapshot" else "afterglow_auto"
    return f"{kind}_{project_id}_{volume_id}_{tier}_{due.strftime('%Y%m%dT%H%M%SZ')}"


def _snapshot_metadata(project_id, volume_id, operation):
    return {
        "afterglow_policy_kind": "auto_snapshot",
        "afterglow_project_id": project_id,
        "afterglow_volume_id": volume_id,
        "afterglow_tier": operation["tier"],
        "afterglow_revision": operation["revision"],
        "afterglow_slot": operation["slot"],
    }


def _matches_operation(point, project_id, volume_id, operation):
    if not _owned(point, project_id, volume_id) or point.get("name") != operation["name"]:
        return False
    return _resource() != "snapshot" or all(
        point["metadata"].get(key) == value
        for key, value in _snapshot_metadata(project_id, volume_id, operation).items()
    )


def _scoped(conn, project_id, value):
    """Fill Cinder's admin-only backup project attribute from a proven exact-project, non-admin session.

    `backup:backup_project_attribute` defaults to `rule:admin_api`, so a project-scoped member sees
    `project_id=None` on its own backups. Such a session can only list or read its own project's backups,
    so the proven scope supplies the owner. A visible foreign owner is never overwritten, and sessions
    without the proof keep the strict rule (None stays unowned).
    """
    if _resource() != "backup" or vars(conn).get("_afterglow_exact_project_scope") is not True:
        return value
    for row in value if isinstance(value, list) else [value]:
        if isinstance(row, dict) and row.get("project_id") is None:
            row["project_id"] = project_id
    return value


def _source_owned(source, project_id):
    if _resource() == "snapshot":
        return cinder._extension_owned(source, project_id)
    return getattr(source, "project_id", None) == project_id


def _safe_completed(backup: dict) -> bool:
    return (
        backup.get("status") == "available"
        and (_resource() == "snapshot" or isinstance(backup.get("is_incremental"), bool))
        and bool(backup.get("id"))
        and _created_time(backup) is not None
    )


async def _invalidate_backups(project_id):
    await invalidate(f"afterglow:cinder:{project_id}:{_resource()}s*")
    await invalidation.invalidate_mutation_count("cinder", project_id)


async def _daily_incremental(conn, project_id, volume_id, max_daily):
    """Bound an owned chain to the daily retention window.

    Cinder selects the latest available parent by data_timestamp, including
    manual points; the public API exposes no parent graph. Only points at or
    after the latest usable owned full can make its chain uncertain. An older
    failed/manual point must not prevent recovery on a fresh full base.
    Rotate to full when adding another point would exceed max_daily.
    Cinder revalidates on POST; rejection never authorizes a second POST.
    """
    if max_daily <= 1:
        return False
    backups = _scoped(conn, project_id, await _sdk(cinder.list_backups, conn, volume_id=volume_id))
    points = [point for point in backups if _owned(point, project_id, volume_id)]
    fulls = [
        point
        for point in points
        if _tier(point, project_id, volume_id) is not None
        and _safe_completed(point)
        and point["is_incremental"] is False
    ]
    if not fulls:
        return False
    base = max(fulls, key=_created_time)
    base_time = _created_time(base)
    recent = []
    for point in points:
        created = _created_time(point)
        if created is None:
            return False
        if created < base_time:
            continue
        if _tier(point, project_id, volume_id) is None or not _safe_completed(point):
            return False
        recent.append(point)
    # Equal timestamps cannot establish ordering. Count conservatively rather
    # than losing an increment at the boundary of Cinder's timestamp precision.
    increments = sum(point["is_incremental"] is True and _created_time(point) >= base_time for point in recent)
    return increments < max_daily - 1


async def _prune_backups(conn, lease, project_id, volume_id, config):
    backups = _scoped(conn, project_id, await _sdk(cinder.list_backups, conn, volume_id=volume_id))
    candidates = []
    submitted = False
    for tier in ("monthly", "weekly", "daily"):
        count = config[f"max_{tier}"]
        if count == 0:
            continue  # A disabled tier is not consent to delete its recovery points.
        completed = [
            point for point in backups if _tier(point, project_id, volume_id) == tier and _safe_completed(point)
        ]
        completed.sort(key=_created_time, reverse=True)
        candidates.extend(completed[count:])
    # Children are created after their parents, including chains across tiers.
    # Cinder exposes only a dependency flag, not parent IDs. Freshly read that
    # flag before every DELETE; a manual child must protect its managed parent.
    candidates.sort(key=_created_time, reverse=True)
    retained = {point["id"] for point in candidates}
    while candidates:
        deleted = set()
        blocked = []
        for old in candidates:
            fresh = _scoped(conn, project_id, await _sdk(cinder.get_backup, conn, old["id"]))
            if _tier(fresh, project_id, volume_id) != _tier(old, project_id, volume_id) or not _safe_completed(fresh):
                continue
            if fresh.get("has_dependent_backups") is not False:
                blocked.append(old)
                continue
            source = await _sdk(conn.block_storage.get_volume, volume_id)
            if not _source_owned(source, project_id) or not await lease.current(
                project_id, volume_id, config["revision"]
            ):
                return sorted(retained), False
            try:
                await _sdk(cinder.delete_backup, conn, old["id"])
            except HttpException as exc:
                if exc.status_code not in (400, 409):
                    raise
                # A manual incremental can appear between our GET and DELETE.
                fresh = _scoped(conn, project_id, await _sdk(cinder.get_backup, conn, old["id"]))
                if fresh.get("has_dependent_backups") is not True:
                    raise
                blocked.append(old)
                continue
            deleted.add(old["id"])
            submitted = True
            retained.discard(old["id"])
            await _invalidate_backups(project_id)
        if not deleted:
            break
        # Immediate provider deletions can release parents in this pass.
        # Asynchronous Cinder deletes retain the active journal for later ticks.
        candidates = blocked
    if submitted:
        backups = _scoped(conn, project_id, await _sdk(cinder.list_backups, conn, volume_id=volume_id))
    pending = [
        point["id"]
        for point in backups
        if _tier(point, project_id, volume_id) is not None and point.get("status") == "deleting"
    ]
    retained.update(pending)  # Accepted DELETE is not observed disappearance.
    return sorted(retained), bool(pending)


async def _prune(conn, redis, lease, project_id, volume_id, config):
    if _resource() == "backup":
        return await _prune_backups(conn, lease, project_id, volume_id, config)
    backups = _scoped(conn, project_id, await _sdk(_provider("list"), conn, volume_id=volume_id))
    for tier in ("monthly", "weekly", "daily"):
        count = config[f"max_{tier}"]
        if count == 0:
            continue  # A disabled tier is not consent to delete its recovery points.
        completed = [b for b in backups if _tier(b, project_id, volume_id) == tier and _safe_completed(b)]
        completed.sort(key=_created_time, reverse=True)
        for old in completed[count:]:
            fresh = _scoped(conn, project_id, await _sdk(_provider("get"), conn, old["id"]))
            if _tier(fresh, project_id, volume_id) != tier or not _safe_completed(fresh):
                continue
            source = await _sdk(conn.block_storage.get_volume, volume_id)
            if not _source_owned(source, project_id):
                return
            if not await lease.current(project_id, volume_id, config["revision"]):
                return
            deletion_key = None
            if _resource() == "snapshot":
                # A lost DELETE response is not permission to replay a mutation.
                # This non-expiring fence also survives a crash before submission.
                deletion_key = _key("prune", project_id, volume_id) + ":" + old["id"]
                deletion = {
                    "snapshot_id": old["id"],
                    "revision": config["revision"],
                    "status": "unknown",
                }
                if not await redis.set(deletion_key, _dump(deletion), nx=True):
                    continue
                if not await lease.current(project_id, volume_id, config["revision"]):
                    return
            await _sdk(_provider("delete"), conn, old["id"])
            if deletion_key is not None:
                deletion["status"] = "submitted"
                await redis.set(deletion_key, _dump(deletion))
            await _invalidate_backups(project_id)


async def _reconcile(conn, redis, lease, project_id, volume_id, operation, now):
    retention_only = _resource() == "backup" and bool(operation.get("retention_started_at"))
    if retention_only:
        # The durable drain marker is written only after confirmed completion.
        # Later deletion/restoration of that backup cannot undo its receipt.
        operation.update(status="available", error=None)
    else:
        try:
            if operation.get(_id_field()):
                backup = _scoped(conn, project_id, await _sdk(_provider("get"), conn, operation[_id_field()]))
            else:
                backups = _scoped(conn, project_id, await _sdk(_provider("list"), conn, volume_id=volume_id))
                matches = [b for b in backups if _matches_operation(b, project_id, volume_id, operation)]
                backup = matches[0] if len(matches) == 1 else None
            if not backup or not _matches_operation(backup, project_id, volume_id, operation):
                raise ValueError(f"{_resource().title()} identity is not confirmed")
            operation[_id_field()] = backup["id"]
            status = backup.get("status")
            operation["error_code"] = "failed" if status == "error" else None
            operation["status"] = (
                "available"
                if status == "available"
                else "error"
                if status == "error"
                else ("creating" if status in ("creating", "restoring") else "unknown")
            )
            operation["error"] = (
                f"Cinder {_resource()} failed."
                if status == "error"
                else (
                    f"{_resource().title()} completion is not yet confirmed."
                    if operation["status"] == "unknown"
                    else None
                )
            )
        except Exception:
            operation.update(
                status="unknown",
                error=f"{_resource().title()} acceptance or completion could not be confirmed; it will not be resubmitted.",
            )
    if not await _result(redis, lease, project_id, volume_id, operation):
        return
    if operation["status"] in ("available", "error"):
        await _invalidate_backups(project_id)
    prune_pending = False
    if operation["status"] == "available" and (retention_only or _safe_completed(backup)):
        config = await get_auto_backup_config(project_id, volume_id)
        if config and await lease.current(project_id, volume_id, operation["revision"]):
            retained = await _prune(conn, redis, lease, project_id, volume_id, config)
            if _resource() == "backup":
                retained, prune_pending = retained
                operation["retained_over_limit"] = retained
                if prune_pending:
                    operation.setdefault("retention_started_at", now.isoformat())
    if operation["status"] in ("available", "error"):
        await _result(redis, lease, project_id, volume_id, operation, done=not prune_pending)


def _peer_active_key(project_id: str, volume_id: str) -> str:
    if _resource() == "snapshot":
        prefix = _PREFIX
    else:
        from app.services import auto_snapshot

        prefix = auto_snapshot._PREFIX
    return f"{prefix}:active:{project_id}:{volume_id}"


async def _waiting(redis, member: str, config: dict, now: datetime) -> bool:
    """Avoid opening a project connection on every scan for a slot that cannot start yet; the claim decides."""
    if in_quiet_hours(config, now):
        return True
    queue = config.get("queue")
    holder = _text(await redis.get(f"{_prefix()}:queue:{queue}")) if queue else ""
    return holder not in ("", member) and bool(await redis.exists(f"{_prefix()}:active:{holder}"))


async def _held_by_resize(volume_id: str) -> bool:
    from app.services import gpu_resident_resize

    try:
        return await gpu_resident_resize.holds([volume_id])
    except Exception:
        _logger.warning("Resident changes could not be checked before a recovery point", exc_info=True)
        return True


async def _cycle(conn, redis, lease, project_id, volume_id, now):
    active = _text(await redis.get(_key("active", project_id, volume_id)))
    if active:
        operation = json.loads(active)
        if _resource() == "backup" and operation.get("retention_started_at"):
            operation.update(status="available", error=None)
            deadline = _time(operation["retention_started_at"]) + timedelta(seconds=_RETENTION_DRAIN_SECONDS)
            config = await get_auto_backup_config(project_id, volume_id, now=now)
            if config and config.get("next_run_at"):
                deadline = min(deadline, _time(config["next_run_at"]))
            if now >= deadline:
                # Housekeeping must not block protection forever. Keep the
                # over-limit receipt; a later completed backup rechecks Cinder.
                if not await _result(redis, lease, project_id, volume_id, operation, done=True):
                    return
            else:
                return await _reconcile(conn, redis, lease, project_id, volume_id, operation, now)
        else:
            return await _reconcile(conn, redis, lease, project_id, volume_id, operation, now)
    config = await get_auto_backup_config(project_id, volume_id, now=now)
    if not config or not config["enabled"] or _time(config["next_run_at"]) > now:
        return
    if in_quiet_hours(config, now):
        return  # The slot stays due and is used when the quiet hours end.
    peer_active_key = _peer_active_key(project_id, volume_id)
    if await redis.exists(peer_active_key):
        # A claimed peer may already have reached Cinder even when its response
        # was lost. Keep this unsubmitted slot due until that operation resolves.
        return
    raw = _text(await redis.get(_key("config", project_id, volume_id)))
    if not raw or json.loads(raw).get("revision") != config["revision"]:
        return
    volume = await _sdk(conn.block_storage.get_volume, volume_id)
    if _source_owned(volume, project_id) and getattr(volume, "status", None) in ("backing-up", "creating-snapshot"):
        defer = _resource() == "snapshot"
        if not defer:
            from app.services.auto_snapshot import get_auto_snapshot_config

            peer_config = await get_auto_snapshot_config(project_id, volume_id, now=now)
            defer = bool(peer_config and peer_config["enabled"])
        if defer:
            # Preserve standalone backup skip semantics; only new snapshot or
            # paired policies defer an unsubmitted slot on a transient source.
            return
    if not _source_owned(volume, project_id):
        reason = "Source volume ownership could not be confirmed."
    elif getattr(volume, "status", None) not in ("available", "in-use"):
        reason = f"Source volume is not in a safe {_resource()} state."
    elif volume.status == "in-use" and not config["force"]:
        reason = f"Scheduled in-use {_resource()}s require explicit force consent."
    else:
        reason = None
    tier = config["next_tier"]
    due = config["next_run_at"]
    slot = _key("slot", project_id, volume_id) + ":" + due
    operation = {
        "slot": slot,
        "revision": config["revision"],
        "tier": tier,
        "name": _point_name(project_id, volume_id, tier, _time(due)),
        "submitted_at": now.isoformat(),
        _id_field(): None,
        "status": "skipped" if reason else "unknown",
        "error": reason,
        "error_code": "source" if reason else None,
    }
    if _resource() == "backup":
        incremental = (
            not reason
            and tier == "daily"
            and await _daily_incremental(conn, project_id, volume_id, config["max_daily"])
        )
        operation.update(
            backup_method="incremental" if incremental else "full",
            full_fallback=bool(not reason and tier == "daily" and not incremental),
        )
    advanced = dict(config)
    advanced["next_run_at"], advanced["next_tier"] = next_event(config, now)
    advanced.update(
        last_run_at=now.isoformat(),
        last_status=operation["status"],
        **{f"last_{_id_field()}": None},
        last_error=reason or f"{_resource().title()} submission is awaiting confirmation.",
        last_error_code=operation["error_code"],
    )
    # Policies of one queue run one after another, so that several large volumes are never copied together.
    queue = config.get("queue")
    queued = isinstance(queue, str) and bool(queue) and not reason
    claimed = await redis.eval(
        _CLAIM,
        6 if queued else 5,
        _key("config", project_id, volume_id),
        lease.key,
        _key("active", project_id, volume_id),
        slot,
        peer_active_key,
        *([f"{_prefix()}:queue:{queue}"] if queued else []),
        raw,
        lease.owner,
        _dump(operation),
        _dump(advanced),
        *([f"{project_id}:{volume_id}", f"{_prefix()}:active:", _QUEUE_SECONDS] if queued else []),
    )
    if not claimed:
        return
    if reason:
        await _result(redis, lease, project_id, volume_id, operation, done=True)
        return
    # A resident change checks the journal claimed above after it recorded itself, so one of the two always yields.
    if await _held_by_resize(volume_id):
        operation.update(
            status="skipped",
            error="The instance was being changed; the next scheduled run is not affected.",
            error_code="instance_changing",
        )
        await _result(redis, lease, project_id, volume_id, operation, done=True)
        return
    if not await lease.current(project_id, volume_id, config["revision"]):
        operation.update(status="skipped", error=f"Policy changed before {_resource()} submission.")
        await _result(redis, lease, project_id, volume_id, operation, done=True)
        return
    try:
        options = (
            {"metadata": _snapshot_metadata(project_id, volume_id, operation)}
            if _resource() == "snapshot"
            else {"incremental": operation["backup_method"] == "incremental"}
        )
        backup = await _sdk(
            _provider("create"),
            conn,
            volume_id,
            operation["name"],
            f"Scheduled {operation['backup_method'] + ' backup' if _resource() == 'backup' else 'snapshot'} ({tier})",
            force=config["force"],
            **options,
        )
        backup = _scoped(conn, project_id, backup)
        if not backup.get("id"):
            raise ValueError(f"Cinder did not return a {_resource()} ID")
        if not _owned(backup, project_id, volume_id):
            raise ValueError(f"Cinder {_resource()} ownership could not be confirmed")
        operation.update({_id_field(): backup["id"], "status": "creating", "error": None})
    except HttpException as exc:
        if exc.status_code in (400, 401, 403, 404, 405, 409, 413, 422, 429):
            quota = exc.status_code == 413
            operation.update(
                status="error",
                error=f"The project's storage quota does not allow another {_resource()}."
                if quota
                else f"Cinder rejected the scheduled {_resource()} request.",
                error_code="quota" if quota else "rejected",
            )
        else:
            operation.update(
                status="unknown",
                error=f"{_resource().title()} acceptance could not be confirmed; it will not be resubmitted.",
            )
    except Exception:
        operation.update(
            status="unknown",
            error=f"{_resource().title()} acceptance could not be confirmed; it will not be resubmitted.",
        )
    await _result(redis, lease, project_id, volume_id, operation, done=operation["status"] == "error")
    if operation["status"] in ("creating", "unknown"):
        await _invalidate_backups(project_id)
    # SDK acceptance is not completion; only a subsequent provider read can authorize pruning.


async def run_backup_cycle(conn, project_id: str, volume_id: str, *, now: datetime | None = None) -> None:
    """Consumer hook: one leased cycle using a caller-owned SDK connection and UTC clock."""
    redis = await _get_redis()
    async with _volume_lease(redis, project_id, volume_id) as lease:
        if lease:
            await _cycle(conn, redis, lease, project_id, volume_id, _now(now))


async def scheduler_tick(
    *, now: datetime | None = None, connection_factory=None, dispatcher: WorkDispatcher | None = None
) -> None:
    """One leader-only schedule scan and this worker's assigned execution batch.

    Production retains its participant across ticks. Standalone consumers join
    for this tick only. Every acquired project SDK connection is closed, including
    cancellation while its synchronous factory is still running.
    A supplied participant must belong to this configured recovery-point lane.
    """
    if dispatcher is not None and dispatcher.prefix != _prefix():
        raise ValueError("Work dispatcher namespace does not match the recovery-point lane")
    clock = _now(now)
    context = WorkDispatcher(await _get_redis(), _prefix()) if dispatcher is None else nullcontext(dispatcher)
    async with context as participant:
        await _schedule_tick(participant, clock)
        await _execute_tick(participant, clock, connection_factory)


async def _schedule_tick(dispatcher: WorkDispatcher, clock: datetime) -> None:
    redis = dispatcher.redis
    if await dispatcher.is_leader():
        runnable = []
        for member in await redis.smembers(_all_key()):
            member = _text(member)
            project_id, separator, volume_id = member.partition(":")
            if not separator or not project_id or not volume_id:
                continue
            if await _backed_off(redis, project_id, volume_id, clock):
                continue
            try:
                config = await get_auto_backup_config(project_id, volume_id, now=clock)
                active = await redis.exists(_key("active", project_id, volume_id))
                if active or (
                    config
                    and config["enabled"]
                    and config["next_run_at"]
                    and _time(config["next_run_at"]) <= clock
                    and not await _waiting(redis, member, config, clock)
                ):
                    runnable.append(member)
            except Exception:
                _logger.warning("Scheduled %s policy scan failed (volume=%s)", _resource(), volume_id, exc_info=True)
        await dispatcher.publish(runnable)


async def _execute_tick(dispatcher: WorkDispatcher, clock: datetime, connection_factory=None) -> None:
    if connection_factory is None:
        connection_factory = _make_proxy
    redis = dispatcher.redis

    # A later leader scan may refill queues during a slow SDK call. Bound this
    # tick to its initial batch so active reconciliation cannot monopolize it.
    for _ in range(await dispatcher.pending()):
        claimed = await dispatcher.claim(_LEASE_SECONDS)
        if claimed is None:
            break
        member, owner = claimed
        project_id, _, volume_id = member.partition(":")
        try:
            async with _volume_lease(redis, project_id, volume_id, owner=owner) as lease:
                if not lease:
                    continue
                if await _backed_off(redis, project_id, volume_id, clock):
                    continue
                await redis.delete(_key("retry", project_id, volume_id))
                config = await get_auto_backup_config(project_id, volume_id, now=clock)
                active = await redis.exists(_key("active", project_id, volume_id))
                if not active and (
                    not config
                    or not config["enabled"]
                    or not config["next_run_at"]
                    or _time(config["next_run_at"]) > clock
                ):
                    continue
                from app.services import gpu_resident_resize

                if not active and await gpu_resident_resize.holds([volume_id]):
                    continue  # A busy volume cannot be given to the new server; the slot stays due.
                raw = _text(await redis.get(_key("config", project_id, volume_id)))
                if config and (not raw or json.loads(raw).get("revision") != config["revision"]):
                    continue
                if connection_factory is _make_proxy:
                    from app.services.backup_system_account import ensure_project

                    try:
                        await ensure_project(project_id, require_ready=True)
                    except (Unauthorized, Forbidden) as exc:
                        await _record_auth_failure(redis, lease, project_id, volume_id, raw, clock, exc)
                        continue
                creation = asyncio.create_task(asyncio.to_thread(connection_factory, project_id))
                conn = None
                try:
                    conn = await asyncio.shield(creation)
                    await _cycle(conn, redis, lease, project_id, volume_id, clock)
                    await _clear_auth_failure(
                        redis, lease, project_id, volume_id, config["revision"] if config else None
                    )
                except (Unauthorized, Forbidden) as exc:
                    if conn is not None:
                        raise
                    await _record_auth_failure(redis, lease, project_id, volume_id, raw, clock, exc)
                except asyncio.CancelledError:
                    if conn is None:
                        # A cancelled shield does not cancel its factory thread.
                        # Drain it before SDK close, lease release and worker leave.
                        with suppress(Exception):
                            conn = await creation
                    raise
                finally:
                    if conn is not None:
                        await _sdk(conn.close)
        except Exception:
            _logger.warning("Scheduled %s cycle failed (volume=%s)", _resource(), volume_id, exc_info=True)


async def _schedule_loop(dispatcher: WorkDispatcher) -> None:
    while True:
        try:
            await _schedule_tick(dispatcher, _now(None))
        except DispatcherUnavailable:
            raise
        except Exception:
            _logger.warning("%s: schedule scan failed", _prefix(), exc_info=True)
        await asyncio.sleep(_POLL_SECONDS)


async def _execution_loop(dispatcher: WorkDispatcher) -> None:
    while True:
        try:
            await _execute_tick(dispatcher, _now(None))
        except DispatcherUnavailable:
            raise
        except Exception:
            _logger.warning("%s: assigned execution failed", _prefix(), exc_info=True)
        await asyncio.sleep(_POLL_SECONDS)


async def scheduler_loop() -> None:
    """Supervise independent scheduling/execution until drained shutdown or rejoin."""
    while True:
        try:
            redis = await _get_redis()
            async with WorkDispatcher(redis, _prefix()) as dispatcher:
                tasks = (
                    asyncio.create_task(_schedule_loop(dispatcher)),
                    asyncio.create_task(_execution_loop(dispatcher)),
                )
                try:
                    done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                    for task in done:
                        task.result()
                finally:
                    # wait() does not propagate cancellation to children. Cancel
                    # each once; a second cancellation could interrupt SDK drain.
                    for task in tasks:
                        if not task.done():
                            task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
        except Exception:
            _logger.warning("%s: dispatcher coordination unavailable", _prefix(), exc_info=True)
        await asyncio.sleep(_POLL_SECONDS)
