"""Second-factor policy, enrolment state, replay protection and attempt budget.

When ``totp_enabled`` is on, unenrolled users follow the stored enforcement scope.
Enrolled users always use their factor for interactive login.

An active secret lives only in the Keystone ``totp`` credential of the user: callers read
it there and pass it in. SQL keeps a sealed copy only while an enrolment is pending.
Every uncertainty (SQL, Redis or the live administrator check unavailable) refuses.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.models.second_factor_policy import SecondFactorPolicy, SecondFactorScope
from app.models.totp import UserTotpFactor
from app.services import domain_auth as svc
from app.services import totp

SCOPE_RANK = {"none": 0, "admins": 1, "all": 2}

Requirement = Literal["not_required", "required", "must_enrol"]

# Non-interactive ways to authenticate; nobody is present to type a code. Any method
# that is not listed here is treated as a person signing in.
EXEMPT_METHODS = frozenset({"application_credential", "trust", "service", "automation"})

# One budget per user, shared by every login method, code kind and pending enrolment:
# a fresh login must not buy more guesses. Successful codes count too.
ATTEMPT_LIMIT = 15
ATTEMPT_WINDOW_SECONDS = 3600
_ATTEMPTS_PREFIX = "afterglow:second_factor:attempts:"

PENDING_TTL = timedelta(minutes=15)
_SECRET_DOMAIN = b"totp_pending_secret"


class SecondFactorLimited(svc.DomainAuthError):
    status_code = 429
    code = "second_factor_limited"


def _denied() -> svc.DomainAuthDenied:
    # One answer for wrong, replayed, spent and unknown codes.
    return svc.DomainAuthDenied("The code is incorrect or was already used", code="second_factor_invalid")


def _unavailable() -> svc.DomainAuthUnavailable:
    return svc.DomainAuthUnavailable("The second factor is unavailable", code="second_factor_unavailable")


@asynccontextmanager
async def _storage():
    try:
        async with svc._factory()() as session:
            yield session
            await session.commit()
    except SQLAlchemyError as exc:
        svc._storage_failure(exc)
        raise _unavailable() from None
    except svc.DomainAuthUnavailable:
        raise _unavailable() from None


async def _load(session, user_id: str, state: str, *, for_update: bool = False) -> UserTotpFactor | None:
    query = select(UserTotpFactor).where(UserTotpFactor.user_id == user_id, UserTotpFactor.state == state)
    if for_update:
        query = query.with_for_update()
    return (await session.execute(query)).scalar_one_or_none()


# ── policy ──────────────────────────────────────────────────────────────────


async def _is_service_account(user_id: str) -> bool:
    from app.services import backup_system_account, keystone

    if user_id == await asyncio.to_thread(keystone.service_user_id):
        return True
    return user_id == await backup_system_account.managed_user_id()


async def policy_state(session) -> tuple[SecondFactorScope, int]:
    row = await session.get(SecondFactorPolicy, 1)
    if row is None:
        return "none", 0
    if row.scope not in SCOPE_RANK or row.revision < 1:
        raise _unavailable()
    return row.scope, row.revision


async def _scope_applies(scope: SecondFactorScope, user_id: str) -> bool:
    from app.services import keystone

    if scope != "admins":
        return scope == "all"
    try:
        return await asyncio.to_thread(keystone._is_system_admin, user_id) is True
    except Exception:
        raise _unavailable() from None


async def policy_requires(user_id: str, *, session) -> bool:
    """Whether the enrolment policy forces this account to keep a factor."""
    scope, _ = await policy_state(session)
    if scope == "none":
        return False
    try:
        exempt = await _is_service_account(user_id)
    except Exception:
        raise _unavailable() from None
    return not exempt and await _scope_applies(scope, user_id)


async def requirement(user_id: str, method: str) -> Requirement:
    """Decide what a new interactive login needs; pending enrolment proves nothing."""
    if svc.get_settings().totp_enabled is not True or method in EXEMPT_METHODS:
        return "not_required"
    try:
        if await _is_service_account(user_id):
            return "not_required"
    except Exception:
        raise _unavailable() from None
    async with _storage() as session:
        if await _load(session, user_id, "active") is not None:
            return "required"
        scope, _ = await policy_state(session)
    return "must_enrol" if await _scope_applies(scope, user_id) else "not_required"


# ── attempt budget ──────────────────────────────────────────────────────────


async def spend_attempt(user_id: str) -> None:
    """Count one guess atomically, before any comparison; no Redis means no guess."""
    key = _ATTEMPTS_PREFIX + svc._digest(user_id)
    try:
        redis = await svc._redis()
        # Creating the counter together with its expiry leaves no window for a counter
        # without one, which would lock the person out for good.
        async with redis.pipeline(transaction=True) as pipe:
            pipe.set(key, 0, ex=ATTEMPT_WINDOW_SECONDS, nx=True)
            pipe.incr(key)
            used = int((await pipe.execute())[1])
    except Exception:
        raise svc.DomainAuthUnavailable(
            "Second-factor verification is unavailable", code="second_factor_unavailable"
        ) from None
    if used > ATTEMPT_LIMIT:
        raise SecondFactorLimited("Too many codes were tried; wait before trying again")


# ── verification of an active factor ────────────────────────────────────────


async def verify_code(user_id: str, secret: str, code: object) -> None:
    """Accept a TOTP code once. ``secret`` is the blob of the user's Keystone credential."""
    await spend_attempt(user_id)
    async with _storage() as session:
        factor = await _load(session, user_id, "active")
        if factor is None:
            raise _denied()
        try:
            step = totp.match_step(secret, code, last_step=factor.last_step)
        except ValueError:
            raise svc.DomainAuthUnavailable(
                "The second factor cannot be read", code="second_factor_unavailable"
            ) from None
        if step is None:
            raise _denied()
        # Of concurrent presentations only the one that moves last_step forward wins.
        claimed = await session.execute(
            update(UserTotpFactor)
            .where(
                UserTotpFactor.user_id == user_id,
                UserTotpFactor.factor_id == factor.factor_id,
                UserTotpFactor.state == "active",
                or_(UserTotpFactor.last_step.is_(None), UserTotpFactor.last_step < step),
            )
            .values(last_step=step)
            .execution_options(synchronize_session=False)
        )
        if claimed.rowcount != 1:
            raise _denied()


