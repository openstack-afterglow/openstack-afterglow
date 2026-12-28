"""Service proxy layer for routing Afterglow API calls to extracted services."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import ssl
from collections.abc import AsyncIterable, Awaitable, Callable
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit, urlunsplit

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from app.config import get_settings
from app.services import keystone
from app.services.lumen_ingress import attach_lumen_ingress
from app.services.service_authorization import authorize_service_request

if TYPE_CHECKING:
    import openstack

_logger = logging.getLogger(__name__)

EXCLUDED_RESPONSE_HEADERS: set[str] = {
    "content-length",
    "transfer-encoding",
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "upgrade",
    "x-lumen-ingress",
}

FORWARDED_REQUEST_HEADERS: tuple[str, ...] = (
    "idempotency-key",
    "last-event-id",
    "content-type",
    "accept",
    "range",
    "upload-offset",
    "upload-length",
    "upload-metadata",
    "tus-resumable",
    "upload-checksum",
    "content-length",
)


_SERVICE_OVERRIDE_FIELDS: dict[str, str] = {
    "waygate": "service_waygate_internal_url",
    "drover": "service_drover_internal_url",
    "lumen": "service_lumen_internal_url",
    "palimpsest": "service_palimpsest_internal_url",
}

_VERSION_SEGMENT_REGEX = re.compile(r"^v[0-9]+(?:\.[0-9]+)*$")


def join_version_aware_url(endpoint: str, request_path: str) -> str:
    """Append a relative API path while treating the endpoint version as authoritative."""
    parsed_endpoint = urlsplit(endpoint)
    if parsed_endpoint.scheme not in {"http", "https", "ws", "wss"} or not parsed_endpoint.netloc:
        raise ValueError("Endpoint URL must be absolute HTTP(S) or WebSocket URL")
    if parsed_endpoint.query or parsed_endpoint.fragment:
        raise ValueError("Endpoint URL cannot contain a query or fragment")

    parsed_request = urlsplit(request_path)
    if parsed_request.scheme or parsed_request.netloc:
        raise ValueError("Upstream request path must be relative")

    endpoint_segments = [segment for segment in parsed_endpoint.path.split("/") if segment]
    endpoint_has_version = any(_VERSION_SEGMENT_REGEX.fullmatch(segment) for segment in endpoint_segments)

    request_segments = [segment for segment in parsed_request.path.split("/") if segment]
    if endpoint_has_version and request_segments and _VERSION_SEGMENT_REGEX.fullmatch(request_segments[0]):
        request_segments = request_segments[1:]

    base_path = parsed_endpoint.path.rstrip("/")
    if request_segments:
        joined_path = f"{base_path}/{'/'.join(request_segments)}"
        if parsed_request.path.endswith("/"):
            joined_path += "/"
    elif parsed_request.path.endswith("/"):
        joined_path = f"{base_path}/"
    else:
        joined_path = base_path or "/"

    return urlunsplit(
        (
            parsed_endpoint.scheme,
            parsed_endpoint.netloc,
            joined_path,
            parsed_request.query,
            parsed_request.fragment,
        )
    )


def _append_query(url: str, query: str) -> str:
    if not query:
        return url
    parsed = urlsplit(url)
    merged_query = f"{parsed.query}&{query}" if parsed.query else query
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, merged_query, parsed.fragment))


def _configured_internal_endpoint(service_type: str) -> str | None:
    """Return a trusted deployment override, retaining catalog discovery by default."""
    field_name = _SERVICE_OVERRIDE_FIELDS.get(service_type)
    if field_name is None:
        return None
    endpoint = getattr(get_settings(), field_name, "")
    return endpoint or None


def _get_internal_endpoint(
    token: str, project_id: str, service_type: str, *, api_timeout: float | None = None, native_access=None
) -> str | None:
    """Resolve a service endpoint from the caller-scoped Keystone catalog."""
    if endpoint := _configured_internal_endpoint(service_type):
        return endpoint
    conn: openstack.connection.Connection | None = None
    connection_options = {"api_timeout": api_timeout} if api_timeout is not None else {}
    if native_access is not None:
        connection_options["native_access"] = native_access
    try:
        conn = (
            keystone.get_openstack_connection(token, project_id, **connection_options)
            if project_id
            else keystone.get_openstack_connection(token, "", system_scope=True, **connection_options)
        )
        endpoint = conn.session.get_endpoint(service_type=service_type, interface="internal")
        return endpoint.rstrip("/") if endpoint else None
    except Exception as exc:
        _logger.warning("Failed to resolve internal endpoint for %s: %s", service_type, exc)
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _get_service_internal_endpoint(service_type: str) -> str | None:
    """Resolve a service endpoint without trusting a machine bearer as Keystone auth."""
    if endpoint := _configured_internal_endpoint(service_type):
        return endpoint
    conn: openstack.connection.Connection | None = None
    try:
        conn = keystone.get_admin_project_connection()
        endpoint = conn.session.get_endpoint(service_type=service_type, interface="internal")
        return endpoint.rstrip("/") if endpoint else None
    except Exception as exc:
        _logger.warning("Failed to resolve service-account endpoint for %s: %s", service_type, exc)
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _forwarded_headers(request: Request) -> dict[str, str]:
    headers: dict[str, str] = {}
    for header_name in FORWARDED_REQUEST_HEADERS:
        value = request.headers.get(header_name)
        if value is not None:
            headers[header_name] = value
    return headers


_DROVER_APPLICATION_ERRORS = frozenset(
    {
        "application_template_not_found",
        "invalid_application_inputs",
        "application_minimum_nodes",
        "application_installation_not_found",
        "application_storage_unavailable",
        "cluster_not_found",
        "cluster_not_active",
        "application_already_installed",
        "application_not_failed",
        "application_installation_busy",
        "application_data_present",
        "application_external_custom_resources",
        "chart_checksum_mismatch",
        "chart_download_failed",
    }
)


async def _drover_application_error(upstream: httpx.Response) -> JSONResponse:
    # In particular, FastAPI/Pydantic validation errors may echo the submitted input.
    detail = "application_request_failed"
    try:
        body = bytearray()
        async for chunk in upstream.aiter_bytes(chunk_size=4096):
            body.extend(chunk)
            if len(body) > 16 * 1024:
                break
        else:
            payload = json.loads(body)
            code = payload.get("detail") if isinstance(payload, dict) else None
            if isinstance(code, str) and code in _DROVER_APPLICATION_ERRORS:
                detail = code
    except (ValueError, httpx.HTTPError):
        pass
    return JSONResponse(
        status_code=upstream.status_code, content={"detail": detail}, headers={"Cache-Control": "no-store"}
    )


async def _forward(
    service_type: str,
    request: Request,
    upstream_path: str,
    *,
    endpoint: str | None,
    headers: dict[str, str],
    read_timeout: float | None = None,
    content: AsyncIterable[bytes] | None = None,
    sensitive: bool = False,
) -> Response:
    if not endpoint:
        return JSONResponse(
            status_code=503,
            content={"detail": f"{service_type} 서비스를 사용할 수 없습니다"},
        )

    try:
        upstream_url = join_version_aware_url(endpoint, upstream_path)
    except ValueError:
        _logger.error("Invalid %s service endpoint configuration", service_type)
        return JSONResponse(
            status_code=503,
            content={"detail": f"{service_type} 서비스를 사용할 수 없습니다"},
        )
    upstream_url = _append_query(upstream_url, request.url.query)

    if content is None and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        content = request.stream()
    settings = get_settings()
    if service_type == "lumen" and "x-auth-token" in headers:
        attach_lumen_ingress(
            headers, secret=settings.service_lumen_ingress_secret, method=request.method, url=upstream_url
        )
    client = httpx.AsyncClient(
        timeout=httpx.Timeout(30.0, connect=5.0, read=read_timeout if read_timeout is not None else 30.0),
        verify=settings.ssl_verify,
    )
    try:
        outgoing = client.build_request(
            method=request.method,
            url=upstream_url,
            headers=headers,
            content=content,
        )
        upstream_response = await client.send(outgoing, stream=True)
    except Exception as exc:
        if service_type == "lumen" and upstream_path.startswith("/v1/admin/providers"):
            # Private URLs and transport exception text can contain credentials.
            _logger.warning("Upstream proxy request to lumen provider administration failed")
        elif service_type == "lumen":
            # Paths, queries, and transport errors can contain private note data or ingress proof.
            _logger.warning("Upstream proxy request to Lumen failed")
        elif sensitive:
            _logger.warning("Upstream proxy request to %s private route failed", service_type)
        else:
            _logger.warning("Upstream proxy request to %s failed: %s", upstream_url, exc)
        await client.aclose()
        return JSONResponse(
            status_code=503,
            content={"detail": f"{service_type} 서비스를 사용할 수 없습니다"},
        )

    private_drover = sensitive and service_type == "drover"
    if private_drover and not upstream_response.is_success:
        try:
            return await _drover_application_error(upstream_response)
        finally:
            await upstream_response.aclose()
            await client.aclose()

    raw_headers = [
        (name.lower().encode("latin-1"), value.encode("latin-1"))
        for name, value in upstream_response.headers.multi_items()
        if name.lower() not in EXCLUDED_RESPONSE_HEADERS and not (private_drover and name.lower() == "cache-control")
    ]

    if private_drover:
        raw_headers.append((b"cache-control", b"no-store"))

    async def stream_content():
        try:
            async for chunk in upstream_response.aiter_raw():
                yield chunk
        except Exception:
            if not private_drover:
                raise
            # Never surface raw transport errors from a request carrying application inputs.
            _logger.warning("Upstream private Drover response ended unexpectedly")
        finally:
            await upstream_response.aclose()
            await client.aclose()

    response = StreamingResponse(stream_content(), status_code=upstream_response.status_code)
    response.raw_headers = raw_headers
    return response


async def proxy(
    service_type: str,
    request: Request,
    upstream_path: str,
    *,
    read_timeout: float | None = None,
    prepare_body: Callable[[Request], Awaitable[AsyncIterable[bytes]]] | None = None,
    sensitive: bool = False,
    forward_headers: tuple[str, ...] = (),
) -> Response:
    """Proxy a browser request using its validated caller-scoped Keystone token.

    ``forward_headers`` names extra request headers that only this route passes upstream.
    """
    token_info = getattr(request.state, "token_info", None)
    token = token_info.get("token") if token_info else None
    logical_project_id = token_info.get("project_id") if token_info else None
    if not token or not logical_project_id:
        raise HTTPException(status_code=401, detail="인증이 필요합니다")
    await authorize_service_request(service_type, request, upstream_path)
    if service_type == "drover" and upstream_path.rstrip("/") == "/v1/clusters/async" and request.method == "POST":
        # Inspect only after scope authorization; Request.stream() replays the original bytes.
        try:
            body = await request.json()
            sensitive = sensitive or not isinstance(body, dict) or "application_template" in body
        except (UnicodeError, ValueError):
            sensitive = True
    content = await prepare_body(request) if prepare_body is not None else None

    connection_project_id = token_info.get("connection_project_id", logical_project_id)

    endpoint = await asyncio.to_thread(_get_internal_endpoint, token, connection_project_id, service_type)
    headers = _forwarded_headers(request)
    for name in forward_headers:
        if (value := request.headers.get(name)) is not None:
            headers[name] = value
    headers["x-auth-token"] = token
    headers["x-project-id"] = connection_project_id
    if logical_project_id != connection_project_id:
        headers["x-target-project-id"] = logical_project_id
    return await _forward(
        service_type,
        request,
        upstream_path,
        endpoint=endpoint,
        headers=headers,
        read_timeout=read_timeout,
        content=content,
        sensitive=sensitive,
    )


async def get_json(service_type: str, request: Request, upstream_path: str) -> Any:
    """Fetch a small authenticated JSON document from an extracted service."""
    token_info = getattr(request.state, "token_info", None)
    token = token_info.get("token") if token_info else None
    logical_project_id = token_info.get("project_id") if token_info else None
    if not token or not logical_project_id:
        raise HTTPException(status_code=401, detail="인증이 필요합니다")
    await authorize_service_request(service_type, request, upstream_path)

    connection_project_id = token_info.get("connection_project_id", logical_project_id)

    endpoint = await asyncio.to_thread(_get_internal_endpoint, token, connection_project_id, service_type)
    if not endpoint:
        raise HTTPException(status_code=503, detail=f"{service_type} 서비스를 사용할 수 없습니다")

    try:
        upstream_url = join_version_aware_url(endpoint, upstream_path)
    except ValueError as exc:
        _logger.error("Invalid %s service endpoint configuration", service_type)
        raise HTTPException(status_code=503, detail=f"{service_type} 서비스를 사용할 수 없습니다") from exc
    upstream_url = _append_query(upstream_url, request.url.query)

    headers = _forwarded_headers(request)
    headers["x-auth-token"] = token
    headers["x-project-id"] = connection_project_id
    if logical_project_id != connection_project_id:
        headers["x-target-project-id"] = logical_project_id
    settings = get_settings()
    if service_type == "lumen":
        attach_lumen_ingress(headers, secret=settings.service_lumen_ingress_secret, method="GET", url=upstream_url)
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=5.0),
            verify=settings.ssl_verify,
        ) as client:
            response = await client.get(upstream_url, headers=headers)
    except Exception as exc:
        if service_type == "lumen":
            _logger.warning("Upstream JSON request to Lumen failed")
        else:
            _logger.warning("Upstream JSON request to %s failed: %s", upstream_url, exc)
        raise HTTPException(status_code=503, detail=f"{service_type} 서비스를 사용할 수 없습니다") from exc

    if response.status_code >= 400:
        try:
            payload = response.json()
            detail = payload.get("detail") if isinstance(payload, dict) else None
        except ValueError:
            detail = None
        raise HTTPException(
            status_code=response.status_code,
            detail=detail or f"{service_type} 요청에 실패했습니다",
        )
    try:
        return response.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=f"{service_type} 응답 형식이 잘못되었습니다") from exc


class NativePolicyError(HTTPException):
    """Failed native policy read. The HTTP status keeps its existing consumer meaning; the reason names the raise site."""

    def __init__(self, status_code: int, reason: str, detail: str = "Native service policy is unavailable") -> None:
        super().__init__(status_code=status_code, detail=detail)
        self.reason = reason


async def get_policy_capabilities(service_type: str, token_info: dict, *, timeout: float | None = None) -> dict:
    """Read current operator-policy decisions using the original native subject.

    This transport must not recurse through browser action authorization or
    exchange a package subject token. Native services own policy evaluation.
    """
    from app.services.service_permissions import SERVICE_CAPABILITIES

    if service_type not in SERVICE_CAPABILITIES:
        raise NativePolicyError(403, "policy_local_guard", "Unknown service policy")
    token = token_info.get("token")
    project_id = token_info.get("project_id")
    connection_project = token_info.get("connection_project_id", project_id)
    if not token or not project_id:
        raise NativePolicyError(401, "policy_local_guard", "Authentication required")
    if connection_project != project_id and token_info.get("_live_system_admin") is not True:
        raise NativePolicyError(403, "policy_local_guard", "Original subject and target project disagree")
    settings = get_settings()
    if service_type == "palimpsest":
        endpoint = _package_endpoint(_configured_internal_endpoint(service_type))
        verify = ssl.create_default_context(cafile=settings.os_cacert or None)
    else:
        options = {"native_access": token_info["_native_access"]} if "_native_access" in token_info else {}
        if timeout is None:
            endpoint = await asyncio.to_thread(
                _get_internal_endpoint, token, connection_project, service_type, **options
            )
        else:
            from app.services.mcp_control_plane.sdk import run_sdk

            # Preview alone opts into a bounded transport and owned thread drain.
            # Ordinary browser/runtime policy consumers retain their existing limits.
            endpoint = await run_sdk(
                _get_internal_endpoint, token, connection_project, service_type, api_timeout=timeout, **options
            )
        verify = settings.ssl_verify
    if not endpoint:
        raise NativePolicyError(503, "policy_unreachable")
    try:
        url = join_version_aware_url(endpoint, "/v1/policy/capabilities")
    except ValueError as exc:
        raise NativePolicyError(503, "policy_unreachable") from exc
    headers = {"x-auth-token": token, "x-project-id": connection_project, "accept": "application/json"}
    if connection_project != project_id:
        headers["x-target-project-id"] = project_id
    if service_type == "lumen":
        attach_lumen_ingress(headers, secret=settings.service_lumen_ingress_secret, method="GET", url=url)
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout if timeout is not None else 30.0, connect=min(timeout or 5.0, 5.0)),
            verify=verify,
            follow_redirects=False,
        ) as client:
            response = await client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        raise NativePolicyError(503, "policy_unreachable") from exc
    if response.status_code != 200:
        code = response.status_code
        if code == 401:
            raise NativePolicyError(401, "policy_unauthorized")
        if code == 403:
            raise NativePolicyError(403, "policy_forbidden")
        raise NativePolicyError(503, "policy_not_found" if code == 404 else "policy_upstream_error")
    try:
        payload = response.json()
    except ValueError as exc:
        raise NativePolicyError(502, "policy_invalid_response", "Invalid native policy response") from exc
    known = frozenset(SERVICE_CAPABILITIES[service_type])
    if service_type == "palimpsest" and isinstance(payload, dict) and "capabilities" not in payload:
        payload = _palimpsest_capabilities(payload)
    if (
        not isinstance(payload, dict)
        or payload.get("service") != service_type
        or not isinstance(payload.get("capabilities"), list)
        or any(not isinstance(leaf, str) or leaf not in known for leaf in payload["capabilities"])
        or not isinstance(payload.get("actions"), list)
        or any(not isinstance(action, str) or not action for action in payload["actions"])
    ):
        raise NativePolicyError(502, "policy_invalid_response", "Invalid native policy response")
    return payload


# Palimpsest 0.3.13+ reports only native actions (role-based policy, no service
# roles). Each capability leaf is granted by exactly the action it used to imply.
_PALIMPSEST_ACTION_CAPABILITIES = {
    "packages:inventory": "palimpsest-inventory_reader",
    "packages:read": "palimpsest-download_user",
    "packages:write": "palimpsest-publish_editor",
    "keys:issue": "palimpsest-keys_editor",
    "keys:revoke": "palimpsest-keys_admin",
}


def _palimpsest_capabilities(payload: dict) -> dict:
    actions = payload.get("actions")
    if not isinstance(actions, list):
        return payload
    leaves = {
        _PALIMPSEST_ACTION_CAPABILITIES[action]
        for action in actions
        if isinstance(action, str) and action in _PALIMPSEST_ACTION_CAPABILITIES
    }
    return {**payload, "capabilities": sorted(leaves)}


async def resolve_service_endpoint(service_type: str) -> str | None:
    """Resolve an internal catalog endpoint with Afterglow's service credentials."""
    return await asyncio.to_thread(_get_service_internal_endpoint, service_type)


