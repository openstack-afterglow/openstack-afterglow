"""TOTP enrolment, removal and administrator reset across Keystone and SQL.

Three stores change and no transaction spans them: the Keystone ``totp`` credential
(the secret), the SQL row (state, replay, recovery codes) and the user's Keystone MFA
rules (enforcement of password logins). The orders below are chosen so that a crash
never leaves rules without a credential, which would lock the person out.

Confirm:  1 credential  ->  2 SQL row active  ->  3 stray credentials removed, rules
  crash after 1: pending row, unused credential, no rules. Nobody is locked out;
                 the retry reuses the credential, a new setup replaces it at step 3.
  crash after 2: the factor is active and Afterglow asks for it, but Keystone does
                 not enforce it yet. ``status`` shows ``enforced: false``; a repeated
                 confirm with a new code or ``ensure_enforced`` finishes step 3.
Removal:  1 rules  ->  2 SQL row  ->  3 credentials
  crash after 1: as "crash after 2" above; repeat the removal or confirm again.
  crash after 2: only an unrecorded credential is left (``stray_credentials``); the
                 next enrolment or an administrator reset deletes it.

A credential without rules is not harmless once Keystone loads ``totp``: Keystone
then accepts a login by code alone and does not limit guesses, so these states must
be repaired, not ignored. Secrets and codes never enter a log line or an exception.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import time
from contextlib import suppress

from keystoneauth1.exceptions import NotFound
from sqlalchemy import delete, update

from app.models.totp import UserTotpFactor
from app.services import domain_auth as svc
from app.services import second_factor, totp

logger = logging.getLogger(__name__)

ISSUER = "Afterglow"
# Keystone checks the rules for every method, so the federated and application
# credential logins need their own entries. No ["token"] rule: see proposal.md.
MFA_RULES = [["password", "totp"], ["mapped"], ["openid"], ["application_credential"]]
_ENABLED, _RULES = "multi_factor_auth_enabled", "multi_factor_auth_rules"


def _unavailable() -> svc.DomainAuthUnavailable:
    return svc.DomainAuthUnavailable("The second factor is unavailable", code="second_factor_unavailable")


def _not_enrolled() -> svc.DomainAuthConflict:
    return svc.DomainAuthConflict("No second factor is set up", code="second_factor_not_enrolled")


def require_enabled() -> None:
    if svc.get_settings().totp_enabled is not True:
        raise svc.DomainAuthDenied("The second factor is switched off", code="second_factor_disabled")


# ── readiness ───────────────────────────────────────────────────────────────

# Keystone drops a method it has not loaded from every rule, so without ``totp`` in
# its ``[auth] methods`` the rules written here would require the password alone.
READY_TTL_SECONDS, NOT_READY_TTL_SECONDS = 60, 10
_ready_cache: tuple[bool, float] | None = None


async def _probe() -> bool:
    """Ask Keystone, without credentials, whether it loaded the ``totp`` method.

    An empty ``totp`` login is refused as 401 "unsupported method" before any plugin
    runs when the method is not loaded, and as a malformed request (400) by the
    plugin when it is. Anything else counts as not loaded.
    """
    body = {"auth": {"identity": {"methods": ["totp"], "totp": {}}}}
    async with svc._keystone_client() as client:
        response = await client.post(f"{svc.get_settings().os_auth_url}/auth/tokens", json=body)
    if response.status_code == 400:
        return True
    if response.status_code != 401:
        return False
    message = str(response.json()["error"]["message"]).casefold()
    return bool(message) and "unsupported" not in message


async def ready(*, fresh: bool = False) -> bool:
    """Whether a factor would really be enforced; cached briefly, False when unknown."""
    global _ready_cache
    now = time.monotonic()
    if not fresh and _ready_cache is not None and now < _ready_cache[1]:
        return _ready_cache[0]
    try:
        result = await _probe() is True
    except Exception:
        result = False
    _ready_cache = (result, now + (READY_TTL_SECONDS if result else NOT_READY_TTL_SECONDS))
    return result


async def require_ready(*, fresh: bool = False) -> None:
    if not await ready(fresh=fresh):
        logger.error("Keystone does not accept the totp method; the second factor is refused")
        raise svc.DomainAuthUnavailable(
            "The second factor is not ready on this deployment", code="second_factor_not_ready"
        )


# ── Keystone (synchronous; run through _ks) ─────────────────────────────────


def _keystone():
    from app.services import keystone

    return keystone._get_admin_ks_client()


async def _ks(call, *args):
    """Run one Keystone step. Its errors can quote the request, so none is passed on."""
    try:
        return await asyncio.to_thread(lambda: call(_keystone(), *args))
    except svc.DomainAuthError:
        raise
    except Exception:
        raise _unavailable() from None


def _rules(ks, user_id: str) -> str:
    """``ours``, ``absent`` or ``foreign`` (rules an operator wrote; never touched)."""
    options = getattr(ks.users.get(user_id), "options", None) or {}
    rules = options.get(_RULES)
    if not rules:
        return "absent"
    try:
        same = sorted(sorted(rule) for rule in rules) == sorted(sorted(rule) for rule in MFA_RULES)
    except TypeError:
        same = False
    if not same:
        return "foreign"
    return "ours" if options.get(_ENABLED) is True else "absent"


def _refuse_foreign_rules(ks, user_id: str) -> str:
    state = _rules(ks, user_id)
    if state == "foreign":
        raise svc.DomainAuthConflict(
            "This account has multi-factor rules that an operator set", code="second_factor_rules_conflict"
        )
    return state


def _credentials(ks, user_id: str) -> list:
    found = ks.credentials.list(user_id=user_id, type="totp")
    return [item for item in found if item.user_id == user_id and item.type == "totp"]


def _delete_credentials(ks, user_id: str, keep: str | None = None) -> None:
    for item in _credentials(ks, user_id):
        if item.id != keep:
            with suppress(NotFound):
                ks.credentials.delete(item.id)


def _delete_credential(ks, credential_id: str) -> None:
    with suppress(NotFound):
        ks.credentials.delete(credential_id)


def _place_credential(ks, user_id: str, secret: str) -> tuple[str, bool]:
    """The credential that holds ``secret``: one left by an interrupted confirm, or a new one."""
    for item in _credentials(ks, user_id):
        if isinstance(item.blob, str) and hmac.compare_digest(item.blob.encode(), secret.encode()):
            return item.id, False
    return ks.credentials.create(user=user_id, type="totp", blob=secret).id, True


def _read_secret(ks, user_id: str, credential_id: str) -> str:
    item = ks.credentials.get(credential_id)
    if item.id != credential_id or item.user_id != user_id or item.type != "totp":
        raise _unavailable()
    return item.blob


def _enforce(ks, user_id: str, credential_id: str) -> None:
    """Leave exactly the recorded credential and make Keystone require it. Idempotent."""
    state = _refuse_foreign_rules(ks, user_id)
    if credential_id not in {item.id for item in _credentials(ks, user_id)}:
        # Rules without a credential would lock the person out of password logins.
        raise svc.DomainAuthConflict(
            "The second factor is damaged; an administrator has to reset it",
            code="second_factor_credential_missing",
        )
    _delete_credentials(ks, user_id, keep=credential_id)
    if state != "ours":
        # Keystone merges options by key: every other option of the user stays.
        ks.users.update(user_id, options={_ENABLED: True, _RULES: MFA_RULES})
        if _rules(ks, user_id) != "ours":
            raise _unavailable()


def _clear_rules(ks, user_id: str) -> None:
    if _refuse_foreign_rules(ks, user_id) == "ours":
        ks.users.update(user_id, options={_ENABLED: None, _RULES: None})


def _observe(ks, user_id: str, credential_id: str | None) -> dict:
    ids = {item.id for item in _credentials(ks, user_id)}
    return {"rules": _rules(ks, user_id), "stray_credentials": len(ids - {credential_id})}


# ── state ───────────────────────────────────────────────────────────────────


async def _active(user_id: str) -> UserTotpFactor | None:
    async with second_factor._storage() as session:
        return await second_factor._load(session, user_id, "active")


async def status(user_id: str) -> dict:
    """What the person or an administrator may see; never a secret or a code."""
    require_enabled()
    async with second_factor._storage() as session:
        active = await second_factor._load(session, user_id, "active")
        pending = active is None and await second_factor._load(session, user_id, "pending") is not None
        required = await second_factor.policy_requires(user_id, session=session)
    observed = await _ks(_observe, user_id, active.credential_id if active else None)
    return {
        "state": "active" if active else "pending" if pending else "none",
        "required": required,
        # False: Keystone has not loaded ``totp``; setup and logins with a factor are refused.
        "ready": await ready(),
        # False with an active factor: Keystone does not enforce it; confirm again.
        "enforced": active is not None and observed["rules"] == "ours",
        "operator_rules": observed["rules"] == "foreign",
        "stray_credentials": observed["stray_credentials"],
        "recovery_codes_remaining": len(active.recovery_code_hashes or []) if active else 0,
    }


async def active_secret(user_id: str) -> str | None:
    """The secret of the active factor, read from the recorded credential only."""
    factor = await _active(user_id)
    return await _ks(_read_secret, user_id, factor.credential_id) if factor else None


async def _verify(user_id: str, code: object) -> UserTotpFactor:
    """Accept a current TOTP code or spend a recovery code; both use the attempt budget."""
    factor = await _active(user_id)
    if factor is None:
        raise _not_enrolled()
    if isinstance(code, str) and totp._CODE.fullmatch(code.strip()):
        secret = await _ks(_read_secret, user_id, factor.credential_id)
        await second_factor.verify_code(user_id, secret, code.strip())
    else:
        await second_factor.redeem_recovery_code(user_id, code)
    return factor


async def verify_login(user_id: str, code: object) -> str:
    """Accept one code for a login and return the active secret.

    The password path needs the secret: Keystone takes no recovery code and only its
    own current and previous step, so the caller computes the code Keystone expects.
    """
    require_enabled()
    factor = await _verify(user_id, code)
    return await _ks(_read_secret, user_id, factor.credential_id)


async def end_sessions(user_id: str) -> None:
    """End every session of the user after a factor change; the person logs in again.

    A session opened by password alone holds a token that Keystone no longer rescopes
    once the rules exist, so it would fail at the next project switch instead.
    """
    from app.services import session_store

    try:
        await session_store.revoke_user_sessions(user_id, revoke_keystone=True)
    except Exception:
        logger.warning("Sessions could not be ended after a second-factor change")


async def _new_recovery_codes(user_id: str) -> list[str]:
    codes = totp.generate_recovery_codes()
    async with second_factor._storage() as session:
        replaced = await session.execute(
            update(UserTotpFactor)
            .where(UserTotpFactor.user_id == user_id, UserTotpFactor.state == "active")
            .values(
                recovery_code_hashes=[totp.hash_recovery_code(user_id, code) for code in codes],
                revision=UserTotpFactor.revision + 1,
            )
            .execution_options(synchronize_session=False)
        )
        if replaced.rowcount != 1:
            raise _not_enrolled()
    return codes


# ── self service ────────────────────────────────────────────────────────────


async def begin(user_id: str, account: str) -> dict:
    """Start setup. The secret in the result is shown once and is not retrievable later."""
    require_enabled()
    await require_ready()
    try:
        exempt = await second_factor._is_service_account(user_id)
    except Exception:
        raise _unavailable() from None
    if exempt:
        raise svc.DomainAuthDenied("Service accounts do not use a second factor", code="second_factor_exempt")
    await _ks(_refuse_foreign_rules, user_id)
    secret = await second_factor.begin_enrolment(user_id)
    return {
        "secret": secret,
        "otpauth_uri": totp.provisioning_uri(secret, account=account or user_id, issuer=ISSUER),
        "expires_in": int(second_factor.PENDING_TTL.total_seconds()),
    }


async def confirm(user_id: str, code: object) -> list[str]:
    """Finish setup with the first code and return the recovery codes (order: module docstring).

    Safe to repeat: an unfinished confirm is completed, a finished one is refused.
    """
    require_enabled()
    await require_ready()
    active = await _active(user_id)
    if active is not None:
        if await _ks(_refuse_foreign_rules, user_id) == "ours":
            raise svc.DomainAuthConflict("A second factor is already set up", code="second_factor_already_active")
        # Interrupted after activation. The recovery codes of that attempt were never
        # shown, so a valid code gets enforcement and a fresh set.
        await _verify(user_id, code)
        await _ks(_enforce, user_id, active.credential_id)
        codes = await _new_recovery_codes(user_id)
        await end_sessions(user_id)
        return codes
    confirmed = await second_factor.confirm_enrolment(user_id, code)
    await _ks(_refuse_foreign_rules, user_id)
    credential_id, created = await _ks(_place_credential, user_id, confirmed.secret)
    try:
        codes = await second_factor.activate(user_id, confirmed, credential_id)
    except svc.DomainAuthConflict:
        # A concurrent confirm won or the setup was restarted. Drop only what this call made,
        # and never the credential the winner found and activated: that would lock the user out.
        if created:
            winner = await _active(user_id)
            if winner is None or winner.credential_id != credential_id:
                await _ks(_delete_credential, credential_id)
        raise
    await _ks(_enforce, user_id, credential_id)
    await end_sessions(user_id)
    return codes


async def ensure_enforced(user_id: str) -> None:
    """Finish an interrupted confirm of an active factor; for the login path. Idempotent."""
    require_enabled()
    factor = await _active(user_id)
    if factor is not None:
        await _ks(_enforce, user_id, factor.credential_id)


async def regenerate_recovery_codes(user_id: str, code: object) -> list[str]:
    require_enabled()
    await _verify(user_id, code)
    return await _new_recovery_codes(user_id)


async def _remove(user_id: str) -> None:
    await _ks(_clear_rules, user_id)
    async with second_factor._storage() as session:
        await session.execute(delete(UserTotpFactor).where(UserTotpFactor.user_id == user_id))
    await _finish_removal(user_id)


async def _finish_removal(user_id: str) -> None:
    await _ks(_delete_credentials, user_id)
    await end_sessions(user_id)


async def _require_disable_allowed(session, user_id: str) -> None:
    if await second_factor.policy_requires(user_id, session=session):
        raise svc.DomainAuthDenied(
            "Your sign-in policy requires a second factor", code="second_factor_required_by_policy"
        )


async def disable(user_id: str, code: object) -> None:
    require_enabled()
    async with second_factor._storage() as session:
        await _require_disable_allowed(session, user_id)
    verified = await _verify(user_id, code)
    async with second_factor._storage() as session:
        # Policy raises and self-removal of the raising admin’s factor cannot both win.
        active = await second_factor._load(session, user_id, "active", for_update=True)
        if active is None or active.factor_id != verified.factor_id:
            raise _not_enrolled()
        await _require_disable_allowed(session, user_id)
        await _ks(_clear_rules, user_id)
        await session.execute(delete(UserTotpFactor).where(UserTotpFactor.user_id == user_id))
    await _finish_removal(user_id)


async def admin_reset(actor_id: str, user_id: str) -> None:
    """Remove rules, row and credentials of another user; repeatable after a failure."""
    require_enabled()
    if not actor_id or actor_id == user_id:
        raise svc.DomainAuthDenied(
            "Another administrator has to reset your second factor", code="second_factor_self_reset"
        )
    await _remove(user_id)
