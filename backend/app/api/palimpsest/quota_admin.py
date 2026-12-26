"""Fixed, original-human transport for Hub image-publication quotas."""

from __future__ import annotations

import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.responses import JSONResponse, Response

from app.api.palimpsest.catalog import admin_identity, admin_native_request

router = APIRouter()
ROOT = "/v1/admin/image-quota"
MAX_LIMIT = 2**63 - 1
FIELDS = ("max_images", "max_chain_bytes", "max_source_bytes")
Tier = Literal["free", "paid"]
Visibility = Literal["public", "internal"]
SubjectKind = Literal["user", "project"]
SubjectID = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")]
SCOPE = {"public": "user", "internal": "project"}


Decimal = Annotated[str, Field(strict=True, pattern=r"^(0|[1-9][0-9]{0,18})$")]


class LimitsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Decimal strings keep all 63 bits exact through JavaScript.
    max_images: Decimal | None
    max_chain_bytes: Decimal | None
    max_source_bytes: Decimal | None


async def _limits_input(request: Request) -> dict:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 4096:
            raise HTTPException(413, "Quota request exceeds the byte limit")
        body.extend(chunk)
    try:
        value = LimitsInput.model_validate_json(body).model_dump()
        result = {key: None if limit is None else int(limit) for key, limit in value.items()}
        if any(limit is not None and limit > MAX_LIMIT for limit in result.values()):
            raise ValueError
        return result
    except (ValidationError, ValueError):
        raise HTTPException(422, "Provide all three limits as nonnegative whole numbers or null (unlimited)") from None


def _limits_output(value: dict) -> dict:
    result = {}
    for key in FIELDS:
        limit = value[key]
        if limit is not None and (type(limit) is not int or not 0 <= limit <= MAX_LIMIT):
            raise ValueError
        result[key] = None if limit is None else str(limit)
    return result


def _check(value: dict, **expected) -> None:
    if not isinstance(value, dict) or any(value.get(key) != item for key, item in expected.items()):
        raise ValueError


def _policy(value: dict) -> dict:
    tier, visibility, source = value["tier"], value["visibility"], value["source"]
    if tier not in ("free", "paid") or visibility not in SCOPE or source not in ("stored", "seed"):
        raise ValueError
    _check(value, scope=SCOPE[visibility])
    return {"tier": tier, "visibility": visibility, "source": source, **_limits_output(value)}


def _policies(value: dict) -> dict:
    items = [_policy(item) for item in value["items"] if item["visibility"] != "private"]
    if len(items) != 4 or len({(item["tier"], item["visibility"]) for item in items}) != 4:
        raise ValueError
    return {"items": items}


def _usage(value: dict, kind: SubjectKind, subject_id: str) -> dict:
    _check(value, subject_kind=kind, subject_id=subject_id)
    tier = value["tier"]
    if tier not in ("free", "paid"):
        raise ValueError
    visibility = "public" if kind == "user" else "internal"
    expected = {"public", "private"} if kind == "user" else {"internal"}
    scopes = value["scopes"]
    if len(scopes) != len(expected) or {scope["visibility"] for scope in scopes} != expected:
        raise ValueError
    for scope in scopes:
        _check(scope, scope=kind, subject_id=subject_id, tier=tier)
    active = next(scope for scope in scopes if scope["visibility"] == visibility)
    source = active["source"]
    if source not in ("tier", "override"):
        raise ValueError
    return {"tier": tier, "visibility": visibility, "source": source, **_limits_output(active)}


async def _call(request, info, path, *, method="GET", query=None, limits=None) -> Response:
    # The Hub quota contract requires an original project-scoped token. Do not
    # exchange a system token or copy a user-supplied logical target upstream.
    if not info.get("connection_project_id", info.get("project_id")):
        raise HTTPException(403, "Select a project and use a project-scoped system administrator session")
    return await admin_native_request(request, ROOT + path, method=method, query=query, json_body=limits)


def _checked(response: Response, parse) -> JSONResponse:
    headers = {"Cache-Control": "private, no-store"}
    try:
        if response.status_code == 200:
            return JSONResponse(parse(json.loads(response.body)), headers=headers)
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
        pass
    # Never relay Hub errors, headers, or unrecognized response fields.
    status, detail = {
        401: (403, "Hub requires a valid project-scoped system administrator session"),
        403: (403, "Hub denied system administration for this session"),
        404: (503, "Quota management is not available on this Hub version"),
        409: (409, "Hub reported a quota conflict; reload before retrying"),
        422: (422, "Hub rejected the quota request"),
    }.get(response.status_code, (503, "Hub quota response is unavailable or invalid"))
    raise HTTPException(status, detail, headers=headers)


@router.get("/policies")
async def policies(request: Request, info: dict = Depends(admin_identity)):
    return _checked(await _call(request, info, "/policies"), _policies)


@router.put("/policies/{tier}/{visibility}")
async def update_policy(request: Request, tier: Tier, visibility: Visibility, info: dict = Depends(admin_identity)):
    limits = await _limits_input(request)

    def policy(value):
        _check(value, tier=tier, visibility=visibility, source="stored")
        result = _policy(value)
        if _limits_output(limits) != {key: result[key] for key in FIELDS}:
            raise ValueError
        return result

    return _checked(await _call(request, info, f"/policies/{tier}/{visibility}", method="PUT", limits=limits), policy)


@router.get("/usage/{kind}/{subject_id}")
async def usage(request: Request, kind: SubjectKind, subject_id: SubjectID, info: dict = Depends(admin_identity)):
    query = {"subject_kind": kind, "subject_id": subject_id}
    return _checked(await _call(request, info, "/usage", query=query), lambda value: _usage(value, kind, subject_id))


@router.put("/overrides/{kind}/{subject_id}/{visibility}", operation_id="set_palimpsest_hub_quota_override")
@router.delete("/overrides/{kind}/{subject_id}/{visibility}", operation_id="reset_palimpsest_hub_quota_override")
async def change_override(
    request: Request,
    kind: SubjectKind,
    subject_id: SubjectID,
    visibility: Visibility,
    info: dict = Depends(admin_identity),
):
    if SCOPE[visibility] != kind:
        raise HTTPException(422, "Visibility does not belong to this quota subject")
    limits = await _limits_input(request) if request.method == "PUT" else None

    def override(value):
        _check(value, subject_kind=kind, subject_id=subject_id, visibility=visibility)
        if value["new_limits"] != limits:
            raise ValueError
        if limits is not None:
            _limits_output(value["new_limits"])
        return {"ok": True}

    path = f"/overrides/{kind}/{subject_id}/{visibility}"
    return _checked(await _call(request, info, path, method=request.method, limits=limits), override)
