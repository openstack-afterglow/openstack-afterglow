"""Administrator-approved signup for pinned native OIDC providers.

A verified provider identity without an Accounts user never reaches Keystone
federation. It receives a browser-bound signup ticket, proves the mailbox with a
one-time code, and submits a sign-in secret. Submission stages a disabled
Keystone account that has no role and no project; Keystone keeps the only hash of
the secret, which is never written to SQL, Redis or logs. A system administrator
then approves (Personal project, exact mapping rule, enable) or rejects (delete
only that never-enabled account). Every step holds the identity graph lease.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import html
import json
import logging
import os
import re
import secrets
from datetime import UTC, datetime
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.models.enrollment_policy import NativeMappingRule, SignupRequest
from app.services import domain_auth as svc

logger = logging.getLogger(__name__)

SIGNUP_TTL_SECONDS = 900
CODE_TTL_SECONDS = 600
CODE_ATTEMPTS = 5
CODE_SENDS = 3
RESEND_COOLDOWN_SECONDS = 60
SECRET_MIN_LENGTH = 12
SECRET_MAX_LENGTH = 1024
_PREFIX = "afterglow:domain_auth:signup:"
_USERNAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,254}")
_STAGED = frozenset({"created", "approving"})


class SignupLimited(svc.DomainAuthError):
    status_code = 429
    code = "signup_code_limited"


def _field(value, name, default=None):
    from app.services.identity_roles import _field as field

    return field(value, name, default)


def _key(kind: str, digest: str) -> str:
    return f"{_PREFIX}{kind}:{digest}"


def _storage_error():
    return svc.DomainAuthUnavailable("Signup storage is unavailable")


async def _policy_allows(email: str, *, session=None) -> None:
    """Administrator allow-list, checked server-side at every stage."""
    from app.services import enrollment_policy

    try:
        if session is not None:
            policy = await enrollment_policy.read_policy(session=session)
        else:
            async with svc._factory()() as owned:
                policy = await enrollment_policy.read_policy(session=owned)
    except HTTPException:
        raise svc.DomainAuthUnavailable("Signup policy is unavailable") from None
    if not enrollment_policy.signup_email_allowed(policy, email):
        raise svc.DomainAuthDenied("This email address may not request an account", code="signup_email_not_allowed")


def _identity_hash(issuer: str, subject: str) -> str:
    from app.services import enrollment_policy

    return enrollment_policy._hash(["oidc", issuer, subject])


def _binding_hash(email: str, issuer: str, subject: str, domain_id: str, provider_id: str) -> str:
    from app.services import enrollment_policy

    return enrollment_policy._hash(["oidc", email, issuer, subject, domain_id, provider_id])


# ── ticket ──────────────────────────────────────────────────────────────────


async def offer(row, identity, browser_binding: str, mode) -> svc.AccountSignupRequired:
    """Issue the signup ticket; the e-mail and username are fixed to the provider's."""
    if not isinstance(identity.username, str) or _USERNAME.fullmatch(identity.username) is None:
        raise svc.DomainAuthConflict("The provider username cannot name an account", code="signup_username_invalid")
    await _policy_allows(identity.email)
    ticket = secrets.token_urlsafe(32)
    digest = svc._digest(ticket)
    nonce = os.urandom(12)
    record = {
        "browser": svc._digest(browser_binding),
        "domain_id": row.domain_id,
        "provider_id": row.id,
        "revision": int(row.revision),
        "email": identity.email,
        "claim_email": identity.claim_email,
        "issuer": identity.issuer,
        "subject": identity.subject,
        "username": identity.username,
        "native": mode.sha256,
    }
    sealed = AESGCM(svc.derive_encryption_subkey(b"domain_idp_signup_ticket")).encrypt(
        nonce, json.dumps(record).encode(), digest.encode()
    )
    try:
        stored = await (await svc._redis()).set(
            _key("t", digest), base64.urlsafe_b64encode(nonce + sealed).decode(), ex=SIGNUP_TTL_SECONDS, nx=True
        )
    except Exception:
        raise _storage_error() from None
    if not stored:
        raise _storage_error()
    return svc.AccountSignupRequired(
        ticket, row.domain_id, identity, provider_name=row.name, expires_in=SIGNUP_TTL_SECONDS
    )


