"""Proof that the signed-in person is present before a long-lived secret is issued.

A stolen session token must not be enough. Two proofs count: the session began by an
interactive sign-in a short time ago (its start survives token renewal and project
changes), or the person enters the password again, with the second factor when the
account has one. Federated accounts have no password here, so they sign in again.
"""

from __future__ import annotations

import math
import time

from fastapi import HTTPException
from keystoneauth1 import exceptions as auth_exc

from app.services import domain_auth, second_factor, second_factor_login

RECENT_SECONDS = 600


def recent_until(token_info: dict) -> int | None:
    """When the current sign-in stops counting as recent, or None if it already did."""
    try:
        started = float(token_info.get("started_at"))
    except (TypeError, ValueError):
        return None
    now = time.time()
    # A start in the future is not a proof of anything.
    if not math.isfinite(started) or started > now + 60 or now - started >= RECENT_SECONDS:
        return None
    return int(started + RECENT_SECONDS)


def has_password(token_info: dict) -> bool:
    return token_info.get("auth_method") == "password"


async def describe(token_info: dict) -> dict:
    """What the form has to ask for. ``code_required`` is None when it could not be read."""
    until = recent_until(token_info)
    method = "password" if has_password(token_info) else "sign_in"
    code_required = False
    if until is None and method == "password":
        try:
            code_required = await second_factor.requirement(token_info["user_id"], "password") == "required"
        except domain_auth.DomainAuthError:
            code_required = None
    return {"recent": until is not None, "recent_until": until, "method": method, "code_required": code_required}


async def prove(token_info: dict, password: str, code: str | None) -> str:
    """Return the proof that was accepted, or raise the reason in a form the page can explain."""
    if recent_until(token_info) is not None:
        return "recent_sign_in"
    if not has_password(token_info):
        raise HTTPException(403, "credential_sign_in_again")
    if not password:
        raise HTTPException(403, "credential_confirmation_required")
    account = {
        "id": token_info["user_id"],
        "name": token_info["username"],
        "domain_id": token_info["identity_domain_id"],
    }
    try:
        proof = await second_factor_login.reauthenticate(account, password, code or None)
    except second_factor_login.SecondFactorRequired:
        raise HTTPException(403, "credential_code_required") from None
    except domain_auth.DomainAuthError as exc:
        if exc.status_code == 429:
            raise HTTPException(429, "credential_too_many_attempts") from None
        if exc.status_code >= 500:
            raise HTTPException(503, "credential_confirmation_unavailable") from None
        raise HTTPException(403, "credential_confirmation_failed") from None
    except (auth_exc.Unauthorized, auth_exc.Forbidden):
        raise HTTPException(403, "credential_confirmation_failed") from None
    except HTTPException:
        raise
    except Exception:
        # The exception may carry the request; neither it nor its text is passed on.
        raise HTTPException(503, "credential_confirmation_unavailable") from None
    token = proof.get("token")
    try:
        if (proof.get("user_id"), proof.get("identity_domain_id")) != (account["id"], account["domain_id"]):
            raise HTTPException(403, "credential_confirmation_failed")
    finally:
        # The proof is used once, here; it does not become another session.
        if isinstance(token, str) and token:
            await domain_auth._revoke_quietly(token)
    return "password"
