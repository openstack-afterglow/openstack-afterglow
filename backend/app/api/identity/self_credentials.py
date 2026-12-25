"""People issue and delete their own API credentials. Mounted under /api/v1/profile/credentials."""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from keystoneauth1 import exceptions as auth_exc
from openstack import exceptions as sdk_exc

from app.api.common.activity_recorder import rec
from app.api.deps import get_os_conn, get_token_info, require_admin
from app.api.identity.admin_credentials import NO_STORE, CredentialRoute, native
from app.models.admin_credentials import Identifier
from app.models.self_credentials import (
    DEFAULT_LIFETIME_DAYS,
    MAX_ACCESS_RULES,
    AccessKeyCreate,
    IssuingSwitch,
    OwnApplicationCreate,
)
from app.rate_limit import limiter
from app.services import credential_inventory, mail_delivery, recent_sign_in
from app.services import self_credentials as service

_logger = logging.getLogger(__name__)
router = APIRouter(route_class=CredentialRoute)
admin_router = APIRouter(route_class=CredentialRoute, dependencies=[Depends(require_admin)])

APPLICATION, ACCESS_KEY = "application_credential", "access_key"


async def own(call):
    """Run one native call. An expired native token means "sign in again", not "refused"."""

    def run():
        try:
            return call()
        except auth_exc.Unauthorized:
            raise HTTPException(401, "credential_sign_in_expired") from None
        except sdk_exc.HttpException as exc:
            if exc.status_code == 401:
                raise HTTPException(401, "credential_sign_in_expired") from None
            raise

    return await native(run)


async def _settled(token_info, conn, *, kind, action, row, extra=None) -> None:
    """Record and announce a change. Only named fields are used, so no secret can follow."""
    await rec(
        token_info,
        conn,
        resource_type=kind,
        action=action,
        resource_id=row["id"],
        resource_name=row["name"] or None,
        extra=extra,
    )
    await credential_inventory.invalidate()
    what = "An application credential" if kind == APPLICATION else "An S3 access key"
    done = "created" if action == "create" else "deleted"
    advice = "If this was not you, delete it on your account page and change your password."
    try:
        await mail_delivery.enqueue_notification(
            user_id=token_info["user_id"],
            project_id=token_info["project_id"],
            event_key=f"own-api-access:{kind}:{action}:{row['id']}",
            subject=f"{what.partition(' ')[2].capitalize()} was {done}",
            body=f'{what} named "{row["name"]}" was {done} in your account.'
            + (f" {advice}" if action == "create" else ""),
        )
    except Exception:
        # The change is done and recorded; a mail problem must not hide the one-time secret.
        _logger.warning("Account notice could not be queued (kind=%s action=%s)", kind, action)


@router.get("/options")
async def options(conn=Depends(get_os_conn), token_info=Depends(get_token_info)):
    """Everything the forms need: what is allowed, the roles, limits and public addresses."""
    return {
        **await own(lambda: service.options(conn, token_info)),
        "enabled": await service.read_switch(),
        "confirmation": await recent_sign_in.describe(token_info),
        "limits": {
            "applications": service.MAX_APPLICATIONS,
            "access_keys": service.MAX_ACCESS_KEYS,
            "access_rules": MAX_ACCESS_RULES,
            "default_days": DEFAULT_LIFETIME_DAYS,
        },
    }


async def _admit(kind, token_info, confirmation) -> str:
    """Cheap refusals first; the password is looked at only after the attempt was counted."""
    await service.require_enabled(kind)
    await service.spend_attempt(token_info["user_id"])
    return await recent_sign_in.prove(token_info, confirmation.password, confirmation.code)


@router.get("/applications")
async def list_applications(conn=Depends(get_os_conn), token_info=Depends(get_token_info)):
    return {"items": await own(lambda: service.list_applications(conn, token_info))}


@router.post("/applications", status_code=201)
@limiter.limit("5/minute")
async def create_application(
    request: Request,
    body: OwnApplicationCreate,
    conn=Depends(get_os_conn),
    token_info=Depends(get_token_info),
):
    proof = await _admit("applications", token_info, body.confirmation)
    async with service.issuing(token_info["user_id"]):
        created = await own(lambda: service.create_application(conn, token_info, body))
    extra = {
        "roles": [role["name"] for role in created["roles"]],
        "expires_at": created["expires_at"],
        "unrestricted": created["unrestricted"],
        "access_rule_count": len(created["access_rules"]),
        "confirmed_by": proof,
    }
    await _settled(token_info, conn, kind=APPLICATION, action="create", row=created, extra=extra)
    return created


@router.get("/applications/{item_id}")
async def get_application(item_id: Identifier, conn=Depends(get_os_conn), token_info=Depends(get_token_info)):
    return await own(lambda: service.get_application(conn, token_info, item_id))


@router.delete("/applications/{item_id}", status_code=204)
@limiter.limit("30/minute")
async def delete_application(
    request: Request, item_id: Identifier, conn=Depends(get_os_conn), token_info=Depends(get_token_info)
):
    """Deleting stays possible when issuing is turned off: it only takes access away."""
    row = await own(lambda: service.delete_application(conn, token_info, item_id))
    await _settled(token_info, conn, kind=APPLICATION, action="delete", row=row)
    return Response(status_code=204, headers=NO_STORE)


@router.get("/access-keys")
async def list_access_keys(conn=Depends(get_os_conn), token_info=Depends(get_token_info)):
    return {"items": await own(lambda: service.list_access_keys(conn, token_info))}


@router.post("/access-keys", status_code=201)
@limiter.limit("5/minute")
async def create_access_key(
    request: Request, body: AccessKeyCreate, conn=Depends(get_os_conn), token_info=Depends(get_token_info)
):
    proof = await _admit("access_keys", token_info, body.confirmation)
    async with service.issuing(token_info["user_id"]):
        created = await own(lambda: service.create_access_key(conn, token_info, body.name))
    await _settled(token_info, conn, kind=ACCESS_KEY, action="create", row=created, extra={"confirmed_by": proof})
    return created


@router.delete("/access-keys/{item_id}", status_code=204)
@limiter.limit("30/minute")
async def delete_access_key(
    request: Request, item_id: Identifier, conn=Depends(get_os_conn), token_info=Depends(get_token_info)
):
    row = await own(lambda: service.delete_access_key(conn, token_info, item_id))
    await _settled(token_info, conn, kind=ACCESS_KEY, action="delete", row=row)
    return Response(status_code=204, headers=NO_STORE)


# ── administrator switch ────────────────────────────────────────────────────


@admin_router.get("/self-service-credentials")
async def get_switch():
    return await service.read_switch()


@admin_router.put("/self-service-credentials")
async def put_switch(body: IssuingSwitch, token_info=Depends(get_token_info)):
    value = await service.write_switch(body.model_dump(exclude_none=True), user_id=token_info["user_id"])
    await rec(token_info, None, resource_type="self_service_credentials", action="update", extra=value)
    return value