async def _ticket(ticket: object, browser_binding: str) -> tuple[str, dict]:
    """Read (never consume) a ticket bound to this browser's state cookie."""
    invalid = svc.DomainAuthUnauthenticated("Signup request is invalid or expired", code="invalid_signup_ticket")
    if not isinstance(ticket, str) or not 16 <= len(ticket) <= 256 or not browser_binding:
        raise invalid
    digest = svc._digest(ticket)
    try:
        raw = await (await svc._redis()).get(_key("t", digest))
    except Exception:
        raise _storage_error() from None
    if not raw:
        raise invalid
    try:
        sealed = base64.urlsafe_b64decode(raw)
        record = json.loads(
            AESGCM(svc.derive_encryption_subkey(b"domain_idp_signup_ticket")).decrypt(
                sealed[:12], sealed[12:], digest.encode()
            )
        )
    except (ValueError, TypeError, InvalidTag, binascii.Error):
        raise invalid from None
    if not isinstance(record, dict) or not hmac.compare_digest(record.get("browser", ""), svc._digest(browser_binding)):
        raise invalid
    return digest, record


async def _forget(digest: str) -> None:
    try:
        await (await svc._redis()).delete(*(_key(kind, digest) for kind in ("t", "c", "a", "s", "v")))
    except Exception:
        # Every key expires on its own; the staged account is already durable.
        logger.warning("signup ticket cleanup failed")


async def _provider(record: dict):
    """The ticket stays bound to the exact enabled domain, provider and revision."""
    domain = await svc.resolve_enabled_domain(record["domain_id"])
    row = await svc._current_provider(domain["id"], record["provider_id"], record["revision"])
    if row.kind != "oidc" or not row.id.startswith(svc._CONFIG_PROVIDER_PREFIX):
        raise svc.DomainAuthDenied("Provider cannot authorize signup", code="provider_disabled")
    svc.enforce_email(await svc.get_policy(domain["id"]), record["email"])
    await _policy_allows(record["email"])
    return domain, row


# ── mailbox proof ───────────────────────────────────────────────────────────


def _code_hash(digest: str, code: str) -> str:
    key = svc.derive_encryption_subkey(b"domain_idp_signup_code")
    return hmac.new(key, f"{digest}:{code}".encode(), hashlib.sha256).hexdigest()


async def send_code(ticket: str, browser_binding: str) -> dict:
    """Mail a short-lived one-time code to the provider's address; only its keyed hash is kept."""
    from app.services import email_service, mail_settings

    digest, record = await _ticket(ticket, browser_binding)
    await _provider(record)
    try:
        redis = await svc._redis()
        if await redis.get(_key("v", digest)):
            return {"sent": False, "verified": True, "expires_in": 0, "resends_remaining": 0}
        try:
            ready = await mail_settings.smtp_ready(base_settings=svc.get_settings())
        except HTTPException:
            ready = False
        if not ready:
            raise svc.DomainAuthUnavailable("Mail delivery is not configured", code="smtp_not_configured")
        address = _PREFIX + "addr:" + svc._digest(record["email"].casefold())
        if not await redis.set(address, "1", nx=True, ex=RESEND_COOLDOWN_SECONDS):
            raise SignupLimited("A code was sent recently; wait before asking again", code="signup_code_cooldown")
        sends = int(await redis.incr(_key("s", digest)))
        if sends == 1:
            await redis.expire(_key("s", digest), SIGNUP_TTL_SECONDS)
        if sends > CODE_SENDS:
            raise SignupLimited("No more codes can be sent for this request", code="signup_code_resend_limit")
        code = f"{secrets.randbelow(10**6):06d}"
        minutes = CODE_TTL_SECONDS // 60
        delivered = await email_service.send_email(
            record["email"],
            "Your Afterglow verification code",
            f"<p>Your verification code is <strong>{html.escape(code)}</strong>.</p>"
            f"<p>It expires in {minutes} minutes. Ignore this message if you did not request an account.</p>",
            f"Your verification code is {code}\n"
            f"It expires in {minutes} minutes. Ignore this message if you did not request an account.",
        )
        if not delivered:
            await redis.delete(address)
            raise svc.DomainAuthUnavailable("The code could not be delivered", code="signup_code_delivery_failed")
        # Delivery finishes before the proof becomes redeemable.
        await redis.set(_key("c", digest), _code_hash(digest, code), ex=CODE_TTL_SECONDS)
    except svc.DomainAuthError:
        raise
    except Exception:
        raise _storage_error() from None
    return {
        "sent": True,
        "verified": False,
        "expires_in": CODE_TTL_SECONDS,
        "resends_remaining": max(0, CODE_SENDS - sends),
    }


