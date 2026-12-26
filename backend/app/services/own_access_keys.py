"""Afterglow's records of the S3 access keys that people issued on the web.

Keystone chooses the access string and has no field for a name, so the name, the time and
the fact that a key was issued here live in this table. It never holds a secret.

An issuing writes its row before Keystone is asked and adds the access string afterwards.
While such a row is open, a key that Keystone already lists may still become a recorded
one, so browser uploads wait instead of choosing a key.
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.exc import DataError

from app.database import get_session_factory, is_db_available, is_db_configured
from app.models.own_access_key import OwnAccessKey

# An issuing may store its key for this long. An open row counts a little longer, so that
# different clocks and a slow commit cannot turn a key that was already chosen into a recorded one.
FINISH_SECONDS = 90
OPEN_SECONDS = 150
_READ_TIMEOUT_SECONDS = 30


def key_id(access: str) -> str:
    """The ID that Keystone gives the stored row of this access string."""
    return hashlib.sha256(access.encode()).hexdigest()


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def created_text(row: OwnAccessKey) -> str:
    return _utc(row.created_at).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_open(row: OwnAccessKey) -> bool:
    return row.access_key is None and datetime.now(UTC) - _utc(row.created_at) < timedelta(seconds=OPEN_SECONDS)


@asynccontextmanager
async def _transaction():
    if not is_db_available():
        raise HTTPException(503, "credential_unavailable")
    try:
        async with get_session_factory()() as session, session.begin():
            yield session
    except HTTPException:
        raise
    except DataError:
        # The character set of the database cannot hold this name.
        raise HTTPException(422, "credential_invalid_input") from None
    except Exception:
        raise HTTPException(503, "credential_unavailable") from None


async def load(user_id: str) -> list[OwnAccessKey]:
    async with _transaction() as session:
        return list((await session.execute(select(OwnAccessKey).where(OwnAccessKey.user_id == user_id))).scalars())


async def begin(user_id: str, project_id: str, name: str) -> OwnAccessKey:
    row = OwnAccessKey(
        id=uuid.uuid4().hex, user_id=user_id, project_id=project_id, name=name, created_at=datetime.now(UTC)
    )
    async with _transaction() as session:
        session.add(row)
    return row


async def finish(row: OwnAccessKey, access: str) -> None:
    """Record the key of an open issuing. Refuses when the row is gone or no longer counts as open."""
    if datetime.now(UTC) - _utc(row.created_at) > timedelta(seconds=FINISH_SECONDS):
        raise HTTPException(503, "credential_unavailable")
    async with _transaction() as session:
        changed = await session.execute(
            update(OwnAccessKey)
            .where(OwnAccessKey.id == row.id, OwnAccessKey.access_key.is_(None))
            .values(access_key=access)
        )
        if changed.rowcount != 1:
            raise HTTPException(503, "credential_unavailable")


async def drop(rows: list[OwnAccessKey]) -> None:
    if rows:
        async with _transaction() as session:
            await session.execute(delete(OwnAccessKey).where(OwnAccessKey.id.in_([row.id for row in rows])))


async def names() -> dict[tuple[str, str, str], str]:
    """Names by (Keystone row ID, user, project), for the administrator inventory."""
    async with _transaction() as session:
        rows = (await session.execute(select(OwnAccessKey).where(OwnAccessKey.access_key.is_not(None)))).scalars()
        return {(key_id(row.access_key), row.user_id, row.project_id): row.name for row in rows}


async def _issued(user_id: str, project_id: str) -> tuple[set[str], bool]:
    if not is_db_configured():
        return set(), False  # Without a database nothing can be issued on the web.
    rows = await load(user_id)
    return (
        {row.access_key for row in rows if row.access_key},
        any(is_open(row) and row.project_id == project_id for row in rows),
    )


def reader(user_id: str, project_id: str) -> Callable[[], tuple[set[str], bool]]:
    """For a worker thread: the recorded access strings, and whether an issuing is still open.

    Make it on the event loop that owns the database connections. The returned function raises
    when the records cannot be read, so that nobody takes "unknown" for "not issued here".
    """
    loop = asyncio.get_running_loop()

    def read():
        future = asyncio.run_coroutine_threadsafe(_issued(user_id, project_id), loop)
        try:
            return future.result(timeout=_READ_TIMEOUT_SECONDS)
        except TimeoutError:
            future.cancel()
            raise

    return read
