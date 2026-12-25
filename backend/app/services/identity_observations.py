"""Evidence of when and how an account came to exist, from Afterglow's own records."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError

from app.database import get_session_factory, is_db_available
from app.models.account_spaces import AccountIdentityTransfer
from app.models.domain_iam import DomainEnrollment
from app.models.enrollment_policy import NativeMappingRule, SignupRequest
from app.models.identity_observation import IdentityObservationState, IdentityUserObservation

_logger = logging.getLogger(__name__)
_CHUNK = 1000
_STATE_ID = 1


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


async def observe(user_ids: list[str], started: datetime, *, existing: set[str] = frozenset()) -> None:
    """Record accounts missing from earlier complete listings. Never fails the listing itself.

    ``existing`` names accounts whose first appearance says nothing about their age.
    """
    factory = get_session_factory() if is_db_available() else None
    if factory is None or not user_ids:
        return
    try:
        async with factory() as session:
            state = (
                await session.execute(
                    select(IdentityObservationState).where(IdentityObservationState.id == _STATE_ID).with_for_update()
                )
            ).scalar_one_or_none()
            if state is None:
                session.add(IdentityObservationState(id=_STATE_ID, observed_at=started))
                await session.flush()
                previous = None
            else:
                previous = _utc(state.observed_at)
                if started <= previous:
                    return  # A newer listing already answered for this moment.
            known = set((await session.execute(select(IdentityUserObservation.user_id))).scalars())
            rows = [
                {
                    "user_id": user_id,
                    "baseline": previous is None or user_id in existing,
                    "first_observed_at": started,
                    "absent_at": previous,
                }
                for user_id in sorted(set(user_ids) - known)
            ]
            for start in range(0, len(rows), _CHUNK):
                await session.execute(insert(IdentityUserObservation), rows[start : start + _CHUNK])
            if previous is not None:
                await session.execute(
                    update(IdentityObservationState)
                    .where(IdentityObservationState.id == _STATE_ID)
                    .values(observed_at=started)
                )
            await session.commit()
    except IntegrityError:
        _logger.info("Another process recorded the first user listing")
    except Exception as exc:
        _logger.warning("User listing could not be recorded (%s)", type(exc).__name__)


async def creation_evidence(paths: dict[str, str]) -> dict:
    """Raises when a record store cannot be read, so absence is never mistaken for proof."""
    factory = get_session_factory() if is_db_available() else None
    if factory is None:
        raise RuntimeError("Account records are unavailable")
    records: dict[str, dict] = {}
    markers: dict[str, dict] = {}
    async with factory() as session:
        enrollments = await session.execute(
            select(
                DomainEnrollment.kind,
                DomainEnrollment.user_id,
                DomainEnrollment.token_hash,
                DomainEnrollment.created_at,
                DomainEnrollment.accepted_at,
            ).where(DomainEnrollment.new_user.is_(True))
        )
        for row in enrollments:
            if row.kind not in paths:
                continue
            # An invitation or signup link is issued long before the account exists; its issue time is no substitute.
            immediate = row.kind in {"managed_create", "external"}
            record = {"path": paths[row.kind], "at": row.accepted_at or (row.created_at if immediate else None)}
            markers[row.token_hash] = record
            if row.user_id:
                records[row.user_id] = record
        requests = await session.execute(
            select(SignupRequest.user_id, SignupRequest.account_marker, SignupRequest.reviewed_at).where(
                SignupRequest.account_marker.is_not(None)
            )
        )
        for row in requests:
            # The account is created by the approval that stamps reviewed_at.
            record = {"path": "oidc", "at": row.reviewed_at}
            markers[row.account_marker] = record
            if row.user_id:
                records[row.user_id] = record
        linked = set((await session.execute(select(NativeMappingRule.user_id))).scalars())
        linked.update(
            uid for uid in (await session.execute(select(AccountIdentityTransfer.target_user_id))).scalars() if uid
        )
        observed = {
            row.user_id: {
                "baseline": bool(row.baseline),
                "first_observed_at": _utc(row.first_observed_at),
                "absent_at": _utc(row.absent_at) if row.absent_at else None,
            }
            for row in await session.execute(
                select(
                    IdentityUserObservation.user_id,
                    IdentityUserObservation.baseline,
                    IdentityUserObservation.first_observed_at,
                    IdentityUserObservation.absent_at,
                )
            )
        }
    return {"records": records, "markers": markers, "linked_later": linked, "observed": observed}