async def verify_code(ticket: str, browser_binding: str, code: object) -> dict:
    """Confirm the mailbox; attempts are counted atomically before any comparison."""
    digest, _ = await _ticket(ticket, browser_binding)
    try:
        redis = await svc._redis()
        attempts = int(await redis.incr(_key("a", digest)))
        if attempts == 1:
            await redis.expire(_key("a", digest), SIGNUP_TTL_SECONDS)
        if attempts > CODE_ATTEMPTS:
            await redis.delete(_key("c", digest))
            raise SignupLimited("Too many incorrect codes; start again", code="signup_code_attempts_exceeded")
        stored = await redis.get(_key("c", digest))
        if not stored:
            raise svc.DomainAuthDenied("The code has expired; request a new one", code="signup_code_expired")
        supplied = code if isinstance(code, str) and re.fullmatch(r"[0-9]{6}", code) else ""
        if not supplied or not hmac.compare_digest(str(stored), _code_hash(digest, supplied)):
            raise svc.DomainAuthDenied("The code is incorrect", code="signup_code_invalid")
        # One use: a confirmed code can never be presented again.
        await redis.delete(_key("c", digest))
        remaining = await redis.ttl(_key("t", digest))
        await redis.set(_key("v", digest), "1", ex=remaining if isinstance(remaining, int) and remaining > 0 else 1)
    except svc.DomainAuthError:
        raise
    except Exception:
        raise _storage_error() from None
    return {"verified": True}


# ── staged account ──────────────────────────────────────────────────────────


