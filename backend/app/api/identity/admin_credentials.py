"""Admin credential API. Mount router under /api/v1/admin."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from keystoneauth1 import exceptions as auth_exc
from openstack import exceptions as sdk_exc

from app.api.common.errors import public_service_error
from app.api.deps import get_admin_os_conn, get_os_conn, get_token_info, require_admin
from app.models.admin_credentials import (
    ApplicationCredentialCreate,
    Identifier,
    UserCredentialCreate,
    UserCredentialUpdate,
)
from app.services import admin_credentials as svc
from app.services import cache, own_access_keys
from app.services import credential_inventory as inventory

NO_STORE = {"Cache-Control": "no-store, private", "Pragma": "no-cache"}
# A bare ``= Query(...)`` default discards the Annotated identifier constraints, so
# an empty or malformed ``?domain_id=`` would otherwise reach native lookups.
QueryIdentifier = Annotated[Identifier, Query()]
OptionalQueryIdentifier = Annotated[Identifier | None, Query()]


class CredentialRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def guarded(request):
            try:
                response = await handler(request)
            except RequestValidationError:
                # Pydantic input/ctx may contain a complete credential blob.
                response = JSONResponse({"detail": "credential_invalid_input"}, status_code=422)
            except HTTPException as exc:
                response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)
            response.headers.update(NO_STORE)
            return response

        return guarded


router = APIRouter(route_class=CredentialRoute, dependencies=[Depends(require_admin)])


async def native(call):
    try:
        return await asyncio.to_thread(call)
    except HTTPException:
        raise
    except svc.ScopeDenied:
        raise HTTPException(403, "credential_scope_denied") from None
    except svc.RollbackFailed:
        # Issuance committed and revocation failed; never label this a normal
        # denial/not-found that implies no live credential was created.
        raise public_service_error(502, "credential_rollback_failed") from None
    except Exception as exc:
        status = getattr(exc, "status_code", None) or getattr(exc, "http_status", None)
        if isinstance(exc, (sdk_exc.ForbiddenException, auth_exc.Forbidden)) or status in (401, 403):
            code, detail = 403, "credential_native_denied"
        elif isinstance(exc, (sdk_exc.ResourceNotFound, auth_exc.NotFound)) or status == 404:
            code, detail = 404, "credential_not_found"
        elif status == 409:
            code, detail = 409, "credential_conflict"
        elif status in (400, 422):
            code, detail = status, "credential_native_invalid"
        else:
            code, detail = 503, "credential_unavailable"
        raise HTTPException(code, detail) from None


# ── every domain ────────────────────────────────────────────────────────────
# Static paths: they must stay before the one-item routes below.


def row_owner(
    user_id: QueryIdentifier,
    user_domain_id: OptionalQueryIdentifier = None,
    project_id: OptionalQueryIdentifier = None,
    project_domain_id: OptionalQueryIdentifier = None,
) -> dict:
    """The exact owner of a row. A missing domain claims that the owner was deleted."""
    return {
        "user_id": user_id,
        "user_domain_id": user_domain_id,
        "project_id": project_id,
        "project_domain_id": project_domain_id,
    }


async def _cached(key, ttl, call, refresh):
    """Complete results are cached for a short time; partial ones are returned but not kept."""
    try:
        return await cache.cached_call(key, ttl, call, refresh=refresh)
    except inventory.Incomplete as partial:
        return partial.result


async def _directory(conn, refresh):
    key = f"{inventory.CACHE_PREFIX}:directory"
    return await _cached(key, inventory.DIRECTORY_TTL, lambda: inventory.directory(conn), refresh)


async def _awaited(awaitable):
    """The same error contract as ``native`` for calls that go through the cache."""
    try:
        return await awaitable
    except Exception as exc:
        error = exc

    def fail():
        raise error

    return await native(fail)


async def _changed(call):
    """A write. The shared list is dropped even when it fails: it may have been committed."""
    try:
        return await native(call)
    finally:
        await inventory.invalidate()


@router.get("/application-credentials/all")
async def list_all_applications(
    after: OptionalQueryIdentifier = None, refresh: bool = Query(False), conn=Depends(get_admin_os_conn)
):
    """One batch of users across all domains; repeat with ``next`` until it is null."""

    async def load():
        source = await _directory(conn, refresh and after is None)
        ordered = sorted(source["users"])
        remaining = [user_id for user_id in ordered if after is None or user_id > after]
        batch = remaining[: inventory.USERS_PER_BATCH]
        page = {"items": [], "managed": {}, "failures": []}
        if batch:
            page = await _cached(
                inventory.batch_key(batch),
                inventory.ITEMS_TTL,
                lambda: inventory.applications(conn, source, batch),
                refresh,
            )
        return {
            "items": page["items"],
            "managed": page["managed"],
            # Directory gaps concern the whole list, so only the first batch reports them.
            "failures": [*(source["failures"] if after is None else []), *page["failures"]],
            "scanned": len(ordered) - len(remaining) + len(batch),
            "total": len(ordered),
            "next": batch[-1] if len(remaining) > len(batch) else None,
        }

    return await _awaited(load())


async def _with_key_names(rows):
    """Add the names of S3 access keys that were issued on the web. The list works without them."""
    try:
        names = await own_access_keys.names() if any(row["type"] == "ec2" for row in rows) else {}
    except HTTPException:
        names = {}
    return [{**row, "key_name": names.get((row["id"], row["user_id"], row["project_id"]), "")} for row in rows]


@router.get("/user-credentials/all")
async def list_all_user_credentials(refresh: bool = Query(False), conn=Depends(get_admin_os_conn)):
    async def load():
        source = await _directory(conn, refresh)
        page = await _cached(
            f"{inventory.CACHE_PREFIX}:users",
            inventory.ITEMS_TTL,
            lambda: inventory.user_credentials(conn, source),
            refresh,
        )
        items = await _with_key_names(page["items"])
        return {**page, "items": items, "failures": [*source["failures"], *page["failures"]], "next": None}

    return await _awaited(load())


@router.get("/user-credentials/all/owners")
async def list_owners(conn=Depends(get_admin_os_conn)):
    """Names and IDs for the creation form, from the same short-lived directory as the list."""

    async def load():
        return inventory.owners(await _directory(conn, False))

    return await _awaited(load())


@router.get("/application-credentials/all/context")
async def own_application_context(
    conn=Depends(get_os_conn), directory=Depends(get_admin_os_conn), token_info=Depends(get_token_info)
):
    return await native(lambda: svc.describe_implied(svc.creation_context(conn, token_info), directory))


@router.post("/application-credentials/all", status_code=201)
async def create_own_application(
    body: ApplicationCredentialCreate,
    conn=Depends(get_os_conn),
    directory=Depends(get_admin_os_conn),
    token_info=Depends(get_token_info),
):
    """Keystone issues application credentials only to the signed-in user, for this token's project."""
    return await _changed(lambda: svc.create_application(conn, token_info, body, directory=directory))


