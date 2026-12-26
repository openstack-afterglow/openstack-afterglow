"""BFF Proxy router for extracted Palimpsest Hub service routes."""

import json
import re
from collections.abc import AsyncIterator
from functools import partial

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from app.api.deps import resolve_token_info
from app.api.palimpsest.package_protocol import PackageRoute, native_error
from app.config import get_settings
from app.services.service_proxy import package_key_proxy, proxy, proxy_unauthenticated

router = APIRouter(route_class=PackageRoute)

_PROXY_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"]

# Preserve the legacy families. New browser routes must match a whole method/path pair.
_LEGACY_ROUTE_ROOTS = frozenset({"health", "me", "layers", "images", "image-exports", "uploads", "bundles", "builds"})
_UUID = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
# Entries carry the body cap; None means the route is a read.
_BROWSER_ROUTES = {
    "GET": (
        (
            re.compile(
                rf"image-jobs(?:/{_UUID})?|published-images|instance-options|instances(?:/{_UUID}(?:/connection)?)?"
            ),
            None,
        ),
    ),
    "POST": (
        (re.compile(r"registry-imports"), 8 * 1024),
        (re.compile(r"dockerfile-builds"), 2 * 1024 * 1024),
        (re.compile(r"git-builds"), 64 * 1024),
        # Hub bounds decoded instance fields, but not the raw JSON transport body.
        (re.compile(r"instances"), 256 * 1024),
        (re.compile(rf"instances/{_UUID}/advance"), 1024),
        (re.compile(rf"instances/{_UUID}/(?:stop|resume|lifecycle/renew)"), 0),
    ),
    "DELETE": ((re.compile(rf"instances/{_UUID}|image-jobs/{_UUID}|published-images/{_UUID}"), 0),),
}
_NO_STORE = {"cache-control": "private, no-store"}
_IMAGE_DELETE_ROOTS = frozenset({"image-jobs", "published-images"})
_MAX_REFUSAL_BYTES = 16 * 1024
# Exact Hub 409 details. Anything else becomes IMAGE_CONFLICT, so Hub text never reaches the browser.
_IMAGE_CONFLICTS = {
    "image belongs to an image job; delete the image job": "IMAGE_HAS_JOB",
    "image is used by an instance": "IMAGE_IN_USE",
    "image job is used by an instance": "IMAGE_IN_USE",
    "managed images cannot be deleted": "IMAGE_MANAGED",
    "image job retains a managed Git context": "IMAGE_MANAGED",
    "image is referenced by another resource": "IMAGE_REFERENCED",
    "image job is still running": "IMAGE_JOB_RUNNING",
}
_IMAGE_REFUSALS = {
    400: ("REQUEST_FAILED", "The Hub rejected the deletion"),
    401: ("AUTH_REQUIRED", "Sign in again"),
    403: ("ACTION_DENIED", "The current user may not delete this image"),
    404: ("IMAGE_NOT_FOUND", "The image does not exist or belongs to another user or project"),
    409: ("IMAGE_CONFLICT", "The Hub refused the deletion because of a conflict"),
    429: ("RATE_LIMITED", "Too many deletion requests"),
}


def _browser_route(request: Request, path: str) -> tuple[bool, int | None]:
    # Keep the legacy root and methods, including their existing dot-segment fence.
    if not path:
        return True, None
    segments = path.split("/")
    if segments[0] in _LEGACY_ROUTE_ROOTS:
        return not any(segment in {".", ".."} for segment in segments), None
    # The catch-all may omit a final newline when matching a path.
    raw_path = request.scope.get("raw_path", b"")
    if request.scope["path"].endswith("/" + path) and b"%2f" not in raw_path.lower():
        for pattern, limit in _BROWSER_ROUTES.get(request.method, ()):
            if pattern.fullmatch(path):
                return True, limit
    return False, None


async def _bounded_body(request: Request, *, limit: int) -> AsyncIterator[bytes]:
    """Read only a bounded body before proxy discovers or opens an upstream."""
    too_large = HTTPException(status_code=413, detail="request body exceeds byte limit")
    declared = request.headers.get("content-length", "")
    if declared.isascii() and declared.isdecimal():
        digits = declared.lstrip("0") or "0"
        maximum = str(limit)
        if (len(digits), digits) > (len(maximum), maximum):
            raise too_large

    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise too_large
        body.extend(chunk)

    async def replay() -> AsyncIterator[bytes]:
        if body:
            yield bytes(body)

    return replay()


async def _conflict_code(response: Response) -> str:
    """Read a bounded Hub refusal and map its exact detail to a stable code."""
    body = bytearray()
    try:
        async for chunk in response.body_iterator:
            body.extend(chunk)
            if len(body) > _MAX_REFUSAL_BYTES:
                return "IMAGE_CONFLICT"
        payload = json.loads(body)
    except (ValueError, httpx.HTTPError):
        return "IMAGE_CONFLICT"
    detail = payload.get("detail") if isinstance(payload, dict) else None
    return _IMAGE_CONFLICTS.get(detail, "IMAGE_CONFLICT") if isinstance(detail, str) else "IMAGE_CONFLICT"