async def proxy_passthrough(
    service_type: str,
    request: Request,
    upstream_path: str,
    *,
    forward_cookie: bool = False,
) -> Response:
    """Proxy a machine-authenticated route without interpreting its bearer token.

    The service-account catalog resolves the endpoint. ``Authorization`` is forwarded
    verbatim so the extracted service remains the sole authority for machine tokens.
    A browser cookie is forwarded only when the caller opts into a cookie-bound flow.
    """
    endpoint = await resolve_service_endpoint(service_type)
    headers = _forwarded_headers(request)
    authorization = request.headers.get("authorization")
    if authorization is not None:
        headers["authorization"] = authorization
    if forward_cookie:
        cookie = request.headers.get("cookie")
        if cookie is not None:
            headers["cookie"] = cookie
    from app.rate_limit import _get_real_ip

    headers["X-Forwarded-For"] = _get_real_ip(request)
    return await _forward(service_type, request, upstream_path, endpoint=endpoint, headers=headers)


async def proxy_unauthenticated(service_type: str, request: Request, upstream_path: str) -> Response:
    """Proxy an unauthenticated browser route without requiring a Keystone token."""
    endpoint = await resolve_service_endpoint(service_type)
    headers = _forwarded_headers(request)
    from app.rate_limit import _get_real_ip

    headers["X-Forwarded-For"] = _get_real_ip(request)
    return await _forward(service_type, request, upstream_path, endpoint=endpoint, headers=headers)