@router.get("/application-credentials/all/{item_id}")
async def get_any_application(item_id: Identifier, owner=Depends(row_owner), conn=Depends(get_admin_os_conn)):
    return await native(
        lambda: inventory.public_row("application", inventory.exact(conn, "application", item_id, owner), owner)
    )


@router.delete("/application-credentials/all/{item_id}", status_code=204)
async def delete_any_application(item_id: Identifier, owner=Depends(row_owner), conn=Depends(get_admin_os_conn)):
    await _changed(lambda: inventory.delete(conn, "application", item_id, owner))
    return Response(status_code=204, headers=NO_STORE)


@router.post("/user-credentials/all", status_code=201)
async def create_any_user_credential(body: UserCredentialCreate, conn=Depends(get_admin_os_conn)):
    return await _changed(lambda: inventory.create_user_credential(conn, body))


@router.get("/user-credentials/all/{item_id}")
async def get_any_user_credential(
    item_id: Identifier,
    owner=Depends(row_owner),
    sensitive: bool = Query(False),
    conn=Depends(get_admin_os_conn),
):
    def fetch():
        resource = inventory.exact(conn, "user", item_id, owner)
        result = inventory.public_row("user", resource, owner)
        if sensitive:
            result["blob"] = svc.value(resource, "blob")
        return result

    return (await _with_key_names([await native(fetch)]))[0]