async def _image_delete_refusal(response: Response) -> Response:
    """Replace a failed image deletion with a stable code; the Hub's status and Retry-After stay."""
    status = response.status_code
    try:
        if status == 408 or status >= 500:
            # The Hub may have committed before the answer was lost. Never report this as a refusal.
            code, message = "RESULT_UNKNOWN", "The result of the deletion is unknown; reload and check"
        else:
            code, message = _IMAGE_REFUSALS.get(status, _IMAGE_REFUSALS[400])
            if status == 409:
                code = await _conflict_code(response)
    finally:
        close = getattr(getattr(response, "body_iterator", None), "aclose", None)
        if close is not None:
            # An unstarted generator skips its cleanup, so enter it before closing.
            try:
                await anext(response.body_iterator, None)
            except httpx.HTTPError:
                pass
            await close()
    refusal = native_error(status, code, message)
    if retry_after := response.headers.get("retry-after"):
        refusal.headers["retry-after"] = retry_after
    return refusal


def _require_palimpsest_enabled() -> None:
    if not get_settings().service_palimpsest_enabled:
        raise HTTPException(status_code=503, detail="palimpsest 서비스를 사용할 수 없습니다")


@router.api_route(
    "/image-exports/{export_id}/download",
    methods=["GET"],
    dependencies=[Depends(_require_palimpsest_enabled)],
)
async def proxy_palimpsest_token_download(export_id: str, request: Request) -> Response:
    if request.headers.get("authorization", "").lower().startswith("bearer ppk_v1_"):
        return native_error(403, "ACTION_DENIED", "Package keys cannot access export tickets")
    return await proxy_unauthenticated("palimpsest", request, f"/v1/image-exports/{export_id}/download")


@router.api_route(
    "",
    methods=_PROXY_METHODS,
    dependencies=[Depends(_require_palimpsest_enabled)],
)
@router.api_route(
    "/{path:path}",
    methods=_PROXY_METHODS,
    dependencies=[Depends(_require_palimpsest_enabled)],
)
async def proxy_palimpsest_hub(path: str = "", *, request: Request) -> Response:
    authorization = request.headers.get("authorization", "")
    if len(request.headers.getlist("authorization")) > 1:
        raise HTTPException(status_code=401, detail="Ambiguous authorization credentials")
    if authorization.lower().startswith("bearer ppk_v1_"):
        if len(request.headers.getlist("authorization")) != 1 or request.headers.get("x-auth-token"):
            return native_error(401, "AUTH_REQUIRED", "Ambiguous package credentials")
        if not _key_route_allowed(request.method, path):
            return native_error(403, "ACTION_DENIED", "Package keys cannot access this Hub route")
        return await package_key_proxy(request, f"/v1/{path}")
    if request.headers.get("x-auth-token"):
        raise HTTPException(status_code=401, detail="Keystone credentials are not accepted by this gateway")
    allowed, body_limit = _browser_route(request, path)
    if not allowed:
        return native_error(403, "ACTION_DENIED", "Native Hub routes require dedicated package credentials")

    root = path.partition("/")[0]
    private = root in {"instance-options", "instances", "image-jobs", "published-images"}
    upstream_path = "/v1/" if not path else f"/v1/{path}"
    try:
        identity = await resolve_token_info(
            request, authorization=authorization, x_project_id=request.headers.get("x-project-id")
        )
        owner_bound = root == "published-images" or (request.method == "DELETE" and root in _IMAGE_DELETE_ROOTS)
        if owner_bound and (
            identity.get("connection_project_id", identity.get("project_id")) != identity.get("project_id")
        ):
            # Publications and jobs belong to one creator and project; never act through another project's token.
            return native_error(403, "PROJECT_SCOPE_MISMATCH", "Sign in to the project that owns the images")
        if body_limit is None:
            response = await proxy("palimpsest", request, upstream_path)
        else:
            response = await proxy(
                "palimpsest", request, upstream_path, prepare_body=partial(_bounded_body, limit=body_limit)
            )
    except HTTPException as exc:
        if private:
            exc.headers = {**(exc.headers or {}), **_NO_STORE}
        raise
    if request.method == "DELETE" and root in _IMAGE_DELETE_ROOTS and response.status_code >= 400:
        return await _image_delete_refusal(response)
    if private or path == "me":
        response.headers.update(_NO_STORE)
    return response


_NAMESPACE = r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*"
_DIGEST = r"sha256:[0-9a-f]{64}"
_SESSION = r"[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_KEY_ROUTES = (
    ({"GET"}, r"auth/me"),
    ({"GET"}, rf"projects/{_NAMESPACE}/(?:packages|package|versions|resolve)"),
    ({"GET"}, rf"projects/{_NAMESPACE}/versions/{_DIGEST}(?:/download|/blobs/{_DIGEST})?"),
    ({"POST"}, rf"projects/{_NAMESPACE}/uploads"),
    ({"GET", "PATCH", "PUT", "DELETE"}, rf"projects/{_NAMESPACE}/uploads/(?:{_SESSION})"),
    ({"GET"}, rf"projects/{_NAMESPACE}/cache/(?:resolve|archives/{_DIGEST})"),
    ({"POST"}, rf"projects/{_NAMESPACE}/cache/uploads"),
    ({"GET", "PATCH", "PUT", "DELETE"}, rf"projects/{_NAMESPACE}/cache/uploads/(?:{_SESSION})"),
)


def _key_route_allowed(method: str, path: str) -> bool:
    return any(method in methods and re.fullmatch(pattern, path) for methods, pattern in _KEY_ROUTES)