async def redeem_recovery_code(user_id: str, code: object) -> int:
    """Spend one recovery code in place of a TOTP code; returns how many are left."""
    await spend_attempt(user_id)
    async with _storage() as session:
        factor = await _load(session, user_id, "active")
        hashes = list(factor.recovery_code_hashes or []) if factor is not None else []
        index = totp.match_recovery_code(user_id, code, hashes)
        if factor is None or index is None:
            raise _denied()
        del hashes[index]
        # Compare-and-swap: a concurrent use of the same list makes this one fail.
        spent = await session.execute(
            update(UserTotpFactor)
            .where(
                UserTotpFactor.user_id == user_id,
                UserTotpFactor.factor_id == factor.factor_id,
                UserTotpFactor.state == "active",
                UserTotpFactor.revision == factor.revision,
            )
            .values(recovery_code_hashes=hashes, revision=factor.revision + 1)
            .execution_options(synchronize_session=False)
        )
        if spent.rowcount != 1:
            raise _denied()
    return len(hashes)


# ── enrolment ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ConfirmedFactor:
    """A pending secret whose first code was proven; it is not active yet."""

    factor_id: str
    step: int
    secret: str = field(repr=False)


def _seal_aad(user_id: str, factor_id: str) -> bytes:
    return f"{user_id}:{factor_id}".encode()


def _seal(user_id: str, factor_id: str, secret: str) -> str:
    """Encrypt for exactly one enrolment; a copy to another user or row cannot be opened."""
    nonce = os.urandom(12)
    sealed = AESGCM(svc.derive_encryption_subkey(_SECRET_DOMAIN)).encrypt(
        nonce, secret.encode(), _seal_aad(user_id, factor_id)
    )
    return base64.urlsafe_b64encode(nonce + sealed).decode()


def _unseal(factor: UserTotpFactor | None) -> str:
    gone = svc.DomainAuthConflict("The setup has expired; start again", code="second_factor_setup_expired")
    if factor is None or not factor.sealed_secret:
        raise gone
    created = factor.created_at if factor.created_at.tzinfo is not None else factor.created_at.replace(tzinfo=UTC)
    if created + PENDING_TTL <= datetime.now(UTC):
        raise gone
    try:
        raw = base64.urlsafe_b64decode(factor.sealed_secret)
        return (
            AESGCM(svc.derive_encryption_subkey(_SECRET_DOMAIN))
            .decrypt(raw[:12], raw[12:], _seal_aad(factor.user_id, factor.factor_id))
            .decode()
        )
    except (ValueError, InvalidTag, binascii.Error):
        raise gone from None


async def begin_enrolment(user_id: str) -> str:
    """Start or restart setup and return the new secret; an active factor is never replaced."""
    factor_id, secret = str(uuid4()), totp.generate_secret()
    values = {
        "factor_id": factor_id,
        "sealed_secret": _seal(user_id, factor_id, secret),
        "created_at": datetime.now(UTC),
    }
    async with _storage() as session:
        restarted = await session.execute(
            update(UserTotpFactor)
            .where(UserTotpFactor.user_id == user_id, UserTotpFactor.state == "pending")
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        if restarted.rowcount != 1:
            session.add(UserTotpFactor(user_id=user_id, state="pending", revision=0, **values))
            try:
                await session.flush()
            except IntegrityError:
                raise svc.DomainAuthConflict(
                    "A second factor is already set up", code="second_factor_already_active"
                ) from None
    return secret


async def confirm_enrolment(user_id: str, code: object) -> ConfirmedFactor:
    """Prove that the authenticator holds the pending secret. Changes nothing yet."""
    await spend_attempt(user_id)
    async with _storage() as session:
        factor = await _load(session, user_id, "pending")
        secret = _unseal(factor)
        step = totp.match_step(secret, code)
        if step is None:
            raise _denied()
        return ConfirmedFactor(factor_id=factor.factor_id, step=step, secret=secret)


async def activate(user_id: str, confirmed: ConfirmedFactor, credential_id: str) -> list[str]:
    """Record the Keystone credential, erase the sealed secret and return new recovery codes.

    The confirming code counts as used. The plaintext recovery codes exist only in
    this return value.
    """
    if not credential_id:
        raise ValueError("An active factor needs its Keystone credential")
    codes = totp.generate_recovery_codes()
    async with _storage() as session:
        activated = await session.execute(
            update(UserTotpFactor)
            .where(
                UserTotpFactor.user_id == user_id,
                UserTotpFactor.factor_id == confirmed.factor_id,
                UserTotpFactor.state == "pending",
            )
            .values(
                state="active",
                credential_id=credential_id,
                sealed_secret=None,
                last_step=confirmed.step,
                recovery_code_hashes=[totp.hash_recovery_code(user_id, code) for code in codes],
                activated_at=datetime.now(UTC),
            )
            .execution_options(synchronize_session=False)
        )
        if activated.rowcount != 1:
            raise svc.DomainAuthConflict("The setup has expired; start again", code="second_factor_setup_expired")
    return codes