@router.patch("/user-credentials/all/{item_id}")
async def update_any_user_credential(
    item_id: Identifier, body: UserCredentialUpdate, owner=Depends(row_owner), conn=Depends(get_admin_os_conn)
):
    return await _changed(lambda: inventory.update_user_credential(conn, item_id, owner, body))


@router.delete("/user-credentials/all/{item_id}", status_code=204)
async def delete_any_user_credential(item_id: Identifier, owner=Depends(row_owner), conn=Depends(get_admin_os_conn)):
    await _changed(lambda: inventory.delete(conn, "user", item_id, owner))
    return Response(status_code=204, headers=NO_STORE)


# ── one domain ──────────────────────────────────────────────────────────────


@router.get("/application-credentials/context")
async def application_context(
    domain_id: QueryIdentifier, conn=Depends(get_os_conn), token_info=Depends(get_token_info)
):
    return await native(lambda: svc.creation_context(conn, token_info, domain_id))


@router.get("/application-credentials")
async def list_applications(
    domain_id: QueryIdentifier,
    user_id: OptionalQueryIdentifier = None,
    conn=Depends(get_admin_os_conn),
    token_info=Depends(get_token_info),
):
    user_id = user_id or token_info["user_id"]
    return await native(lambda: svc.list_applications(conn, domain_id, user_id))


@router.get("/application-credentials/{credential_id}")
async def get_application(
    credential_id: Identifier,
    domain_id: QueryIdentifier,
    user_id: OptionalQueryIdentifier = None,
    conn=Depends(get_admin_os_conn),
    token_info=Depends(get_token_info),
):
    user_id = user_id or token_info["user_id"]
    return await native(
        lambda: svc.application_metadata(
            svc.get_application(conn, domain_id, user_id, credential_id), user_id, domain_id
        )
    )


@router.post("/application-credentials", status_code=201)
async def create_application(
    body: ApplicationCredentialCreate,
    domain_id: QueryIdentifier,
    conn=Depends(get_os_conn),
    token_info=Depends(get_token_info),
):
    return await _changed(lambda: svc.create_application(conn, token_info, body, domain_id))


@router.delete("/application-credentials/{credential_id}", status_code=204)
async def delete_application(
    credential_id: Identifier,
    domain_id: QueryIdentifier,
    user_id: OptionalQueryIdentifier = None,
    conn=Depends(get_admin_os_conn),
    token_info=Depends(get_token_info),
):
    user_id = user_id or token_info["user_id"]
    await _changed(lambda: svc.delete_application(conn, domain_id, user_id, credential_id))
    return Response(status_code=204, headers=NO_STORE)


@router.get("/user-credentials")
async def list_user_credentials(
    domain_id: QueryIdentifier, user_id: OptionalQueryIdentifier = None, conn=Depends(get_admin_os_conn)
):
    return await native(lambda: svc.list_user_credentials(conn, domain_id, user_id))


@router.get("/user-credentials/{credential_id}")
async def get_user_credential(
    credential_id: Identifier,
    domain_id: QueryIdentifier,
    sensitive: bool = Query(False),
    conn=Depends(get_admin_os_conn),
):
    def fetch():
        resource = svc.get_user_credential(conn, domain_id, credential_id)
        result = svc.user_metadata(resource, domain_id)
        if sensitive:
            result["blob"] = svc.value(resource, "blob")
        return result

    return await native(fetch)


@router.post("/user-credentials", status_code=201)
async def create_user_credential(
    body: UserCredentialCreate, domain_id: QueryIdentifier, conn=Depends(get_admin_os_conn)
):
    return await _changed(lambda: svc.create_user_credential(conn, domain_id, body))


@router.patch("/user-credentials/{credential_id}")
async def update_user_credential(
    credential_id: Identifier, body: UserCredentialUpdate, domain_id: QueryIdentifier, conn=Depends(get_admin_os_conn)
):
    return await _changed(lambda: svc.update_user_credential(conn, domain_id, credential_id, body))


@router.delete("/user-credentials/{credential_id}", status_code=204)
async def delete_user_credential(
    credential_id: Identifier, domain_id: QueryIdentifier, conn=Depends(get_admin_os_conn)
):
    await _changed(lambda: svc.delete_user_credential(conn, domain_id, credential_id))
    return Response(status_code=204, headers=NO_STORE)