def _package_endpoint(endpoint: str | None) -> str:
    if not endpoint:
        raise HTTPException(status_code=503, detail="Palimpsest Hub route is not configured")
    parsed = urlsplit(endpoint)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise HTTPException(status_code=503, detail="Palimpsest Hub route is invalid")
    return endpoint


async def package_member_request(
    request: Request,
    upstream_path: str,
    *,
    method: str = "GET",
    query: dict[str, str] | None = None,
    stream: bool = False,
    forward_body: bool = False,
) -> Response:
    """Original-subject package control/read transport, with no JWT upstream."""
    info = getattr(request.state, "token_info", None) or {}
    if not info.get("token") or not info.get("project_id"):
        raise HTTPException(status_code=401, detail="Authentication required")
    connection_project_id = info.get("connection_project_id", info["project_id"])
    if connection_project_id != info["project_id"] and info.get("_live_system_admin") is not True:
        raise HTTPException(status_code=403, detail="Original subject and target project disagree")
    # Same trusted configured Hub as the key gateway; never catalog discovery,
    # which would re-authenticate (exchange) the original subject token.
    endpoint = _package_endpoint(_configured_internal_endpoint("palimpsest"))
    headers = {"x-auth-token": info["token"], "x-project-id": connection_project_id, "accept": "application/json"}
    if info["project_id"] != connection_project_id:
        headers["x-target-project-id"] = info["project_id"]
    if forward_body and request.headers.get("content-type"):
        headers["content-type"] = request.headers["content-type"]
    if stream and request.headers.get("range"):
        headers["range"] = request.headers["range"]
    return await _package_request(
        request,
        upstream_path,
        endpoint=endpoint,
        headers=headers,
        method=method,
        query=query,
        stream=stream,
        forward_body=forward_body,
    )


