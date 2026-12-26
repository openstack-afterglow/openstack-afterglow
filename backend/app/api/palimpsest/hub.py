"""BFF Proxy router for extracted Palimpsest Hub service routes."""

import re
from collections.abc import AsyncIterator
from functools import partial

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
    "GET": ((re.compile(rf"image-jobs(?:/{_UUID})?|instance-options|instances(?:/{_UUID}(?:/connection)?)?"), None),),
    "POST": (
        (re.compile(r"registry-imports"), 8 * 1024),
        (re.compile(r"dockerfile-builds"), 2 * 1024 * 1024),
        (re.compile(r"git-builds"), 64 * 1024),
        # Hub bounds decoded instance fields, but not the raw JSON transport body.
        (re.compile(r"instances"), 256 * 1024),
        (re.compile(rf"instances/{_UUID}/advance"), 1024),
        (re.compile(rf"instances/{_UUID}/(?:stop|resume|lifecycle/renew)"), 0),
    ),
    "DELETE": ((re.compile(rf"instances/{_UUID}|image-jobs/{_UUID}"), 0),),
}
_NO_STORE = {"cache-control": "private, no-store"}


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

    private = path.partition("/")[0] in {"instance-options", "instances", "image-jobs"}
    upstream_path = "/v1/" if not path else f"/v1/{path}"
    try:
        await resolve_token_info(request, authorization=authorization, x_project_id=request.headers.get("x-project-id"))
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
