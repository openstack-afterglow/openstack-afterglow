"""The TOTP second factor in the password and provider login paths.

Nothing here runs unless ``[security].totp_enabled`` is on; callers ask ``enabled()``
first and then behave exactly as before.

Password login. The browser sends username, password and code in one request; there
is no ticket and the password is stored nowhere. Keystone decides whether the
password is right: with the user's rules it answers a password alone with a receipt
(``MissingAuthMethods``), which is the only place the need for a code is revealed.
Afterglow then checks the code itself (attempt budget, no replay, recovery codes) and
authenticates at Keystone with ``password`` + ``totp``, so Keystone enforces both.
The passcode sent to Keystone is computed from the secret: Keystone knows no recovery
codes and refuses the next time step that Afterglow accepts.

Provider login. After the callback proved the person, the native token is sealed in a
one-use, browser-bound ticket until the code arrives. A wrong code spends the ticket
and returns the next one; every other failure revokes the token.

A system administrator without a factor gets no session, only a ticket that works for
the two enrolment calls and nothing else. Codes, tickets, secrets and passwords never
enter a log line, an exception text or an activity record.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hmac
import json
import os
import secrets
import time
from dataclasses import asdict

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from keystoneauth1.exceptions import MissingAuthMethods

from app.services import domain_auth as svc
from app.services import second_factor, totp
from app.services import second_factor_enrolment as enrolment
from app.services.native_operation import NativeOperation

LOGIN_TICKET_TTL_SECONDS = 300
ENROLMENT_TICKET_TTL_SECONDS = svc.STATE_TTL_SECONDS
_KEY_PREFIX = "afterglow:second_factor:ticket:"
_SEAL_DOMAIN = b"second_factor_login_ticket"


class SecondFactorRequired(svc.DomainAuthUnauthenticated):
    """The first factor is proven; the login continues with a code."""

    code = "second_factor_required"

    def __init__(self, ticket: str | None = None, browser_binding: str | None = None):
        super().__init__("Enter the code of your authenticator app")
        self.payload = {"second_factor_ticket": ticket, "expires_in": LOGIN_TICKET_TTL_SECONDS} if ticket else {}
        # Renews the provider state cookie so that it outlives the ticket.
        self.browser_binding = browser_binding


class EnrolmentRequired(svc.DomainAuthDenied):
    """A system administrator has to set up a factor before any session exists."""

    code = "second_factor_enrolment_required"

    def __init__(self, ticket: str, browser_binding: str | None = None):
        super().__init__("Set up a second factor to continue")
        self.payload = {"enrolment_ticket": ticket, "expires_in": ENROLMENT_TICKET_TTL_SECONDS}
        # New for a password login, which has no provider state cookie to bind to.
        self.browser_binding = browser_binding


def enabled() -> bool:
    return getattr(svc.get_settings(), "totp_enabled", False) is True


def _invalid() -> svc.DomainAuthUnauthenticated:
    return svc.DomainAuthUnauthenticated(
        "This login step is invalid or expired; log in again", code="second_factor_ticket_invalid"
    )


def _unavailable() -> svc.DomainAuthUnavailable:
    return svc.DomainAuthUnavailable("The second factor is unavailable", code="second_factor_unavailable")


# ── tickets (same construction as the account link and entry tickets) ───────


def _key(kind: str, ticket: str) -> str:
    # One namespace per kind: a ticket shown to the wrong endpoint is not spent.
    return f"{_KEY_PREFIX}{kind}:{svc._digest(ticket)}"


async def _issue(kind: str, record: dict, browser_binding: str, ttl: int) -> str:
    if not isinstance(browser_binding, str) or not browser_binding or len(browser_binding) > 256:
        raise _invalid()
    ticket = secrets.token_urlsafe(32)
    nonce = os.urandom(12)
    body = json.dumps({**record, "kind": kind, "browser": svc._digest(browser_binding)}).encode()
    sealed = AESGCM(svc.derive_encryption_subkey(_SEAL_DOMAIN)).encrypt(nonce, body, svc._digest(ticket).encode())
    try:
        stored = await (await svc._redis()).set(
            _key(kind, ticket), base64.urlsafe_b64encode(nonce + sealed).decode(), ex=ttl, nx=True
        )
        if not stored:
            raise RuntimeError("ticket collision")
    except Exception:
        raise _unavailable() from None
    return ticket


async def _open(kind: str, ticket: object, browser_binding: object, *, consume: bool) -> dict:
    if not isinstance(ticket, str) or not 16 <= len(ticket) <= 256:
        raise _invalid()
    if not isinstance(browser_binding, str) or not browser_binding or len(browser_binding) > 256:
        raise _invalid()
    key = _key(kind, ticket)
    try:
        redis = await svc._redis()
        raw = await (redis.getdel(key) if consume else redis.get(key))
    except Exception:
        raise _unavailable() from None
    if not raw:
        raise _invalid()
    try:
        sealed = base64.urlsafe_b64decode(raw)
        record = json.loads(
            AESGCM(svc.derive_encryption_subkey(_SEAL_DOMAIN)).decrypt(
                sealed[:12], sealed[12:], svc._digest(ticket).encode()
            )
        )
    except (ValueError, TypeError, InvalidTag, binascii.Error):
        raise _invalid() from None
    if not isinstance(record, dict) or record.get("kind") != kind:
        raise _invalid()
    if not hmac.compare_digest(str(record.get("browser", "")), svc._digest(browser_binding)):
        if consume and kind == "login":
            # Another browser presented the ticket: the login it held is over.
            await svc._revoke_quietly(record["login"]["unscoped_token"])
        raise _invalid()
    return record


async def _enrolment_ticket(user_id: str, username: str, browser_binding: str) -> str:
    return await _issue(
        "enrol", {"user_id": user_id, "username": username}, browser_binding, ENROLMENT_TICKET_TTL_SECONDS
    )


# ── password login ──────────────────────────────────────────────────────────


def password_accepted(exc: BaseException) -> bool:
    """Keystone took the password and asks for another method (401 with a receipt)."""
    return isinstance(exc, MissingAuthMethods) and enabled()


async def reauthenticate(
    account: dict, password: str, code: str | None, *, operation: NativeOperation | None = None
) -> dict:
    """Get an unscoped proof for a sensitive change, not a new browser session."""
    from app.services import keystone

    run = operation.run if operation is not None else asyncio.to_thread
    kwargs = {"operation": operation} if operation is not None else {}
    try:
        data = await run(
            keystone.authenticate, account["name"], password, "", account["domain_id"], unscoped_only=True, **kwargs
        )
    except MissingAuthMethods as exc:
        if not password_accepted(exc):
            raise
        data = None
    else:
        if not enabled() or (data.get("user_id"), data.get("identity_domain_id")) != (
            account["id"],
            account["domain_id"],
        ):
            # Let the caller reject an unusable proof with its existing response and cleanup.
            return data
        if not isinstance(data.get("token"), str) or not data["token"]:
            raise _unavailable()

    async def finish(op):
        return await password_login(account, password, code, data, operation=op, allow_enrolment=False)

    try:
        if operation is not None:
            return await finish(operation)
        async with NativeOperation() as proof_operation:
            return await finish(proof_operation)
    except svc.DomainAuthError:
        raise
    except Exception:
        # After the first factor was accepted, a native failure is not a bad password.
        raise _unavailable() from None


async def password_login(
    account: dict, password: str, code: str | None, data: dict | None, *, operation, allow_enrolment: bool = True
) -> dict:
    """Finish a password login whose password Keystone accepted; returns the token data.

    ``data`` is what the password alone obtained, or None when Keystone asked for
    more. A token that the password alone obtained for someone who needs a factor is
    revoked and never returned.
    """
    user_id = account["id"]
    try:
        need = await second_factor.requirement(user_id, "password")
    except BaseException:
        if data is not None:
            await svc._revoke_quietly(data["token"])
        raise
    if need == "not_required" and data is not None:
        return data
    if data is not None:
        await svc._revoke_quietly(data["token"])
    if need == "must_enrol" and data is not None:
        if not allow_enrolment:
            raise svc.DomainAuthDenied("Set up a second factor to continue", code=EnrolmentRequired.code)
        binding = secrets.token_urlsafe(32)
        raise EnrolmentRequired(await _enrolment_ticket(user_id, account["name"], binding), binding)
    if need != "required":
        # Keystone requires methods that Afterglow did not set up for this account.
        raise _unavailable()
    await enrolment.ensure_enforced(user_id)
    # A token for the password alone means Keystone was not enforcing: look again.
    await enrolment.require_ready(fresh=data is not None)
    if not code:
        raise SecondFactorRequired()
    secret = await enrolment.verify_login(user_id, code)
    return await _keystone_login(account, password, secret, operation)


async def _keystone_login(account: dict, password: str, secret: str, operation) -> dict:
    from app.services import keystone

    step = totp.time_step()
    # Keystone takes its current and previous step; its clock may be behind this one.
    for candidate in (step, step - 1):
        try:
            data = await operation.run(
                keystone.authenticate,
                username=account["name"],
                password=password,
                project_name="",
                domain_name=account["domain_id"],
                operation=operation,
                unscoped_only=True,
                passcode=totp.code_at_step(secret, candidate),
            )
        except keystone.PasswordRejected:
            continue
        if data.get("user_id") != account["id"]:
            await svc._revoke_quietly(data["token"])
            break
        return data
    # The password was accepted a moment ago, so Keystone refused the factor itself.
    enrolment._ready_cache = None
    raise _unavailable()


# ── provider login ──────────────────────────────────────────────────────────


async def federated_gate(login: svc.FederatedLogin, browser_binding: str) -> None:
    """Return for a login that needs nothing more; otherwise raise the next step.

    The caller revokes the native token for every error except the two raised here.
    """
    if not enabled():
        return
    need = await second_factor.requirement(login.user_id, "federated")
    if need == "not_required":
        return
    if need == "must_enrol":
        ticket = await _enrolment_ticket(login.user_id, login.username, browser_binding)
        await svc._revoke_quietly(login.unscoped_token)
        raise EnrolmentRequired(ticket, browser_binding)
    await enrolment.ensure_enforced(login.user_id)
    await enrolment.require_ready()
    record = {"login": asdict(login), "expires": int(time.time()) + LOGIN_TICKET_TTL_SECONDS}
    raise SecondFactorRequired(
        await _issue("login", record, browser_binding, LOGIN_TICKET_TTL_SECONDS), browser_binding
    )


async def redeem_federated(ticket: object, browser_binding: object, code: object) -> svc.FederatedLogin:
    """Spend the ticket and the code; returns the login that may now get a session."""
    try:
        record = await _open("login", ticket, browser_binding, consume=True)
    except svc.DomainAuthError:
        enrolment.require_enabled()
        raise
    login = svc.FederatedLogin(**record["login"])
    try:
        # A ticket issued before the switch was turned off still owns a proof to revoke.
        enrolment.require_enabled()
        if await second_factor.requirement(login.user_id, "federated") != "required":
            raise _invalid()
        await enrolment.verify_login(login.user_id, code)
    except Exception as exc:
        remaining = int(record["expires"] - time.time())
        retry = isinstance(exc, svc.DomainAuthDenied) and exc.code == "second_factor_invalid" and remaining > 0
        if retry:
            try:
                exc.payload = {
                    "second_factor_ticket": await _issue("login", record, browser_binding, remaining),
                    "expires_in": remaining,
                }
            except svc.DomainAuthError:
                retry = False
        if not retry:
            await svc._revoke_quietly(login.unscoped_token)
        raise
    return login


# ── enrolment without a session ─────────────────────────────────────────────


async def enrol_begin(ticket: object, browser_binding: object) -> dict:
    record = await _open("enrol", ticket, browser_binding, consume=False)
    return await enrolment.begin(record["user_id"], record["username"])


async def enrol_confirm(ticket: object, browser_binding: object, code: object) -> tuple[str, str, list[str]]:
    """Activate the factor and end the ticket; the person then logs in with the factor."""
    record = await _open("enrol", ticket, browser_binding, consume=False)
    codes = await enrolment.confirm(record["user_id"], code)
    try:
        await (await svc._redis()).delete(_key("enrol", ticket))
    except Exception:
        pass  # It expires by itself and can only repeat a setup that is now refused.
    return record["user_id"], record["username"], codes
