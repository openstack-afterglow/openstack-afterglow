"""Who provided each compute host: the platform or one organization domain.

A record only. Nothing here grants access, reserves capacity, changes a quota or charges anyone.
A host without a row is owned by the platform; a store that cannot be read is an error, never "platform".
External GPU servers are not stored here: the domain that registered one is its provider.
"""

import logging
from datetime import UTC

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.common.errors import public_service_error
from app.database import get_session_factory
from app.models.db import GpuResidentInstance
from app.models.gpu_external_server import GpuExternalServer
from app.models.host_provider import HostProvider, HostProviderChange, _now
from app.services.gpu_resident_capabilities import LEAVING

logger = logging.getLogger(__name__)
UNAVAILABLE = "host_provider_storage_unavailable"


def _factory():
    factory = get_session_factory()
    if factory is None:
        raise public_service_error(503, UNAVAILABLE)
    return factory


def _public(row: HostProvider) -> dict:
    return {
        "host_id": row.host_id,
        "host_name": row.host_name,
        "provider_domain_id": row.provider_domain_id,
        "updated_by_user_id": row.updated_by_user_id,
        "updated_at": row.updated_at.replace(tzinfo=UTC).isoformat(),
    }


async def snapshot() -> dict:
    """Recorded hosts, and the external GPU servers of each domain counted from their registration."""
    try:
        async with _factory()() as db:
            hosts = (await db.scalars(select(HostProvider).order_by(HostProvider.host_name))).all()
            external = (
                await db.execute(
                    select(GpuExternalServer.domain_id, func.count(), func.sum(GpuResidentInstance.gpu_count))
                    .join(GpuResidentInstance, GpuResidentInstance.resident_id == GpuExternalServer.resident_id)
                    .where(GpuResidentInstance.status.not_in(tuple(LEAVING)))
                    .group_by(GpuExternalServer.domain_id)
                    .order_by(GpuExternalServer.domain_id)
                )
            ).all()
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Host providers could not be read", exc_info=True)
        raise public_service_error(503, UNAVAILABLE) from exc
    return {
        "hosts": [_public(row) for row in hosts],
        "external_servers": [
            {"domain_id": domain_id, "servers": servers, "gpus": int(gpus or 0)}
            for domain_id, servers, gpus in external
        ],
    }


async def assign(
    host_id: str, host_name: str, domain_id: str | None, *, actor_id: str, reason: str | None
) -> tuple[dict, str | None, bool]:
    """Store the provider and its history in one transaction. Returns (row, previous domain, changed)."""
    try:
        async with _factory()() as db, db.begin():
            row = await db.scalar(select(HostProvider).where(HostProvider.host_id == host_id).with_for_update())
            previous = row.provider_domain_id if row else None
            if previous == domain_id:
                unrecorded = {"host_id": host_id, "host_name": host_name, "provider_domain_id": None}
                unrecorded |= {"updated_by_user_id": None, "updated_at": None}
                return (_public(row) if row else unrecorded), previous, False
            now = _now()
            if row is None:
                row = HostProvider(host_id=host_id)
                db.add(row)
            row.host_name = host_name
            row.provider_domain_id = domain_id
            row.updated_by_user_id = actor_id
            row.updated_at = now
            db.add(
                HostProviderChange(
                    host_id=host_id,
                    host_name=host_name,
                    previous_domain_id=previous,
                    provider_domain_id=domain_id,
                    actor_user_id=actor_id,
                    reason=reason,
                    created_at=now,
                )
            )
            await db.flush()
            result = _public(row)
        return result, previous, True
    except HTTPException:
        raise
    except IntegrityError as exc:
        # Two administrators stored the first row of this host at the same time.
        raise HTTPException(409, "host_provider_conflict") from exc
    except Exception as exc:
        logger.warning("Host provider could not be stored", exc_info=True)
        raise public_service_error(503, UNAVAILABLE) from exc
