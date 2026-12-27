"""Scripts that a person runs on a server with one command: ``curl -fsSL <address>/api/v1/setup/<code> | sudo bash``.

The code in the address is random, works for a short time and is kept only as a hash. It belongs to one task that a
domain manager created, so whoever has it gets the script of that task and nothing else. The script holds no secret.
Everything lives in Redis until shortly after the code has expired; nothing of it is worth keeping.

A kind of script is one entry in ``SCRIPTS``: a function that makes the text from the data of its task and the address
of the code. ``REPORTS`` has what happens when such a script reports back, for the kinds that do.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import shlex
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import HTTPException
from redis.exceptions import RedisError

from app.config import get_settings
from app.services import cache
from app.services.gpu_installer import public_origin

PATH = "/api/v1/setup"
UNAVAILABLE = "gpu_external_setup_unavailable"
VALID_SECONDS = 30 * 60
# The result stays readable for the wizard and for a script that is still waiting.
KEEP_SECONDS = VALID_SECONDS + 30 * 60
_CODE = re.compile(r"[A-Za-z0-9_-]{24}")
_URL = re.compile(r"https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9_-]+)+")
_PREFIX = "afterglow:server-script"

_TEMPLATE = Path(__file__).resolve().parent.parent / "data" / "server-setup.sh"
_ACCOUNT = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
_PUBLIC_KEY = re.compile(r"ssh-ed25519 [A-Za-z0-9+/]{40,120}={0,2}")


@dataclass(frozen=True)
class Task:
    id: str
    kind: str
    data: dict
    expires_at: int
    # What changes while the script runs, as text.
    fields: dict[str, str]

    @property
    def expired(self) -> bool:
        return time.time() >= self.expires_at


def base_url() -> str:
    """The public HTTPS address of this Afterglow from its settings, never from a request; "" when there is none."""
    origin = public_origin(get_settings().public_api_base)
    return origin if origin.startswith("https://") else ""


def available() -> bool:
    return bool(base_url())


def commands(url: str) -> dict[str, str]:
    return {
        "command": f"curl -fsSL {url} | sudo bash",
        "download_command": f"curl -fsSL {url} -o afterglow-setup.sh\nless afterglow-setup.sh\nsudo bash afterglow-setup.sh",
    }


# ---------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------


def render_setup(kind: str, data: dict, url: str) -> str:
    """Every value has a strict pattern and is quoted on top of that."""
    account, public_key = data["account"], data["public_key"]
    if not (_ACCOUNT.fullmatch(account) and _PUBLIC_KEY.fullmatch(public_key) and _URL.fullmatch(url)):
        raise ValueError("a value does not belong into a script")
    text = _TEMPLATE.read_text(encoding="utf-8")
    for name, value in {"ACCOUNT": account, "PUBLIC_KEY": public_key, "REPORT_URL": url, "KIND": kind}.items():
        text = text.replace(f"__AFTERGLOW_{name}__", shlex.quote(value), 1)
    from app.services import reservation_guest_tools

    return text.replace("__AFTERGLOW_GUEST_TOOLS__", reservation_guest_tools.bootstrap(), 1)


# kind -> text of the script, from (kind, data of the task, address of the code)
SCRIPTS: dict[str, Callable[[str, dict, str], str]] = {"external": render_setup, "linked": render_setup}
# kind -> what to do with the validated body that the script sent back
REPORTS: dict[str, Callable[[Task, str], Awaitable[None]]] = {}


def refusal(korean: str, english: str) -> str:
    """A script too, because the answer may be piped into a shell. The texts are constants of this module's callers."""
    lines = " ".join(shlex.quote(line) for line in (f"Afterglow: {korean}", f"Afterglow: {english}"))
    return f"#!/bin/sh\n{{ printf '%s\\n' {lines} >&2; exit 1; }}\n"


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------


def _code_key(code: str) -> str:
    return f"{_PREFIX}:code:{hashlib.sha256(code.encode()).hexdigest()}"


def _task_key(task_id: str) -> str:
    return f"{_PREFIX}:task:{task_id}"


def _unavailable() -> HTTPException:
    return HTTPException(503, UNAVAILABLE)


