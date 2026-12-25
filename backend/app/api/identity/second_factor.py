"""TOTP second-factor self-service (/api/v1/profile) and administrator reset (/api/v1/admin).

Every response is no-store (RecoveryRoute). The secret and the recovery codes appear
in exactly one response each and in no log or activity record.
"""

import asyncio

from fastapi import APIRouter, Depends, Path
from pydantic import Field

from app.api.deps import get_token_info, require_admin
from app.api.identity.account_recovery import RecoveryRoute
from app.api.identity.iam import StrictBody
from app.services import activity, keystone
from app.services import domain_auth as svc
from app.services import second_factor_enrolment as enrolment
from app.services.identity_directory import home_domain_guard

router = APIRouter(route_class=RecoveryRoute)
admin_router = APIRouter(route_class=RecoveryRoute)
UserId = Path(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class Code(StrictBody):
    """A six-digit TOTP code or a recovery code."""

    code: str = Field(min_length=6, max_length=64, repr=False)


async def _live_user_id(current_user: dict) -> str:
    """A factor changes only for a session that Keystone still accepts right now."""
    enrolment.require_enabled()
    user_id = current_user.get("user_id")
    project_id = current_user.get("connection_project_id", current_user.get("project_id", ""))
    try:
        native = await asyncio.to_thread(keystone.validate_token, current_user["token"], project_id)
        live = bool(user_id) and native.get("user_id") == user_id
    except Exception:
        live = False
    if not live:
        raise svc.DomainAuthUnauthenticated("Log in again to continue", code="second_factor_session_required")
    return user_id


async def _answer(work):
    try:
        return await work
    except svc.DomainAuthError as exc:
        return svc.domain_auth_error_response(exc)


async def _record(actor: dict, action: str, user_id: str) -> None:
    await activity.record(
        project_id=actor.get("project_id", ""),
        user_id=actor.get("user_id", ""),
        username=actor.get("username", ""),
        resource_type="identity",
        action=action,
        status="success",
        resource_id=user_id,
    )


@router.get("/second-factor")
async def second_factor_status(current_user: dict = Depends(get_token_info)):
    async def work():
        return await enrolment.status(await _live_user_id(current_user))

    return await _answer(work())


@router.post("/second-factor/enrolment")
async def begin_enrolment(current_user: dict = Depends(get_token_info)):
    async def work():
        user_id = await _live_user_id(current_user)
        return await enrolment.begin(user_id, current_user.get("username", ""))

    return await _answer(work())


@router.post("/second-factor/enrolment/confirm")
async def confirm_enrolment(req: Code, current_user: dict = Depends(get_token_info)):
    async def work():
        user_id = await _live_user_id(current_user)
        codes = await enrolment.confirm(user_id, req.code)
        await _record(current_user, "second_factor_enrol", user_id)
        return {"recovery_codes": codes}

    return await _answer(work())


@router.post("/second-factor/disable")
async def disable(req: Code, current_user: dict = Depends(get_token_info)):
    async def work():
        user_id = await _live_user_id(current_user)
        await enrolment.disable(user_id, req.code)
        await _record(current_user, "second_factor_disable", user_id)
        return {"state": "none"}

    return await _answer(work())


@router.post("/second-factor/recovery-codes")
async def regenerate_recovery_codes(req: Code, current_user: dict = Depends(get_token_info)):
    async def work():
        user_id = await _live_user_id(current_user)
        codes = await enrolment.regenerate_recovery_codes(user_id, req.code)
        await _record(current_user, "second_factor_recovery_codes", user_id)
        return {"recovery_codes": codes}

    return await _answer(work())


@admin_router.get("/users/{user_id}/second-factor")
async def admin_status(user_id: str = UserId, actor: dict = Depends(require_admin)):
    return await _answer(enrolment.status(user_id))


@admin_router.post(
    "/users/{user_id}/second-factor/reset", dependencies=[Depends(require_admin), Depends(home_domain_guard)]
)
async def admin_reset(user_id: str = UserId, actor: dict = Depends(require_admin)):
    async def work():
        await enrolment.admin_reset(actor.get("user_id", ""), user_id)
        await _record(actor, "admin_second_factor_reset", user_id)
        return {"state": "none"}

    return await _answer(work())