async def package_key_proxy(request: Request, upstream_path: str) -> Response:
    """Preserve the key and optional project assertion for Hub validation; never exchange credentials."""
    project_ids = request.headers.getlist("x-project-id")
    if len(project_ids) > 1:
        raise HTTPException(status_code=401, detail="Ambiguous project identity")
    endpoint = _package_endpoint(_configured_internal_endpoint("palimpsest"))
    headers = _forwarded_headers(request)
    headers["authorization"] = request.headers["authorization"]
    if project_ids:
        headers["x-project-id"] = project_ids[0]
    return await _package_request(
        request,
        upstream_path,
        endpoint=endpoint,
        headers=headers,
        method=request.method,
        query=list(request.query_params.multi_items()),
        stream=True,
        forward_body=True,
    )


async def _package_request(
    request: Request,
    upstream_path: str,
    *,
    endpoint: str,
    headers: dict[str, str],
    method: str,
    query: dict[str, str] | list[tuple[str, str]] | None,
    stream: bool,
    forward_body: bool,
    json_body: dict | None = None,
) -> Response:
    try:
        url = join_version_aware_url(endpoint, upstream_path)
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="Palimpsest Hub route is invalid") from exc
    client = None
    upstream = None
    handed_off = False
    try:
        # Native package TLS verification is mandatory, even when OpenStack is insecure.
        context = ssl.create_default_context(cafile=get_settings().os_cacert or None)
        client = httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=5.0), verify=context, follow_redirects=False)
        outgoing = client.build_request(
            method,
            url,
            headers=headers,
            params=query,
            content=request.stream() if forward_body and method in {"POST", "PUT", "PATCH", "DELETE"} else None,
            json=json_body,
        )
        upstream = await client.send(outgoing, stream=True)
        if 300 <= upstream.status_code < 400:
            raise HTTPException(status_code=503, detail="Palimpsest Hub redirects are forbidden")
        response_headers = {
            name: value
            for name, value in upstream.headers.items()
            if name.lower() not in EXCLUDED_RESPONSE_HEADERS | {"set-cookie", "location", "content-encoding"}
        }
        response_headers["cache-control"] = "private, no-store"
        if stream:

            async def chunks():
                try:
                    async for chunk in upstream.aiter_bytes():
                        yield chunk
                finally:
                    await upstream.aclose()
                    await client.aclose()

            response = StreamingResponse(chunks(), status_code=upstream.status_code, headers=response_headers)
            handed_off = True
            return response
        body = bytearray()
        async for chunk in upstream.aiter_bytes():
            body.extend(chunk)
            if len(body) > 8 * 1024 * 1024:
                raise HTTPException(status_code=503, detail="Palimpsest Hub response exceeds control bounds")
        return Response(bytes(body), status_code=upstream.status_code, headers=response_headers)
    except HTTPException:
        raise
    except Exception as exc:
        # Never log the URL, body or exception: an upstream error can carry credentials.
        raise HTTPException(status_code=503, detail="Palimpsest Hub is unavailable") from exc
    finally:
        if not handed_off:
            if upstream is not None:
                await upstream.aclose()
            if client is not None:
                await client.aclose()