async def issue(kind: str, data: dict, *, task_id: str | None = None) -> tuple[Task, str]:
    """A new task and the address of its code. This is the only time that the code can be seen."""
    if kind not in SCRIPTS:
        raise ValueError("unknown kind of script")
    base = base_url()
    if not base:
        raise HTTPException(409, "gpu_external_setup_no_address")
    code, task_id = secrets.token_urlsafe(18), task_id or str(uuid4())
    url = f"{base}{PATH}/{code}"
    SCRIPTS[kind](kind, data, url)  # A value that no script can carry is refused now and not on the server.
    expires_at = int(time.time()) + VALID_SECONDS
    stored = {"kind": kind, "data": json.dumps(data), "expires_at": str(expires_at)}
    try:
        client = await cache._get_redis()
        async with client.pipeline(transaction=True) as pipe:
            pipe.hset(_task_key(task_id), mapping=stored)
            pipe.expire(_task_key(task_id), KEEP_SECONDS)
            pipe.set(_code_key(code), task_id, ex=KEEP_SECONDS)
            await pipe.execute()
    except RedisError:
        raise _unavailable() from None
    return Task(task_id, kind, data, expires_at, {}), url


async def read(task_id: str) -> Task | None:
    try:
        client = await cache._get_redis()
        stored = await client.hgetall(_task_key(str(UUID(task_id))))
    except RedisError:
        raise _unavailable() from None
    if not {"kind", "data", "expires_at"} <= stored.keys():
        return None
    kind, data, expires_at = stored.pop("kind"), stored.pop("data"), stored.pop("expires_at")
    return Task(task_id, kind, json.loads(data), int(expires_at), stored)


async def find(code: str) -> Task | None:
    """The task of a code, also after it has expired; the caller decides what still works then."""
    if not _CODE.fullmatch(code):
        return None
    try:
        client = await cache._get_redis()
        task_id = await client.get(_code_key(code))
    except RedisError:
        raise _unavailable() from None
    return await read(task_id) if task_id else None


async def write(task_id: str, **fields: str) -> None:
    try:
        client = await cache._get_redis()
        async with client.pipeline(transaction=True) as pipe:
            pipe.hset(_task_key(task_id), mapping=fields)
            pipe.expire(_task_key(task_id), KEEP_SECONDS)
            await pipe.execute()
    except RedisError:
        raise _unavailable() from None


async def decide(task_id: str, decision: str) -> bool:
    """Exactly one decision can stand, such as "register" or "cancel". False when another one was first."""
    try:
        client = await cache._get_redis()
        await client.hsetnx(_task_key(task_id), "decision", decision)
        return await client.hget(_task_key(task_id), "decision") == decision
    except RedisError:
        raise _unavailable() from None


async def undecide(task_id: str) -> None:
    try:
        client = await cache._get_redis()
        await client.hdel(_task_key(task_id), "decision")
    except RedisError:
        raise _unavailable() from None


async def lease(task_id: str, seconds: int, *, renew: bool = False) -> bool:
    """One worker at a time follows a report. A lease that ran out means that this worker is gone."""
    key = f"{_task_key(task_id)}:lease"
    try:
        client = await cache._get_redis()
        return bool(await (client.expire(key, seconds) if renew else client.set(key, "1", nx=True, ex=seconds)))
    except RedisError:
        raise _unavailable() from None


async def leased(task_id: str) -> bool:
    try:
        client = await cache._get_redis()
        return bool(await client.exists(f"{_task_key(task_id)}:lease"))
    except RedisError:
        raise _unavailable() from None


async def release(task_id: str) -> None:
    try:
        client = await cache._get_redis()
        await client.delete(f"{_task_key(task_id)}:lease")
    except RedisError:
        raise _unavailable() from None


async def allow(address: str, action: str, per_minute: int) -> bool:
    """Counted in Redis, so that every worker and controller agrees."""
    who = hashlib.sha256(address.encode()).hexdigest()[:32]
    key = f"{_PREFIX}:rate:{action}:{who}:{int(time.time() // 60)}"
    try:
        client = await cache._get_redis()
        async with client.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, 120)
            count, _ = await pipe.execute()
    except RedisError:
        raise _unavailable() from None
    return int(count) <= per_minute
