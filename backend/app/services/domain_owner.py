"""Per-domain Afterglow owner: the single manager who controls other managers.

The primary key makes a second owner impossible. Succession is one SQL UPDATE that is
guarded by the caller's own ownership under a row lock, so the previous owner loses
the role in the same commit that the successor gains it.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.common.errors import public_service_error
from app.database import get_session_factory
from app.models.domain_owner import DomainOwner

logger = logging.getLogger(__name__)


@asynccontextmanager
async def session():
    factory = get_session_factory()
    if factory is None:
        raise public_service_error(503, "domain_owner_storage_unavailable")
    try:
        async with factory() as db:
            yield db
    except HTTPException:
        raise
    except Exception as exc:
        raise public_service_error(503, "domain_owner_storage_unavailable") from exc


async def _row(db, domain_id, *, lock=False):
    query = select(DomainOwner).where(DomainOwner.domain_id == domain_id)
    if lock:
        query = query.with_for_update()
    return (await db.execute(query)).scalar_one_or_none()


async def get(domain_id) -> str | None:
    async with session() as db:
        row = await _row(db, domain_id)
        return row.user_id if row else None


@asynccontextmanager
async def locked(domain_id):
    """Hold the owner row for the whole mutation; yields (db, current owner id or None)."""
    async with session() as db:
        row = await _row(db, domain_id, lock=True)
        try:
            yield db, (row.user_id if row else None)
        except BaseException:
            await db.rollback()
            raise


async def assign(db, domain_id, user_id, actor_id) -> None:
    """Insert or replace the one owner row, then commit. Caller proved the preconditions."""
    row = await _row(db, domain_id, lock=True)
    if row is None:
        db.add(DomainOwner(domain_id=domain_id, user_id=user_id, updated_by_user_id=actor_id))
    else:
        row.user_id = user_id
        row.updated_by_user_id = actor_id
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "domain_owner_conflict") from exc


async def set_initial(domain_id, user_id) -> None:
    """Creator of a new organization owns it. A storage fault must not orphan a created domain."""
    try:
        async with session() as db:
            if await _row(db, domain_id) is None:
                db.add(DomainOwner(domain_id=domain_id, user_id=user_id, updated_by_user_id=user_id))
                await db.commit()
    except Exception:
        logger.exception("Domain %s was created without an owner; a system administrator must designate one", domain_id)


async def assert_not_owner(domain_id, user_id) -> None:
    if await get(domain_id) == user_id:
        raise HTTPException(409, "domain_owner_transfer_required")


async def assert_user_not_owner(user_id) -> None:
    """Disabling or deleting an identity must not erase a domain's only owner."""
    async with session() as db:
        found = (await db.execute(select(DomainOwner.domain_id).where(DomainOwner.user_id == user_id))).first()
    if found is not None:
        raise HTTPException(409, "domain_owner_transfer_required")
