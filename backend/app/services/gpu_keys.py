"""A user's own SSH public keys for GPU reservations.

Only the public half is stored. A reservation copies the chosen key when it is saved, so deleting a key stops it from
being picked for new or edited reservations; it does not reach into a reservation that already carries the copy.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.models.db import GpuUserSshKey
from app.models.gpu_reservations import MAX_SSH_KEYS_PER_USER, AddGpuSshKeyRequest, ssh_key_identity
from app.services import gpu_reservations as base
from app.services import identity_roles


def _user(token_info: dict) -> str:
    user_id = token_info.get("user_id")
    if not isinstance(user_id, str) or not user_id:
        raise HTTPException(403, "gpu_reservation_project_scope_required")
    return user_id


def _dto(row: GpuUserSshKey) -> dict[str, Any]:
    return {
        "key_id": row.key_id,
        "key_type": row.key_type,
        "fingerprint": row.fingerprint,
        "comment": row.comment,
        "created_at": base._iso(row.created_at),
    }


async def list_keys(token_info: dict) -> dict[str, Any]:
    user_id = _user(token_info)
    async with base._storage() as session:
        rows = (
            (
                await session.execute(
                    select(GpuUserSshKey)
                    .where(GpuUserSshKey.user_id == user_id)
                    .order_by(GpuUserSshKey.created_at, GpuUserSshKey.key_id)
                )
            )
            .scalars()
            .all()
        )
    return {"keys": [_dto(row) for row in rows], "limit": MAX_SSH_KEYS_PER_USER}


@identity_roles._complete_mutation
async def add_key(token_info: dict, request: AddGpuSshKeyRequest) -> dict[str, Any]:
    user_id = _user(token_info)
    key_id, key_type, fingerprint = ssh_key_identity(request.public_key)
    now = base._clock()
    async with base._storage() as session:
        existing = await session.get(GpuUserSshKey, (user_id, key_id))
        if existing is not None:
            return _dto(existing)
        count = await session.scalar(
            select(func.count()).select_from(GpuUserSshKey).where(GpuUserSshKey.user_id == user_id)
        )
        if (count or 0) >= MAX_SSH_KEYS_PER_USER:
            raise HTTPException(409, "gpu_ssh_key_limit_reached")
        row = GpuUserSshKey(
            user_id=user_id,
            key_id=key_id,
            key_type=key_type,
            public_key=request.public_key,
            fingerprint=fingerprint,
            comment=request.comment,
            created_at=base._db_time(now),
        )
        session.add(row)
        try:
            await session.flush()
        except IntegrityError:
            # A concurrent identical add won the race; the key exists, which is what the caller asked for.
            await session.rollback()
            existing = await session.get(GpuUserSshKey, (user_id, key_id))
            if existing is None:
                raise
            return _dto(existing)
        result = _dto(row)
        await session.commit()
        return result


@identity_roles._complete_mutation
async def delete_key(token_info: dict, key_id: str) -> dict[str, Any]:
    user_id = _user(token_info)
    async with base._storage() as session:
        row = await session.get(GpuUserSshKey, (user_id, key_id))
        if row is None:
            raise HTTPException(404, "gpu_ssh_key_not_found")
        result = _dto(row)
        await session.delete(row)
        await session.commit()
        return result


async def resolve_key(token_info: dict, key_id: str) -> str:
    """The public key behind a registered ``key_id`` of the caller; never another user's."""
    user_id = _user(token_info)
    async with base._storage() as session:
        row = await session.get(GpuUserSshKey, (user_id, key_id))
    if row is None:
        raise HTTPException(422, "gpu_reservation_key_unavailable")
    return row.public_key