async def _request(session, issuer: str, subject: str):
    return (
        await session.execute(
            select(SignupRequest)
            .where(SignupRequest.identity_hash == _identity_hash(issuer, subject))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


def _conflict(code: str = "signup_account_changed"):
    return HTTPException(409, code)


async def _staged_user(row, account_domain_id: str, ks, *, approving: bool = False, missing_ok: bool = False):
    """Re-read the account this request created and prove nobody else has touched it."""
    from app.services import account_identity, backup_system_account, domain_iam
    from app.services.project_service import _provider_call

    user = await domain_iam._native_user(ks, row.user_id) if row.user_id else None
    if user is None:
        if missing_ok:
            return None
        raise _conflict()
    uid = row.user_id
    await backup_system_account.assert_not_system_account(uid, conn=ks)
    bindings = account_identity._bindings(user)
    if (
        _field(user, "domain_id") != account_domain_id
        or _field(user, "name") != row.username
        or domain_iam._email_key(_field(user, "email", "")) != row.email
        or not row.account_marker
        or _field(user, "afterglow_enrollment_id") != row.account_marker
        or _field(user, "afterglow_local_password") is not True
        or _field(user, "afterglow_service_identity")
        or _field(user, "afterglow_identity_kind") == "service"
        or len(bindings) != 1
        or _identity_hash(str(bindings[0].get("issuer")), str(bindings[0].get("subject"))) != row.identity_hash
        or _field(user, "federated")
        or (_field(user, "enabled") is not False and not (approving and _field(user, "enabled") is True))
    ):
        raise _conflict()
    if await _provider_call(lambda: list(ks.groups.list(user=uid))):
        raise _conflict()
    for assignment in await _provider_call(lambda: list(ks.role_assignments.list(user=uid))):
        scope = _field(assignment, "scope", {}) or {}
        project_id = _field(_field(scope, "project", {}) or {}, "id")
        if not approving or not project_id:
            raise _conflict()
        project = await _provider_call(ks.projects.get, project_id)
        if _field(project, "afterglow_personal_user_id") != uid:
            raise _conflict()
    return user


async def _adopt_created(row, account_domain_id: str, ks, session, lease) -> bool:
    """Settle an interrupted submit by the exact creation marker; absence proves nothing."""
    from app.services import account_identity
    from app.services.project_service import _provider_call

    if row.account_state != "creating" or not row.account_marker:
        return row.account_state in _STAGED
    users = await _provider_call(account_identity._account_users, ks, account_domain_id)
    owned = [user for user in users if _field(user, "afterglow_enrollment_id") == row.account_marker]
    if len(owned) != 1:
        if owned:
            raise _conflict()
        return False
    row.user_id = _field(owned[0], "id")
    await _staged_user(row, account_domain_id, ks)
    row.account_state = "created"
    await lease.assert_owned()
    await session.commit()
    return True


async def require_no_open_request(row, identity, *, ks, lease) -> None:
    """Tell a person who already asked what the administrator decided."""
    from app.services import account_spaces, domain_iam, native_oidc
    from app.services.project_service import _provider_call

    try:
        async with svc._factory()() as session:
            request = await _request(session, identity.issuer, identity.subject)
            if request is None:
                return
            if request.status == "rejected":
                # An administrator's refusal of this identity stands, whichever flow recorded it.
                raise svc.DomainAuthDenied("The account request was rejected", code="signup_approval_rejected")
            if request.account_state is None:
                return
            account = _field(await _provider_call(account_spaces.shared_domain, "account", ks=ks), "id")
            if request.status == "pending":
                if await _adopt_created(request, account, ks, session, lease):
                    raise svc.DomainAuthDenied(
                        "The account request is waiting for an administrator", code="signup_approval_pending"
                    )
                return
            if request.account_state == "active" and await domain_iam._native_user(ks, request.user_id) is None:
                # The approved account was deleted: retire its rule so the person can ask again.
                descriptor = await asyncio.to_thread(svc._require_native_mapping, ks, row)
                if descriptor is not None:
                    await native_oidc.unlink_account(
                        descriptor, request_id=request.id, ks=ks, lease=lease, session=session
                    )
                request.account_state = "deleted"
                await lease.assert_owned()
                await session.commit()
    except HTTPException as exc:
        raise _domain_error(exc) from None
    except SQLAlchemyError:
        # Includes a schema without migration 122: refuse instead of guessing.
        raise _storage_error() from None


def _domain_error(exc: HTTPException) -> svc.DomainAuthError:
    detail = exc.detail if isinstance(exc.detail, str) else "signup_unavailable"
    if exc.status_code == 409:
        return svc.DomainAuthConflict("The account request changed; start again", code="account_changed")
    if exc.status_code == 403:
        return svc.DomainAuthDenied("The account request is not allowed", code=detail)
    return svc.DomainAuthUnavailable("Signup is unavailable")


async def submit(ticket: str, browser_binding: str, secret: object, confirmation: object) -> dict:
    """Stage the disabled account and its review request; never signs the person in."""
    from app.services.identity_roles import _to_completion

    if (
        not isinstance(secret, str)
        or not SECRET_MIN_LENGTH <= len(secret) <= SECRET_MAX_LENGTH
        or any(ord(char) < 32 or ord(char) == 127 for char in secret)
    ):
        raise svc.DomainAuthInvalid(
            f"Use {SECRET_MIN_LENGTH} to {SECRET_MAX_LENGTH} characters", code="signup_password_invalid"
        )
    if not isinstance(confirmation, str) or not hmac.compare_digest(secret.encode(), confirmation.encode()):
        raise svc.DomainAuthInvalid("The confirmation does not match", code="signup_password_mismatch")
    try:
        return await _to_completion(asyncio.ensure_future(_submit(ticket, browser_binding, secret)))
    except HTTPException as exc:
        raise _domain_error(exc) from None
    except SQLAlchemyError:
        raise _storage_error() from None


async def _submit(ticket: str, browser_binding: str, secret: str) -> dict:
    from app.models.domain_iam import DomainEnrollment
    from app.services import backup_system_account, domain_iam, identity_roles, native_oidc

    digest, record = await _ticket(ticket, browser_binding)
    try:
        verified = await (await svc._redis()).get(_key("v", digest))
    except Exception:
        raise _storage_error() from None
    if not verified:
        raise svc.DomainAuthDenied("Confirm the emailed code first", code="signup_email_unverified")
    _, row = await _provider(record)
    # Only the ticket supplies the identity; nothing here is read from the client.
    identity = svc.VerifiedIdentity(
        record["email"],
        "",
        record["issuer"],
        record["subject"],
        username=record["username"],
        claim_email=record.get("claim_email", ""),
    )
    email = svc.normalize_email(identity.email).casefold()
    pending = {"status": "pending", "email": email, "username": identity.username}
    async with domain_iam._iam_write() as (lease, ks, _catalog):
        row = await svc._current_provider(row.domain_id, row.id, int(row.revision))
        mode = await asyncio.to_thread(svc._require_native_mapping, ks, row)
        if mode is None or mode.sha256 != record.get("native"):
            raise svc.DomainAuthConflict("Native mapping changed; start login again", code="account_changed")
        await native_oidc.reconcile(mode, ks=ks, lease=lease)
        async with svc._factory()() as session:
            await _policy_allows(identity.email, session=session)
            request = await _request(session, identity.issuer, identity.subject)
            if request is not None and request.status == "rejected":
                raise svc.DomainAuthDenied("The account request was rejected", code="signup_approval_rejected")
            if request is not None and request.account_state is not None:
                if request.status == "pending" and await _adopt_created(
                    request, mode.account_domain_id, ks, session, lease
                ):
                    # Submitting twice changes nothing: the first staged account stands.
                    await _forget(digest)
                    return pending
                if request.status != "pending" and request.account_state != "deleted":
                    raise svc.DomainAuthConflict("An account already exists; sign in", code="account_changed")
            if await asyncio.to_thread(native_oidc.account_exists, identity, ks=ks, descriptor=mode):
                raise svc.DomainAuthConflict("An account already exists; sign in", code="account_changed")
            await backup_system_account.assert_login_allowed(
                username=identity.username, domain_id=mode.account_domain_id
            )
            if identity.username == svc.get_settings().os_username:
                raise svc.DomainAuthConflict("The provider username is reserved", code="signup_username_invalid")
            unresolved = (
                await session.execute(
                    select(DomainEnrollment.email, DomainEnrollment.account_name).where(
                        DomainEnrollment.new_user.is_(True),
                        DomainEnrollment.status.in_(domain_iam.RECOVERY_STATES),
                    )
                )
            ).all()
            identifiers = {email, domain_iam._account_name_key(identity.username)}
            if any(
                identifiers & {domain_iam._email_key(other), domain_iam._account_name_key(name)}
                for other, name in unresolved
            ):
                raise svc.DomainAuthConflict("Another enrollment must be settled first", code="account_changed")
            # A retry after an unknown outcome keeps its marker, so a create that lands late is
            # adopted as this request's account instead of colliding with a second attempt.
            retrying = request is not None and request.status == "pending" and request.account_state == "creating"
            marker = request.account_marker if retrying and request.account_marker else secrets.token_hex(32)
            values = {
                "source": "oidc",
                "binding_hash": _binding_hash(email, identity.issuer, identity.subject, row.domain_id, row.id),
                "email": email,
                "domain_id": row.domain_id,
                "provider_id": row.id,
                "status": "pending",
                "created_at": datetime.now(UTC),
                "reviewed_at": None,
                "reviewed_by_user_id": None,
                "consumed_at": None,
                "consumed_by_user_id": None,
                "username": identity.username,
                "claim_email": identity.claim_email or None,
                "user_id": None,
                "account_marker": marker,
                "account_state": "creating",
                "mailbox_verified_at": datetime.now(UTC),
            }
            if request is None:
                request = SignupRequest(
                    id=str(uuid4()),
                    identity_hash=_identity_hash(identity.issuer, identity.subject),
                    **values,
                )
                session.add(request)
            else:
                for name, value in values.items():
                    setattr(request, name, value)
            # The intent is durable before the native write; a crash leaves an exact marker.
            await lease.assert_owned()
            await session.commit()
            try:
                created = await identity_roles._write(
                    lease,
                    ks.users.create,
                    name=identity.username,
                    domain=mode.account_domain_id,
                    email=identity.email,
                    password=secret,
                    enabled=False,
                    afterglow_enrollment_id=marker,
                    afterglow_local_password=True,
                    afterglow_external_identities=[{"issuer": identity.issuer, "subject": identity.subject}],
                )
            except HTTPException:
                # Unknown outcome: the request stays "creating" and is settled by its marker.
                raise svc.DomainAuthUnavailable(
                    "The account request could not be completed; try again", code="signup_account_outcome_unknown"
                ) from None
            request.user_id = _field(created, "id")
            try:
                await _staged_user(request, mode.account_domain_id, ks)
            except HTTPException:
                raise svc.DomainAuthUnavailable(
                    "The account request could not be verified", code="signup_account_outcome_unknown"
                ) from None
            request.account_state = "created"
            await lease.assert_owned()
            await session.commit()
            logger.info("oidc signup request %s staged a disabled account", request.id)
    await _forget(digest)
    return pending


# ── administrator review ────────────────────────────────────────────────────


async def review(conn, row, decision: str, *, session, lease, actor) -> dict:
    """Approve or reject under the reviewer's graph lease and locked request row."""
    from app.services import account_spaces, enrollment_policy, identity_roles, keystone
    from app.services.project_service import _provider_call

    done = "consumed" if decision == "approved" else "rejected"
    if row.status == done:
        return enrollment_policy.request_dto(row)
    if row.status != "pending":
        raise HTTPException(409, "signup_request_already_reviewed")
    ks = await _provider_call(keystone._get_admin_ks_client)
    account = _field(await _provider_call(account_spaces.shared_domain, "account", ks=ks), "id")
    await _adopt_created(row, account, ks, session, lease)
    if decision == "approved":
        catalog = await asyncio.to_thread(identity_roles.load_catalog, conn)
        return await _approve(row, account, session=session, mutation=(lease, ks, catalog), actor=actor)
    return await _reject(row, account, session=session, lease=lease, ks=ks, actor=actor)


async def _approve(row, account_domain_id: str, *, session, mutation, actor) -> dict:
    from app.services import (
        account_spaces,
        domain_scope,
        email_service,
        enrollment_policy,
        identity_roles,
        native_oidc,
        project_service,
    )

    lease, ks, _catalog = mutation
    if row.account_state not in _STAGED:
        raise HTTPException(409, "signup_account_not_ready")
    if not enrollment_policy.signup_email_allowed(await enrollment_policy.read_policy(session=session), row.email):
        raise HTTPException(409, "signup_email_not_allowed")
    try:
        provider = await svc._load_provider(row.domain_id, row.provider_id, cached_discovery=True)
        if provider is None or not svc._configured(provider):
            raise HTTPException(409, "signup_provider_unavailable")
        svc.enforce_email(await svc.get_policy(row.domain_id), row.email)
        mode = await asyncio.to_thread(svc._require_native_mapping, ks, provider)
        if mode is None or mode.account_domain_id != account_domain_id:
            raise HTTPException(409, "signup_provider_unavailable")
        await native_oidc.reconcile(mode, ks=ks, lease=lease, session=session)
    except svc.DomainAuthError as exc:
        raise HTTPException(409 if exc.status_code < 500 else 503, exc.code) from None
    user = await _staged_user(row, account_domain_id, ks, approving=row.account_state == "approving")
    row.account_state = "approving"
    await lease.assert_owned()
    await session.commit()
    project = await account_spaces.provision_signup_primary(user, session, mutation)
    try:
        await native_oidc.link_account(
            mode,
            email=row.email,
            claim_email=row.claim_email,
            username=row.username,
            user_id=row.user_id,
            request_id=row.id,
            ks=ks,
            lease=lease,
            session=session,
        )
    except svc.DomainAuthError as exc:
        raise HTTPException(503, exc.code) from None
    await identity_roles._write(lease, ks.users.update, row.user_id, enabled=True)
    from app.services import domain_iam

    checked = await domain_iam._native_user(ks, row.user_id)
    if checked is None or _field(checked, "enabled") is not True:
        raise HTTPException(503, "signup_account_activation_unverified")
    now = datetime.now(UTC)
    row.status, row.account_state = "consumed", "active"
    row.reviewed_at, row.reviewed_by_user_id = now, actor["user_id"]
    row.consumed_at, row.consumed_by_user_id = now, row.user_id
    await lease.assert_owned()
    await session.commit()
    await session.refresh(row)
    await project_service.invalidate_project_lists(row.user_id, project["domain_id"])
    await domain_scope.invalidate_authority()
    await enrollment_policy._audit(actor, "signup_request.approved", row.id)
    safe = enrollment_policy.request_dto(row)
    # The decision is committed: a failed notice is reported, never rolled back.
    link = svc.get_settings().frontend_base_url.rstrip("/") + "/login"
    notice = "Your account request was approved. You can now sign in."
    try:
        delivered = await email_service.send_email(
            row.email,
            "Your account request was approved",
            f'<p>{notice}</p><p><a href="{html.escape(link, quote=True)}">Sign in</a></p>',
            f"{notice}\n{link}",
        )
    except Exception:
        delivered = False
    if not delivered:
        await enrollment_policy._audit(actor, "signup_request.notify", row.id, status="failed")
    return {**safe, "notification": "sent" if delivered else "failed"}


async def _reject(row, account_domain_id: str, *, session, lease, ks, actor) -> dict:
    from app.models.account_spaces import PersonalProjectIntent
    from app.services import domain_iam, enrollment_policy, identity_roles

    if row.account_state == "approving":
        # Approval already started native work; finish it, then disable the account normally.
        raise HTTPException(409, "signup_approval_in_progress")
    if row.account_state == "created":
        user = await _staged_user(row, account_domain_id, ks, missing_ok=True)
        if user is not None:
            linked = (
                await session.execute(select(NativeMappingRule.id).where(NativeMappingRule.user_id == row.user_id))
            ).first()
            intent = (
                await session.execute(
                    select(PersonalProjectIntent.token_hash).where(PersonalProjectIntent.user_id == row.user_id)
                )
            ).first()
            if linked is not None or intent is not None:
                raise _conflict()
            # Only the never-enabled, grant-free account this request created is removed.
            await identity_roles._write(lease, ks.users.delete, row.user_id)
            if await domain_iam._native_user(ks, row.user_id) is not None:
                raise HTTPException(503, "signup_account_removal_unverified")
    row.status, row.account_state = "rejected", "removed"
    row.reviewed_at, row.reviewed_by_user_id = datetime.now(UTC), actor["user_id"]
    await lease.assert_owned()
    await session.commit()
    await session.refresh(row)
    await enrollment_policy._audit(actor, "signup_request.rejected", row.id)
    return enrollment_policy.request_dto(row)
