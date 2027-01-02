# ---------------------------------------------------------------------------
# Shared API / worker structured logging
# ---------------------------------------------------------------------------
import logging
import os

from app.utils import structured_logging

structured_logging.setup_logging(entrypoint="api")
_logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Import 프로파일링 — 로거 설정 전에 실행되므로 print 대신 리스트에 기록
# ---------------------------------------------------------------------------
import time as _time

_t0 = _time.perf_counter()
_import_times: list[tuple[str, float]] = []


def _mark(label: str) -> None:
    _logger.info("imported %s at %.3fs", label, _time.perf_counter() - _t0)
    _import_times.append((label, _time.perf_counter()))


# ---------------------------------------------------------------------------
# stdlib
# ---------------------------------------------------------------------------
import asyncio
import re
import time

_mark("stdlib")

# ---------------------------------------------------------------------------
# 프레임워크 (fastapi, slowapi)
# ---------------------------------------------------------------------------
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler as _default_http_handler
from fastapi.exception_handlers import request_validation_exception_handler as _default_validation_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

_mark("fastapi")

# ---------------------------------------------------------------------------
# app.api.common
# ---------------------------------------------------------------------------
from app.api.common import (
    announcements_router,
    dashboard_router,
    grafana_auth_router,
    libraries_router,
    metrics_router,
    sd_targets_router,
    site_router,
    tutorial_status_router,
    user_dashboard_router,
)
from app.api.common.experience import router as experience_router
from app.api.common.interactions import router as interactions_router
from app.api.common.lumen_installers import build_installer_router
from app.api.common.metrics import record_request as _record_request
from app.services.gpu_installer import public_origin
from app.services.gpu_resident_resize import guard_resources

_mark("api.common")

# ---------------------------------------------------------------------------
# app.api.compute
# ---------------------------------------------------------------------------
from app.api.compute import (
    flavors_router,
    images_router,
    instance_health_router,
    instance_metrics_router,
    instances_router,
    keypairs_router,
)
from app.api.compute.gpu_reservations import router as gpu_reservations_router
from app.api.compute.gpu_server_setup import public_router as gpu_server_setup_router

_mark("api.compute")

# ---------------------------------------------------------------------------
# app.api.container
# ---------------------------------------------------------------------------
from app.api.container import clusters_router

_mark("api.container")
from app.api.common.traffic_analytics import (
    admin_router as admin_traffic_router,
)
from app.api.common.traffic_analytics import (
    ingest_router as traffic_ingest_router,
)

# ---------------------------------------------------------------------------
# app.api.identity (admin, auth, sub-routers)
# ---------------------------------------------------------------------------
from app.api.identity import admin_router, auth_router, mcp_access_router
from app.api.identity.account_recovery import router as account_recovery_router
from app.api.identity.admin_activity import router as admin_activity_router
from app.api.identity.admin_announcements import router as admin_announcements_router
from app.api.identity.admin_backup_account import router as admin_backup_account_router
from app.api.identity.admin_credentials import router as admin_credentials_router
from app.api.identity.admin_dashboard import router as admin_dashboard_router
from app.api.identity.admin_experience import router as admin_experience_router
from app.api.identity.admin_flavors import router as admin_flavors_router
from app.api.identity.admin_gpu import router as admin_gpu_router
from app.api.identity.admin_host_health import router as admin_host_health_router
from app.api.identity.admin_host_providers import router as admin_host_providers_router
from app.api.identity.admin_host_sensors import router as admin_host_sensors_router
from app.api.identity.admin_identity import router as admin_identity_router
from app.api.identity.admin_images import router as admin_images_router
from app.api.identity.admin_infrastructure_topology import router as admin_infrastructure_topology_router
from app.api.identity.admin_instances import router as admin_instances_router
from app.api.identity.admin_mail_delivery import router as admin_mail_delivery_router
from app.api.identity.admin_mail_settings import router as admin_mail_settings_router
from app.api.identity.admin_notion import router as admin_notion_router
from app.api.identity.admin_orphans import router as admin_orphans_router
from app.api.identity.admin_password_reset import router as admin_password_reset_router
from app.api.identity.admin_physical_paths import router as admin_physical_paths_router
from app.api.identity.admin_resource_details import router as admin_resource_details_router
from app.api.identity.admin_resource_policies import router as admin_resource_policies_router
from app.api.identity.admin_secrets import router as admin_secrets_router
from app.api.identity.admin_services import router as admin_services_router
from app.api.identity.admin_telemetry import router as admin_telemetry_router
from app.api.identity.admin_worker_runtime import router as admin_worker_runtime_router
from app.api.identity.compute_pools import router as compute_pools_router
from app.api.identity.domain_auth import iam_router as domain_policy_router
from app.api.identity.domain_auth import public_router as domain_auth_router
from app.api.identity.domain_quotas import router as domain_quotas_router
from app.api.identity.domains import router as admin_domains_router
from app.api.identity.enrollment_policy import router as enrollment_policy_router
from app.api.identity.gpu_quota_requests import router as gpu_quota_requests_router
from app.api.identity.iam import router as iam_router
from app.api.identity.login_monitoring import router as login_monitoring_router
from app.api.identity.managed_flavors import router as managed_flavors_router
from app.api.identity.onboarding import router as onboarding_router
from app.api.identity.organization_bindings import router as organization_bindings_router
from app.api.identity.profile import router as profile_router
from app.api.identity.profile_activity import router as profile_activity_router
from app.api.identity.profile_locale import router as profile_locale_router
from app.api.identity.profile_mail import router as profile_mail_router
from app.api.identity.profile_password import admin_router as admin_profile_password_router
from app.api.identity.profile_password import router as profile_password_router
from app.api.identity.projects import router as projects_router
from app.api.identity.second_factor import admin_router as admin_second_factor_router
from app.api.identity.second_factor import router as second_factor_router
from app.api.identity.second_factor_policy import router as second_factor_policy_router
from app.api.identity.self_credentials import admin_router as admin_self_credentials_router
from app.api.identity.self_credentials import router as self_credentials_router
from app.api.identity.vpn_reserved_ranges import router as vpn_reserved_ranges_router
from app.api.mcp import auth_router as mcp_oauth_router
from app.api.mcp import root_router as mcp_root_router
from app.api.mcp import router as mcp_router
from app.api.mcp_lumen import router as mcp_lumen_router
from app.api.monitoring.host_observations import HostObservationBodyLimit
from app.api.monitoring.host_observations import router as host_observations_router
from app.api.monitoring.network_traffic import admin_router as admin_network_traffic_router
from app.api.monitoring.network_traffic import node_router as network_traffic_node_router
from app.api.monitoring.network_traffic import router as network_traffic_router
from app.api.union.layer_ops import router as admin_libraries_router
from app.middleware.experience import ExperienceMiddleware
from app.middleware.traffic_analytics import TrafficAnalyticsMiddleware
from app.services.mcp_control_plane.transport import (
    install_mcp_route,
    mcp_paths,
    start_mcp_transport,
    stop_mcp_transport,
)

_mark("api.identity")

# ---------------------------------------------------------------------------
# Network and storage APIs
# ---------------------------------------------------------------------------
from app.api.network import (
    loadbalancers_router,
    networks_router,
    routers_router,
    security_groups_router,
)
from app.api.storage import (
    file_storage_router,
    security_services_router,
    share_networks_router,
    share_snapshots_router,
    volume_backups_router,
    volume_snapshots_router,
    volumes_router,
)

_mark("api.k3s_network_storage")

# ---------------------------------------------------------------------------
# 기타 앱 유틸리티
# ---------------------------------------------------------------------------
from app.api.deps import get_token_info
from app.rate_limit import limiter
from app.utils import request_phases
from app.utils.request_logging import ProbeCompletionLogMiddleware, is_successful_probe, log_request
from app.utils.version import read_app_version

_mark("misc")


# ---------------------------------------------------------------------------
# Import 프로파일링 결과 출력 (로거가 준비된 시점에 1회)
# ---------------------------------------------------------------------------
_prev = _t0
_profile: dict[str, float] = {}
for _label, _ts in _import_times:
    _profile[_label] = round((_ts - _prev) * 1000, 1)
    _prev = _ts
_profile["total"] = round((_prev - _t0) * 1000, 1)
_logger.info("import-profile", extra={"import_ms": _profile})
del _prev, _label, _ts, _profile  # 모듈 네임스페이스 정리

_is_production = os.environ.get("AFTERGLOW_ENV", "development") == "production"


app = FastAPI(
    title="Afterglow",
    description="OpenStack VM 배포 + OverlayFS 마운트 웹 플랫폼",
    version=read_app_version(),
    docs_url=None if _is_production else "/docs",
    redoc_url=None if _is_production else "/redoc",
    openapi_url=None if _is_production else "/openapi.json",
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
install_mcp_route(app)


@app.exception_handler(RequestValidationError)
async def creation_validation_exception_handler(request: Request, exc: RequestValidationError):
    """Keep creation passwords and credential secrets out of validation responses."""
    path = request.url.path.rstrip("/")
    if any(path == base or path.startswith(base + "/") for base in ("/api/v1/auth", "/api/v1/iam")):
        return JSONResponse(
            status_code=422, content={"detail": "identity_invalid_input"}, headers={"Cache-Control": "no-store"}
        )
    if path.startswith(("/api/v1/monitoring/host-observations/", "/api/v1/monitoring/network-traffic/")):
        return JSONResponse(
            status_code=422, content={"detail": "observation_validation_failed"}, headers={"Cache-Control": "no-store"}
        )
    sensitive_credential = request.method in {"POST", "PUT", "PATCH"} and any(
        path == base or path.startswith(base + "/")
        for base in (
            "/api/v1/admin/application-credentials",
            "/api/v1/admin/user-credentials",
            "/api/v1/admin/users",
            "/api/v1/profile/password",
            "/api/v1/admin/email",
        )
    )
    sensitive_creation = (
        request.method == "POST"
        and path
        in {
            "/api/v1/instances",
            "/api/v1/instances/async",
            "/api/v1/gpu-reservations",
            "/api/v1/gpu-reservations/keys",
            "/api/v1/admin/instances/async",
        }
    ) or (
        request.method in {"POST", "PUT"}
        and (path == "/api/v1/gpu-reservations/resident" or path.startswith("/api/v1/gpu-reservations/resident/"))
    )
    if not (sensitive_creation or sensitive_credential):
        return await _default_validation_handler(request, exc)
    # Pydantic hide_input_in_errors protects str(exc), not errors(). FastAPI's
    # default handler encodes raw input (including the whole body on model errors)
    # and ctx; omit both for every error, not just those located at admin_pass.
    detail = [{"type": error["type"], "loc": error["loc"], "msg": error["msg"]} for error in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": detail}, headers={"Cache-Control": "no-store"})


@app.exception_handler(HTTPException)
async def sanitized_http_exception_handler(request: Request, exc: HTTPException):
    """Return safe 5xx details; log structural diagnostics, never exception text."""
    # Audit only server-owned structural classifications, never public detail:
    # even a 4xx message can contain an upstream credential or attempted username.
    request.state.audit_error_code = f"http_{exc.status_code}"
    if exc.status_code >= 500:
        _logger.error(
            "HTTP error",
            exc_info=(type(exc), exc, exc.__traceback__),
            extra={"status": exc.status_code, "method": _safe_method(request.method), "path": _route_template(request)},
        )
        detail = exc.detail if getattr(exc, "_afterglow_safe_public_detail", False) else "내부 서버 오류"
        # Preserve only the route's explicit privacy policy, not arbitrary
        # upstream/authentication headers carried by an HTTPException.
        no_store = any(
            name.lower() == "cache-control" and value == "no-store" for name, value in (exc.headers or {}).items()
        )
        headers = {"Cache-Control": "no-store"} if no_store else None
        return JSONResponse(status_code=exc.status_code, content={"detail": detail}, headers=headers)
    if exc.status_code == 400:
        _logger.warning(
            "HTTP error",
            exc_info=(type(exc), exc, exc.__traceback__),
            extra={"status": 400, "method": _safe_method(request.method), "path": _route_template(request)},
        )
    return await _default_http_handler(request, exc)


try:
    from starlette.requests import ClientDisconnect as _ClientDisconnect
except ImportError:  # pragma: no cover - older starlette
    _ClientDisconnect = None  # type: ignore[assignment]


if _ClientDisconnect is not None:

    @app.exception_handler(_ClientDisconnect)
    async def client_disconnect_handler(request: Request, exc):  # type: ignore[no-untyped-def]
        """클라이언트가 multipart body 수신 도중 연결을 끊은 경우.

        이 시점에는 endpoint 함수가 아직 호출되지 않아 자체 cancel 로깅이
        남지 않으므로 여기서 명시적으로 기록한다. 클라는 이미 disconnect 라
        응답은 도달하지 않지만 access log 분류용으로 499 반환.
        """
        _logger.info(
            "client disconnect", extra={"method": _safe_method(request.method), "path": _route_template(request)}
        )
        return JSONResponse(status_code=499, content={"detail": "클라이언트 연결 종료"})


from app.services.activity import _audit_ctx, service_for_resource
from app.services.activity import record as _record_activity
from app.services.activity import record_request_observations as _record_request_observations


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """처리되지 않은 예외를 로그에 기록하고 500을 반환."""
    _logger.error(
        "Unhandled exception",
        exc_info=(type(exc), exc, exc.__traceback__),
        extra={
            "method": _safe_method(request.method),
            "path": _route_template(request),
            "error_type": type(exc).__name__,
        },
    )
    return JSONResponse(status_code=500, content={"detail": "내부 서버 오류"})


# 보안 응답 헤더: API 서버이므로 제한적 CSP 적용
# ---------------------------------------------------------------------------
# CRUD 자동 로깅: path prefix → resource_type allowlist 레지스트리
# ---------------------------------------------------------------------------
# 긴 prefix 를 먼저 두어 longest-prefix 매칭이 단순 순회로 동작하도록 정렬.
# 등록되지 않은 경로는 자동 로깅 제외 (allowlist 방식 — denylist 누락 위험 없음).
_AUDIT_PREFIX_MAP: list[tuple[str, str]] = [
    ("/api/v1/gpu-reservations/settings/booking-quota/users", "gpu_booking_quota_user"),
    ("/api/v1/gpu-reservations/settings/booking-quota", "gpu_booking_quota_domain"),
    ("/api/v1/chat/admin/providers", "llm_provider"),
    ("/api/v1/chat/admin/domain-pools", "chat_domain_pool"),
    ("/api/v1/chat/admin/title-model", "llm_model"),
    ("/api/v1/chat/admin/memory-model", "llm_model"),
    ("/api/v1/chat/admin/models", "llm_model"),
    ("/api/v1/chat/admin/mcp-servers", "chat_mcp_server"),
    ("/api/v1/chat/admin/mcp-registry", "chat_mcp_connection"),
    ("/api/v1/chat/admin/custom-tools", "chat_custom_tool"),
    ("/api/v1/chat/code-workspaces", "chat_code_workspace"),
    ("/api/v1/chat/git-credentials", "chat_git_credential"),
    ("/api/v1/chat/agents", "chat_agent"),
    ("/api/v1/chat/workspaces", "chat_workspace"),
    ("/api/v1/chat/memories", "chat_memory"),
    ("/api/v1/chat/vault/notes", "chat_vault_note"),
    ("/api/v1/chat/vault", "chat_vault_note"),
    ("/api/v1/chat/conversations", "chat_conversation"),
    ("/api/v1/chat/mcp-servers", "chat_mcp_server"),
    ("/api/v1/chat/mcp-connections", "chat_mcp_connection"),
    ("/api/v1/chat/domains", "chat_mcp_connection"),
    ("/api/v1/chat/custom-tools", "chat_custom_tool"),
    ("/api/v1/chat/service-keys", "chat_service_key"),
    ("/api/v1/chat/domain-pool", "chat_domain_pool"),
    ("/api/v1/chat/api-keys", "chat_api_key"),
    ("/api/v1/chat/runs", "chat_run"),
    ("/api/v1/chat/assets", "chat_asset"),
    ("/api/v1/chat/temp-threads", "chat_temp_thread"),
    ("/api/v1/auth/mcp-oauth/grants", "mcp_grant"),
    ("/api/v1/auth/mcp-tokens", "mcp_grant"),
    ("/api/v1/volumes/backups", "volume_backup"),
    ("/api/v1/admin/announcements", "announcement"),
    ("/api/v1/admin/gpu-quota-requests", "gpu_quota_request"),
    ("/api/v1/iam/gpu-quota-requests", "gpu_quota_request"),
    ("/api/v1/volume-snapshots", "volume_snapshot"),
    ("/api/v1/share-snapshots", "share_snapshot"),
    ("/api/v1/share-networks", "share_network"),
    ("/api/v1/security-services", "security_service"),
    ("/api/v1/security-groups", "security_group"),
    ("/api/v1/secret-containers", "secret_container"),
    ("/api/v1/secret-orders", "secret_order"),
    ("/api/v1/database-instances", "database"),
    ("/api/v1/admin/worker-runtime", "worker_runtime"),
    ("/api/v1/admin/resource-policies", "resource_policy"),
    ("/api/v1/admin/libraries", "union_layer"),
    ("/api/v1/admin/palimpsest/image-quota", "palimpsest_image_quota"),
    ("/api/v1/admin/palimpsest", "palimpsest_layer"),
    ("/api/v1/palimpsest/package-keys", "palimpsest_package_key"),
    ("/api/v1/palimpsest/packages", "palimpsest_package"),
    ("/api/v1/palimpsest", "palimpsest_layer"),
    ("/api/v1/admin/images", "image"),
    ("/api/v1/admin/instances", "instance"),
    ("/api/v1/admin/file-storage", "file_storage"),
    ("/api/v1/admin/loadbalancers", "load_balancer"),
    ("/api/v1/admin/database-instances", "database"),
    ("/api/v1/admin/hypervisors", "hypervisor"),
    ("/api/v1/admin/volumes", "volume"),
    ("/api/v1/admin/networks", "network"),
    ("/api/v1/admin/floating-ips", "floating_ip"),
    ("/api/v1/admin/flavors", "flavor"),
    ("/api/v1/admin/application-credentials", "application_credential"),
    ("/api/v1/admin/user-credentials", "user_credential"),
    ("/api/v1/admin/users", "user"),
    ("/api/v1/admin/projects", "project"),
    ("/api/v1/admin/domains", "domain"),
    ("/api/v1/admin/enrollment-policy", "enrollment_policy"),
    ("/api/v1/admin/signup-requests", "signup_request"),
    ("/api/v1/iam/login-policy", "domain_login_policy"),
    ("/api/v1/iam/vpn-reserved-ranges", "domain_vpn_reserved_ranges"),
    ("/api/v1/iam/providers", "domain_provider"),
    ("/api/v1/iam/invitations", "invitation"),
    ("/api/v1/iam/users", "user"),
    ("/api/v1/iam/projects", "project"),
    ("/api/v1/waygate/servers", "waygate_server"),
    ("/api/v1/loadbalancers", "load_balancer"),
    ("/api/v1/k3s/clusters", "container_cluster"),
    ("/api/v1/file-storage", "file_storage"),
    ("/api/v1/object-storage", "object_storage"),
    ("/api/v1/instances/cloud-init", "cloud_init_snippet"),
    ("/api/v1/instances", "instance"),
    ("/api/v1/gpu-reservations", "gpu_reservation"),
    ("/api/v1/keypairs", "keypair"),
    ("/api/v1/profile/credentials/applications", "application_credential"),
    ("/api/v1/profile/credentials/access-keys", "access_key"),
    ("/api/v1/networks", "network"),
    ("/api/v1/libraries", "library"),
    ("/api/v1/volumes", "volume"),
    ("/api/v1/routers", "router"),
    ("/api/v1/secrets", "secret"),
    ("/api/v1/images", "image"),
    ("/api/v1/clusters", "container_cluster"),
]


def _resource_for_path(path: str) -> tuple[str, str | None] | None:
    """path prefix longest-match → (resource_type, resource_id) 또는 None(제외).

    resource_id: prefix 제거 후 첫 path 세그먼트가 존재하면 사용, 없으면 None.
    """
    for prefix, rtype in _AUDIT_PREFIX_MAP:
        if path.startswith(prefix):
            rest = path[len(prefix) :].lstrip("/")
            rid = rest.split("/")[0] if rest else None
            if rtype == "chat_vault_note":
                if path != prefix and not path.startswith(f"{prefix}/"):
                    continue
                if prefix.endswith("/notes"):
                    if rid and (len(rid) > 20 or not (rid.isascii() and rid.isdecimal())):
                        rid = None
                elif rest not in {"profile", "coding-standards", "short-term"}:
                    rid = None
            return (rtype, rid or None)
    return None


_DOCS_PATHS = {"/docs", "/redoc", "/openapi.json"}


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    # dev 모드에서 /docs, /redoc 경로는 Swagger UI 로딩을 위해 보안 헤더 생략
    path = request.url.path.rstrip("/")
    if not _is_production and path in _DOCS_PATHS:
        return response
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    return response


# CORS: credentials 사용 시 allow_origins=["*"] 는 브라우저가 거부하므로
# 요청 Origin을 동적으로 허용 (개발 환경)
_LOGGED_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE", "CONNECT"})


def _safe_method(method: str) -> str:
    return method if method in _LOGGED_METHODS else "OTHER"


def _route_template(request: Request) -> str:
    # Router matches set scope["route"] even when validation or the handler fails.
    # Never fall back to the URL: an unmatched path may itself contain a credential.
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else "<unmatched>"


async def request_logging_middleware(request: Request, call_next):
    start = time.perf_counter()
    status = 500
    phases_token = request_phases.begin()
    try:
        response = await call_next(request)
        status = response.status_code
        # Numeric server work only: no URL, identity, token, query or cache key.
        existing_st = response.headers.get("Server-Timing")
        app_st = f"app;dur={(time.perf_counter() - start) * 1000:.2f}"
        # get_token_info's own duration (JWT, session, native identity/scope checks), so a slow
        # authenticated route can be split into "auth" and handler work without a profiler.
        auth_ms = getattr(request.state, "auth_ms", None)
        parts = [app_st]
        if isinstance(auth_ms, float):
            parts.append(f"auth;dur={auth_ms:.2f}")
        if existing_st:
            parts.append(existing_st)
        response.headers["Server-Timing"] = ", ".join(parts)
        return response
    finally:
        duration_ms = (time.perf_counter() - start) * 1000
        phases = request_phases.snapshot()
        request_phases.reset(phases_token)
        auth_phase = getattr(request.state, "auth_ms", None)
        if isinstance(auth_phase, float):
            phases.setdefault("auth", auth_phase)
        method = _safe_method(request.method)
        path = _route_template(request)
        _record_request(method, path, status, duration_ms)
        # Successful probe headers alone are not completion proof. The outer
        # ASGI observer logs them after the final send, including broken streams.
        if not is_successful_probe(method, path, status):
            request_id = getattr(request.state, "request_id", None) or getattr(
                request.state, "experience_request_id", None
            )
            log_request(_logger, method, path, status, duration_ms, request_id, phases=phases)


_CORS_ALLOW_HEADERS = (
    "Content-Type, X-Project-Id, X-Afterglow-Page, X-Afterglow-Interaction-Id, "
    "Authorization, Idempotency-Key, Last-Event-ID, "
    "X-Afterglow-Experience-Segment, X-Afterglow-Experience-Page-View, "
    "X-Afterglow-Experience-Action, X-Afterglow-Experience-Event, "
    "X-Afterglow-Experience-Trace, X-Afterglow-Experience-Span, X-Afterglow-Experience-Attempt"
)
_CORS_ALLOW_METHODS = "GET, POST, PUT, DELETE, OPTIONS, PATCH"


def _is_mcp_no_cors_path(path: str) -> bool:
    return any(
        path == resource_path or path.startswith(f"{resource_path.rstrip('/')}/oauth/") for resource_path in mcp_paths()
    )


def _get_allowed_origins() -> set[str]:
    from app.config import get_settings

    return set(get_settings().cors_origin_list)


@app.middleware("http")
async def cors_middleware(request: Request, call_next):
    origin = request.headers.get("origin", "")
    if _is_mcp_no_cors_path(request.url.path):
        return await call_next(request)
    if request.method == "OPTIONS":
        if origin not in _get_allowed_origins():
            return JSONResponse(content="Forbidden", status_code=403)
        return JSONResponse(
            content="OK",
            headers={
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Credentials": "true",
                "Access-Control-Allow-Methods": _CORS_ALLOW_METHODS,
                "Access-Control-Allow-Headers": _CORS_ALLOW_HEADERS,
                "Access-Control-Max-Age": "600",
                "Vary": "Origin",
            },
        )

    response = await call_next(request)
    if origin and origin in _get_allowed_origins():
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Credentials"] = "true"
        response.headers["Access-Control-Allow-Methods"] = _CORS_ALLOW_METHODS
        response.headers["Access-Control-Allow-Headers"] = _CORS_ALLOW_HEADERS
        response.headers["Access-Control-Expose-Headers"] = "X-Request-Id, Server-Timing, X-Afterglow-Usage-Request"
        response.headers["Vary"] = "Origin"
    return response


@app.middleware("http")
async def activity_audit_middleware(request: Request, call_next):
    """Structural request/auth observations with authoritative business terminals.

    No body, raw URL, response payload or exception message enters this channel.
    Successful uncorrelated polling is excluded; all API failures remain visible.
    Browser collection itself is excluded, including its errors, to avoid recursion.
    Traffic ingestion is excluded too: its failures are in the log and drop coverage, and
    waiting for an audit insert during an outage held replies past the reporter deadline.
    """
    from uuid import uuid4

    from app.services.interaction_policy import canonical_page, interaction_id
    from app.utils.auth_diagnostics import safe_error_type

    path = request.url.path
    if not path.startswith("/api/") or path.rstrip("/") in {
        "/api/v1/activity/interactions",
        "/api/v1/activity/experience-events",
        "/api/v1/activity/experience-contract",
        "/api/v1/monitoring/traffic/events",
        "/api/v1/admin/experiences",
        "/api/v1/admin/experiences/export",
        "/api/v1/admin/experiences/segments",
    }:
        return await call_next(request)
    started = time.perf_counter()
    is_mut = request.method in ("POST", "PUT", "PATCH", "DELETE")
    mapped = _resource_for_path(path) if is_mut else None
    auth_request = is_mut and path.startswith("/api/v1/auth/")
    correlation = interaction_id(request.headers.get("X-Afterglow-Interaction-Id"))
    try:
        page = canonical_page(request.headers.get("X-Afterglow-Page", ""))
    except ValueError:
        page = None
    metadata = {"method": _safe_method(request.method)}
    if correlation:
        metadata["interaction_id"] = correlation
    request_id = getattr(request.state, "experience_request_id", None)
    if not isinstance(request_id, str) or not re.fullmatch(r"req-[a-f0-9]{32}", request_id):
        request_id = f"req-{uuid4().hex}"
    holder: dict = {
        "logged": False,
        "request_id": request_id,
        "service": service_for_resource(mapped[0]) if mapped else "keystone" if auth_request else "afterglow",
        "source": "afterglow",
        "page": page,
        "metadata": metadata,
        "request": request,
        "started": started,
    }
    request.state.request_id = request_id
    # Share only the existing holder; experience reads its verified actor/ID,
    # never request/body/diagnostic contents. No additional auth or DB lookup.
    request.state.experience_audit_context = holder

    async def record_outcome(status_code: int, *, streaming: bool = False, error_type: str | None = None) -> None:
        failed = status_code >= 400
        intermediate_failure = any(status == "failed" for status, _ in holder.get("stages", ()))
        selected = bool(mapped or auth_request or correlation or failed or intermediate_failure)
        if not selected:
            return
        # Authentication dependencies set token_info only after verified proof.
        # Login successes may instead supply a trusted actor via explicit record().
        info = getattr(request.state, "token_info", None) or holder.get("actor") or {}
        if not info.get("user_id") and not (auth_request or correlation or failed or intermediate_failure):
            return
        outcome = "failed" if failed else "started" if status_code == 202 else "success"
        route = _route_template(request)
        common = {**metadata, "route": route}
        for stage_status, stage_metadata in holder.get("stages", ()):
            if stage_status == "failed" and stage_metadata.get("stage") == "request":
                for key in ("error_type", "error_code"):
                    if key in stage_metadata:
                        common[key] = stage_metadata[key]
        duration = round((time.perf_counter() - started) * 1000, 3)
        if failed:
            common["error_code"] = f"http_{status_code}"
        if error_type:
            common["error_type"] = error_type
        identity = {
            "project_id": info.get("project_id", ""),
            "user_id": info.get("user_id", ""),
            "username": info.get("username", ""),
        }
        rtype, rid = mapped if mapped else ("auth" if auth_request else "request", None)
        if not info.get("user_id") or rtype in {
            "invitation",
            "secret",
            "secret_container",
            "secret_order",
            "chat_git_credential",
            "chat_api_key",
            "chat_service_key",
            "application_credential",
            "user_credential",
            "palimpsest_package_key",
        }:
            rid = None
        # Only source route literals can become operation names, never raw IDs.
        operation = route.rstrip("/").split("/")[-1]
        verb = {"POST": "create", "PUT": "update", "PATCH": "update", "DELETE": "delete"}.get(request.method, "read")
        action = f"{rtype}.{operation if rid and re.fullmatch(r'[a-z][a-z_-]{0,30}', operation) else verb}"
        if auth_request:
            auth_actions = {
                "/api/v1/auth/login": "login",
                "/api/v1/auth/providers/callback": "login",
                "/api/v1/auth/providers/entry": "login",
                "/api/v1/auth/personal-project/recovery": "login",
                "/api/v1/auth/logout": "logout",
                "/api/v1/auth/logout-all": "logout_all",
                "/api/v1/auth/refresh": "refresh",
            }
            action = auth_actions.get(
                route, f"auth.{operation}" if re.fullmatch(r"[a-z][a-z_-]{0,30}", operation) else "auth.request"
            )

        observations = []

        def emit(status: str, extra: dict, *, stage_event: bool = False) -> None:
            observations.append(
                {
                    **identity,
                    "resource_type": rtype,
                    "action": f"{rtype}.stage" if stage_event else action,
                    "status": status,
                    "resource_id": rid,
                    "error_message": None,
                    "http_status": status_code if not stage_event or extra.get("stage") == "request" else None,
                    "request_id": holder["request_id"],
                    "service": holder["service"],
                    "page": page,
                    "source": "afterglow",
                    "extra": extra,
                }
            )

        if auth_request:
            emit("started", {**common, "stage": "request_started", "duration_ms": 0}, stage_event=True)
        for status, stage in holder.get("stages", ()):
            if stage.get("stage") != "request" and (status == "failed" or auth_request or correlation):
                emit(status, {**common, **stage}, stage_event=True)
        if holder.get("stages_truncated"):
            emit("started", {**common, "stage": "stages_truncated"}, stage_event=True)
        recorded_statuses = holder.get("statuses", set())
        terminal_owned = (
            "failed" in recorded_statuses or outcome in recorded_statuses or (outcome == "started" and holder["logged"])
        )
        # Explicit business failures win over HTTP2xx; stream200 is not completion.
        if not terminal_owned and not (streaming and not failed):
            emit(outcome, {**common, "stage": "request", "duration_ms": duration})
        try:
            if len(observations) == 1:
                await _record_activity(**observations[0])
            elif observations:
                await _record_request_observations(observations)
        except Exception:
            _logger.warning("activity audit write failed")

    tok = _audit_ctx.set(holder)

    def close_context() -> None:
        metadata["route"] = _route_template(request)
        holder.pop("request", None)
        holder["closed"] = True
        _audit_ctx.reset(tok)

    try:
        response = await call_next(request)
    except BaseException as exc:
        close_context()
        await record_outcome(500, error_type=safe_error_type(exc))
        raise
    else:
        close_context()
    selected = mapped or auth_request or correlation or response.status_code >= 400
    if selected:
        response.headers["X-Request-Id"] = holder["request_id"]
    await record_outcome(
        response.status_code, streaming=response.headers.get("content-type", "").startswith("text/event-stream")
    )
    return response


app.middleware("http")(request_logging_middleware)


@app.middleware("http")
async def credential_response_cache_policy(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path.rstrip("/")
    if any(
        path == base or path.startswith(base + "/")
        for base in (
            "/api/v1/admin/application-credentials",
            "/api/v1/admin/user-credentials",
            "/api/v1/admin/users",
            "/api/v1/admin/email",
            "/api/v1/profile/email-notifications",
            "/api/v1/auth",
            "/api/v1/iam",
            "/api/v1/admin/domains",
        )
    ):
        if "no-store" not in response.headers.get("Cache-Control", ""):
            response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    return response


app.add_middleware(HostObservationBodyLimit)
app.add_middleware(TrafficAnalyticsMiddleware)
app.add_middleware(ExperienceMiddleware)
app.add_middleware(ProbeCompletionLogMiddleware)

# Identity
# Disks and ports of a resident GPU instance are attached to nothing while its server is created again.
_RESIDENT_GUARD = [Depends(guard_resources)]
app.include_router(auth_router, prefix="/api/v1/auth", tags=["auth"])
app.include_router(mcp_access_router, prefix="/api/v1/auth", tags=["mcp-access"])
app.include_router(mcp_router, prefix="/api/v1/mcp", tags=["mcp"])
app.include_router(mcp_lumen_router, prefix="/api/v1/mcp/lumen", tags=["mcp-lumen"])
app.include_router(mcp_root_router, tags=["mcp"])
app.include_router(mcp_oauth_router, prefix="/api/v1/auth", tags=["mcp-oauth"])
app.include_router(domain_auth_router, prefix="/api/v1/auth", tags=["auth-domain"])
app.include_router(onboarding_router, prefix="/api/v1/auth", tags=["auth-onboarding"])
app.include_router(account_recovery_router, prefix="/api/v1/auth", tags=["auth-recovery"])
app.include_router(domain_policy_router, prefix="/api/v1/iam", tags=["iam-login-policy"])
app.include_router(iam_router, prefix="/api/v1/iam", tags=["iam"])
app.include_router(domain_quotas_router, prefix="/api/v1", tags=["domain-quotas"])
app.include_router(vpn_reserved_ranges_router, prefix="/api/v1", tags=["domain-network-policy"])
app.include_router(
    admin_dashboard_router, prefix="/api/v1/admin", tags=["admin-dashboard"], dependencies=_RESIDENT_GUARD
)
# Static /instances/health must precede the instance-ID route; async precedes the legacy admin router.
app.include_router(
    admin_instances_router, prefix="/api/v1/admin", tags=["admin-instances"], dependencies=_RESIDENT_GUARD
)
app.include_router(admin_router, prefix="/api/v1/admin", tags=["admin"], dependencies=_RESIDENT_GUARD)
app.include_router(admin_resource_details_router, prefix="/api/v1/admin", tags=["admin-resource-details"])
app.include_router(admin_services_router, prefix="/api/v1/admin", tags=["admin-services"])
app.include_router(admin_telemetry_router, prefix="/api/v1/admin/telemetry", tags=["admin-telemetry"])
app.include_router(admin_worker_runtime_router, prefix="/api/v1/admin", tags=["admin-worker-runtime"])
app.include_router(admin_flavors_router, prefix="/api/v1/admin", tags=["admin-flavors"])
app.include_router(compute_pools_router, prefix="/api/v1", tags=["compute-pools"])
app.include_router(gpu_quota_requests_router, prefix="/api/v1", tags=["gpu-quota-requests"])
app.include_router(gpu_reservations_router, prefix="/api/v1", tags=["gpu-reservations"])
app.include_router(gpu_server_setup_router, prefix="/api/v1/setup", tags=["gpu-reservations"])
app.include_router(managed_flavors_router, prefix="/api/v1", tags=["flavor-automation"])
app.include_router(admin_identity_router, prefix="/api/v1/admin", tags=["admin-identity"])
app.include_router(admin_backup_account_router, prefix="/api/v1/admin", tags=["admin-backup-system-account"])
app.include_router(admin_password_reset_router, prefix="/api/v1/admin", tags=["admin-identity"])
app.include_router(admin_mail_settings_router, prefix="/api/v1/admin", tags=["admin-email"])
app.include_router(admin_mail_delivery_router, prefix="/api/v1/admin", tags=["admin-email"])
app.include_router(organization_bindings_router, prefix="/api/v1/admin", tags=["organization-bindings"])
app.include_router(admin_domains_router, prefix="/api/v1/admin", tags=["admin-domains"])
app.include_router(admin_credentials_router, prefix="/api/v1/admin", tags=["admin-credentials"])
app.include_router(enrollment_policy_router, prefix="/api/v1/admin", tags=["admin-enrollment"])
app.include_router(second_factor_policy_router, prefix="/api/v1/admin", tags=["admin-second-factor"])
app.include_router(admin_host_health_router, prefix="/api/v1/admin", tags=["admin-host-health"])
app.include_router(admin_host_sensors_router, prefix="/api/v1/admin", tags=["admin-host-sensors"])
app.include_router(admin_host_providers_router, prefix="/api/v1/admin", tags=["admin-host-providers"])
app.include_router(admin_infrastructure_topology_router, prefix="/api/v1/admin", tags=["admin-infrastructure-topology"])
app.include_router(admin_physical_paths_router, prefix="/api/v1/admin", tags=["admin-physical-paths"])
app.include_router(host_observations_router, prefix="/api/v1/monitoring", tags=["host-observations"])
app.include_router(admin_traffic_router, prefix="/api/v1/admin/monitoring/traffic", tags=["admin-traffic"])
app.include_router(traffic_ingest_router, prefix="/api/v1/monitoring/traffic", tags=["traffic"])
app.include_router(network_traffic_node_router, prefix="/api/v1/monitoring/network-traffic", tags=["network-traffic"])
app.include_router(network_traffic_router, prefix="/api/v1/network-traffic", tags=["network-traffic"])
app.include_router(admin_network_traffic_router, prefix="/api/v1/admin/network-traffic", tags=["admin-network-traffic"])
app.include_router(login_monitoring_router, prefix="/api/v1/admin/monitoring/logins", tags=["admin-login-monitoring"])
app.include_router(admin_gpu_router, prefix="/api/v1/admin", tags=["admin-gpu"])
app.include_router(admin_libraries_router, prefix="/api/v1/admin/libraries", tags=["admin-libraries"])
app.include_router(admin_notion_router, prefix="/api/v1/admin", tags=["admin-notion"])
app.include_router(admin_images_router, prefix="/api/v1/admin", tags=["admin-images"])
app.include_router(admin_resource_policies_router, prefix="/api/v1/admin", tags=["admin-resource-policies"])
app.include_router(profile_router, prefix="/api/v1/profile", tags=["profile"])
app.include_router(profile_password_router, prefix="/api/v1/profile", tags=["profile"])
app.include_router(profile_mail_router, prefix="/api/v1/profile", tags=["profile"])
app.include_router(profile_locale_router, prefix="/api/v1/profile", tags=["profile"])
app.include_router(second_factor_router, prefix="/api/v1/profile", tags=["profile"])
app.include_router(admin_second_factor_router, prefix="/api/v1/admin", tags=["admin-identity"])
app.include_router(admin_profile_password_router, prefix="/api/v1/admin/identity", tags=["admin-identity"])
app.include_router(profile_activity_router, prefix="/api/v1/profile/activity", tags=["profile-activity"])
app.include_router(self_credentials_router, prefix="/api/v1/profile/credentials", tags=["profile"])
app.include_router(admin_self_credentials_router, prefix="/api/v1/admin", tags=["admin-identity"])
app.include_router(admin_activity_router, prefix="/api/v1/admin", tags=["admin-activity"])
app.include_router(interactions_router, prefix="/api/v1/activity", tags=["activity"])
app.include_router(experience_router, prefix="/api/v1/activity", tags=["experience"])
app.include_router(admin_experience_router, prefix="/api/v1/admin", tags=["experience"])
app.include_router(admin_orphans_router, prefix="/api/v1/admin", tags=["admin-orphans"], dependencies=_RESIDENT_GUARD)
app.include_router(admin_announcements_router, prefix="/api/v1/admin/announcements", tags=["admin-announcements"])
app.include_router(projects_router, prefix="/api/v1/projects", tags=["projects"])
# Compute
app.include_router(images_router, prefix="/api/v1/images", tags=["images"])
app.include_router(flavors_router, prefix="/api/v1/flavors", tags=["flavors"])
# instance_health_router을 instances_router보다 먼저 등록 (/health 경로 충돌 방지)
app.include_router(instance_health_router, prefix="/api/v1/instances", tags=["instance-health"])
# 레거시 /api/instances 유지 — cloud-init baked VM 호환 (health/report, rotate-cephx)
app.include_router(instance_health_router, prefix="/api/instances", tags=["instance-health"], include_in_schema=False)
app.include_router(instance_metrics_router, prefix="/api/v1/instances", tags=["instance-metrics"])
app.include_router(instances_router, prefix="/api/v1/instances", tags=["instances"], dependencies=_RESIDENT_GUARD)
app.include_router(keypairs_router, prefix="/api/v1/keypairs", tags=["keypairs"])
# Storage (backups 먼저 등록 — /api/volumes/{id} catch-all 보다 앞에)
app.include_router(
    volume_backups_router, prefix="/api/v1/volumes/backups", tags=["volume-backups"], dependencies=_RESIDENT_GUARD
)
app.include_router(
    volume_snapshots_router, prefix="/api/v1/volume-snapshots", tags=["volume-snapshots"], dependencies=_RESIDENT_GUARD
)
app.include_router(volumes_router, prefix="/api/v1/volumes", tags=["volumes"], dependencies=_RESIDENT_GUARD)
# Network
app.include_router(networks_router, prefix="/api/v1/networks", tags=["networks"], dependencies=_RESIDENT_GUARD)
app.include_router(routers_router, prefix="/api/v1/routers", tags=["routers"])
app.include_router(loadbalancers_router, prefix="/api/v1/loadbalancers", tags=["loadbalancers"])
app.include_router(security_groups_router, prefix="/api/v1/security-groups", tags=["security-groups"])
# Optional services — afterglow.conf [services] 섹션에서 활성화
from app.config import get_settings as _get_cfg

_svc_cfg = _get_cfg()
if _svc_cfg.service_manila_enabled:
    app.include_router(file_storage_router, prefix="/api/v1/file-storage", tags=["file-storage"])
    app.include_router(share_snapshots_router, prefix="/api/v1/share-snapshots", tags=["share-snapshots"])
    app.include_router(share_networks_router, prefix="/api/v1/share-networks", tags=["share-networks"])
    app.include_router(
        security_services_router,
        prefix="/api/v1/security-services",
        tags=["security-services"],
    )
if _svc_cfg.service_magnum_enabled:
    app.include_router(clusters_router, prefix="/api/v1/clusters", tags=["clusters"])
if _svc_cfg.service_k3s_enabled:
    from app.api.drover import drover_admin_router, drover_callback_router, drover_proxy_router
    from app.api.internal_k3s import router as internal_k3s_router
    from app.api.k3s_shell_proxy import router as k3s_shell_proxy_router

    # Internal endpoints and baked machine callbacks precede the authenticated catch-all proxy.
    app.include_router(internal_k3s_router, prefix="/api/v1/internal/k3s", tags=["internal-k3s"])
    app.include_router(drover_callback_router, prefix="/api/v1/k3s", tags=["k3s-callback"])
    app.include_router(
        drover_callback_router,
        prefix="/api/k3s",
        tags=["k3s-callback"],
        include_in_schema=False,
    )
    app.include_router(k3s_shell_proxy_router, prefix="/api/v1/k3s/clusters", tags=["k3s-shell"])
    app.include_router(drover_proxy_router, prefix="/api/v1/k3s", tags=["k3s"])
    app.include_router(drover_admin_router, prefix="/api/v1/admin", tags=["admin-k3s"])

# Palimpsest (레이어드 VM) — docs/palimpsest.md
#
# 2세대 union 표면(`/api/v1/union`)은 폐기됐다 — 인프라(중앙 Manila share, CephX keyring,
# Builder VM)가 배포된 적이 없고 프론트 호출자도 nav 에서 도달 불가능한 고립 페이지뿐이었다.
# `union_layers`/`union_templates`/`union_user_mounts` 테이블은 데이터 보존을 위해 남긴다.
from app.api.palimpsest import (  # noqa: E402
    palimpsest_admin_router,
    palimpsest_builds_router,
    palimpsest_hub_router,
    palimpsest_layers_router,
    palimpsest_package_keys_router,
    palimpsest_packages_router,
)
from app.api.palimpsest.catalog import admin_router as palimpsest_catalog_admin_router  # noqa: E402
from app.api.palimpsest.catalog import router as palimpsest_catalog_router  # noqa: E402
from app.api.palimpsest.quota_admin import router as palimpsest_quota_admin_router  # noqa: E402

app.include_router(
    palimpsest_catalog_admin_router, prefix="/api/v1/admin/palimpsest/catalog", tags=["palimpsest-catalog"]
)
app.include_router(palimpsest_catalog_router, prefix="/api/v1/palimpsest/catalog", tags=["palimpsest-catalog"])

app.include_router(palimpsest_layers_router, prefix="/api/v1/palimpsest", tags=["palimpsest"])
app.include_router(palimpsest_hub_router, prefix="/api/v1/palimpsest/hub", tags=["palimpsest-hub"])
app.include_router(palimpsest_builds_router, prefix="/api/v1/palimpsest/builds", tags=["palimpsest-builds"])
app.include_router(palimpsest_admin_router, prefix="/api/v1/admin/palimpsest", tags=["palimpsest-admin"])
app.include_router(
    palimpsest_quota_admin_router, prefix="/api/v1/admin/palimpsest/image-quota", tags=["palimpsest-admin"]
)
app.include_router(palimpsest_packages_router, prefix="/api/v1/palimpsest/packages", tags=["palimpsest-packages"])
app.include_router(
    palimpsest_package_keys_router, prefix="/api/v1/palimpsest/package-keys", tags=["palimpsest-package-keys"]
)
if _svc_cfg.service_trove_enabled:
    from app.api.database.instances import router as trove_router

    app.include_router(trove_router, prefix="/api/v1/database-instances", tags=["database"])
if _svc_cfg.service_swift_enabled:
    from app.api.object_storage.containers import inventory_router as swift_inventory_router
    from app.api.object_storage.containers import router as swift_router
    from app.api.object_storage.thumbnails import router as swift_thumbnail_router
    from app.api.object_storage.upload import router as swift_upload_router

    app.include_router(swift_router, prefix="/api/v1/object-storage", tags=["object-storage"])
    app.include_router(swift_inventory_router, prefix="/api/v1/admin/object-storage", tags=["admin-object-storage"])
    app.include_router(swift_thumbnail_router, prefix="/api/v1/object-storage", tags=["object-storage"])
    app.include_router(swift_upload_router, prefix="/api/v1/object-storage", tags=["object-storage-upload"])
if _svc_cfg.service_barbican_enabled:
    from app.api.secrets import containers_router, orders_router, secrets_router

    app.include_router(secrets_router, prefix="/api/v1/secrets", tags=["secrets"])
    app.include_router(containers_router, prefix="/api/v1/secret-containers", tags=["secret-containers"])
    app.include_router(orders_router, prefix="/api/v1/secret-orders", tags=["secret-orders"])
    app.include_router(admin_secrets_router, prefix="/api/v1/admin", tags=["admin-key-manager"])
if _svc_cfg.service_waygate_enabled:
    from app.api.waygate import waygate_agent_router, waygate_proxy_router

    # Agent routes precede the catch-all proxy because their bearer token is not a browser/Keystone token.
    app.include_router(waygate_agent_router, prefix="/api/v1/waygate/servers", tags=["waygate-agent"])
    app.include_router(waygate_proxy_router, prefix="/api/v1/waygate", tags=["waygate"])
from app.api.lumen import register_lumen

register_lumen(app, _svc_cfg)
# Common
app.include_router(announcements_router, prefix="/api/v1/announcements", tags=["announcements"])
app.include_router(tutorial_status_router, prefix="/api/v1/tutorials", tags=["tutorials"])
app.include_router(dashboard_router, prefix="/api/v1/dashboard", tags=["dashboard"])
app.include_router(metrics_router, prefix="/api/v1/metrics", tags=["metrics"])
app.include_router(libraries_router, prefix="/api/v1/libraries", tags=["libraries"])
app.include_router(sd_targets_router, prefix="/api/v1/sd", tags=["sd-targets"])
app.include_router(grafana_auth_router, prefix="/api/v1/grafana", tags=["grafana-auth"])
app.include_router(site_router, prefix="/api/v1/site-config", tags=["site"])
app.include_router(
    build_installer_router(_svc_cfg.service_lumen_external_url, public_origin(_svc_cfg.frontend_base_url))
)
app.include_router(user_dashboard_router, prefix="/api/v1/user-dashboard", tags=["user-dashboard"])


@app.get("/api/v1/health")
@app.get("/api/health", include_in_schema=False)
async def health():
    """K8s probe용. 항상 즉시 200 반환."""
    return {"status": "ok"}


@app.get("/api/v1/health/detail")
@app.get("/api/health/detail", include_in_schema=False)
async def health_detail(token_info: dict = Depends(get_token_info)):
    """모니터링 대시보드용 상세 헬스체크. Redis 연결 상태 포함."""
    detail: dict = {"status": "ok", "redis": "unknown"}
    try:
        from app.services.cache import _get_redis

        r = await _get_redis()
        await r.ping()
        detail["redis"] = "ok"
    except Exception:
        detail["redis"] = "unavailable"
    return detail


# ---------------------------------------------------------------------------
# 시계열 스냅샷 백그라운드 워커
# ---------------------------------------------------------------------------


async def _background_sdk(function, *args, **kwargs):
    from app.services.work_dispatcher import run_sync

    return await run_sync(function, *args, **kwargs)


async def _open_background_connection(factory, *args, **kwargs):
    from app.services.work_dispatcher import open_connection

    return await open_connection(factory, *args, **kwargs)


async def _close_background_connection(conn):
    from app.services.work_dispatcher import close_connection

    await close_connection(conn)


async def _background_checkpoint():
    from app.services.work_dispatcher import checkpoint

    await checkpoint()


async def _collect_snapshot() -> None:
    """관리자 자격으로 리소스 현황을 수집하여 Redis 시계열에 저장."""
    from app.config import get_settings
    from app.services import timeseries

    settings = get_settings()
    try:
        from app.services import native_transport

        conn = await _open_background_connection(
            native_transport.connect,
            auth_url=settings.os_auth_url,
            username=settings.os_username,
            password=settings.os_password,
            project_name=settings.os_project_name,
            user_domain_name=settings.os_user_domain_name,
            project_domain_name=settings.os_project_domain_name,
            verify=settings.ssl_verify,
        )
    except Exception:
        _logger.warning("시계열 스냅샷: OpenStack 연결 실패", exc_info=True)
        return

    try:
        # 인스턴스 상태별 집계
        def _count_instances():
            counts: dict[str, int] = {
                "total": 0,
                "active": 0,
                "shutoff": 0,
                "error": 0,
                "shelved": 0,
                "other": 0,
            }
            for s in conn.compute.servers(all_projects=True, details=True):
                counts["total"] += 1
                st = (s.status or "").upper()
                if st == "ACTIVE":
                    counts["active"] += 1
                elif st == "SHUTOFF":
                    counts["shutoff"] += 1
                elif st == "ERROR":
                    counts["error"] += 1
                elif st in ("SHELVED", "SHELVED_OFFLOADED"):
                    counts["shelved"] += 1
                else:
                    counts["other"] += 1
            return counts

        def _count_volumes():
            counts: dict[str, int] = {
                "total": 0,
                "in_use": 0,
                "available": 0,
                "other": 0,
            }
            for v in conn.block_storage.volumes(all_projects=True):
                counts["total"] += 1
                st = (v.status or "").lower()
                if st == "in-use":
                    counts["in_use"] += 1
                elif st == "available":
                    counts["available"] += 1
                else:
                    counts["other"] += 1
            return counts

        def _count_file_storages():
            total = 0
            try:
                from app.services import manila

                file_storages = manila.list_file_storages(conn, all_tenants=True)
                total = len(file_storages)
            except Exception:
                pass
            return {"total": total}

        def _count_networks():
            nets = sum(1 for _ in conn.network.networks())
            routers = sum(1 for _ in conn.network.routers())
            fips_total = sum(1 for _ in conn.network.ips())
            fips_used = sum(1 for f in conn.network.ips() if f.port_id)
            return {
                "total": nets,
                "routers": routers,
                "floating_ips_total": fips_total,
                "floating_ips_used": fips_used,
            }

        async def _count_library_usage() -> dict[str, int]:
            """Nova metadata + union_user_mounts 기반 라이브러리/레이어 사용 카운트."""
            from sqlalchemy import text

            from app.database import get_session_factory

            def _nova_library_usage():
                counts: dict[str, int] = {}
                try:
                    for server in conn.compute.servers(all_projects=True, details=True):
                        for library_id in (server.metadata or {}).get("union_libraries", "").split(","):
                            library_id = library_id.strip()
                            if library_id:
                                key = f"lib:{library_id}"
                                counts[key] = counts.get(key, 0) + 1
                except Exception:
                    pass
                return counts

            counts = await _background_sdk(_nova_library_usage)
            try:
                factory = get_session_factory()
                if factory:
                    async with factory() as db:
                        # Palimpsest 활성 레이어 소비 집계.
                        # 이전에는 2세대 `union_user_mounts` 를 세었으나 그 테이블은 채워진 적이
                        # 없다(인프라 미배포) — 실제 사용 중인 스택은 `layer_consumes` 다.
                        result = await db.execute(
                            text(
                                "SELECT profile_name, COUNT(*) AS cnt FROM layer_consumes "
                                "WHERE status = 'active' AND server_id IS NOT NULL "
                                "GROUP BY profile_name"
                            )
                        )
                        for row in result:
                            key = f"layer:{row[0]}"
                            counts[key] = counts.get(key, 0) + int(row[1])
            except Exception:
                pass
            return counts

        inst_data = await _background_sdk(_count_instances)
        vol_data = await _background_sdk(_count_volumes)
        if settings.service_manila_enabled:
            file_storage_data = await _background_sdk(_count_file_storages)
        else:
            file_storage_data = {"total": 0}
        net_data = await _background_sdk(_count_networks)
        lib_usage_data = await _count_library_usage()

        await _background_checkpoint()
        await timeseries.record_snapshot("instances", inst_data)
        await _background_checkpoint()
        await timeseries.record_snapshot("volumes", vol_data)
        await _background_checkpoint()
        await timeseries.record_snapshot("file_storage", file_storage_data)
        await _background_checkpoint()
        await timeseries.record_snapshot("networks", net_data)
        await _background_checkpoint()
        await timeseries.record_snapshot("library_usage", lib_usage_data)

        _logger.info(
            "시계열 스냅샷 수집 완료: instances=%d volumes=%d file_storage=%d networks=%d library_keys=%d",
            inst_data["total"],
            vol_data["total"],
            file_storage_data["total"],
            net_data["total"],
            len(lib_usage_data),
        )
    except Exception:
        _logger.warning("시계열 스냅샷 수집 오류", exc_info=True)
    finally:
        try:
            await _close_background_connection(conn)
        except Exception:
            pass


async def _snapshot_loop() -> None:
    """10분 간격으로 시계열 스냅샷 수집."""
    # 시작 직후 첫 번째 수집
    await asyncio.sleep(30)
    while True:
        await _collect_snapshot()
        await asyncio.sleep(600)


async def _mcp_cleanup_loop() -> None:
    """Sweep expired delegated-authority state; Keystone cleanup stays owner-scoped."""
    await asyncio.sleep(60)
    while True:
        try:
            from app.database import get_session_factory
            from app.services.mcp_control_plane.cleanup import sweep_delegated_authority

            session_factory = get_session_factory()
            if session_factory is not None:
                await _background_checkpoint()
                await sweep_delegated_authority(session_factory)
        except Exception:
            _logger.warning("MCP delegated-authority cleanup failed", exc_info=True)
        await asyncio.sleep(300)


async def _signup_expiry_loop() -> None:
    """Erase OIDC signup requests nobody reviewed in time, together with their sealed secret."""
    await asyncio.sleep(120)
    while True:
        try:
            from app.services import native_signup

            await _background_checkpoint()
            await native_signup.purge_expired_requests()
        except Exception:
            _logger.warning("OIDC signup request expiry sweep failed", exc_info=True)
        await asyncio.sleep(3600)


async def _identity_observation_loop() -> None:
    """Keep the creation window of accounts made outside Afterglow at about ten minutes."""
    await asyncio.sleep(90)
    while True:
        try:
            from app.api.deps import run_with_admin_connection
            from app.services.identity_directory import read_and_observe_users

            await _background_checkpoint()
            await read_and_observe_users(run_with_admin_connection)
        except Exception as exc:
            _logger.warning("User directory observation failed (%s)", type(exc).__name__)
        await asyncio.sleep(600)


async def _trash_cleanup_loop() -> None:
    """1시간 간격으로 만료된 휴지통 오브젝트·버킷을 영구 삭제.

    오브젝트 휴지통: 각 프로젝트의 모든 *-trash 버킷에서 retention_days 경과 항목 삭제.
    버킷 휴지통: Redis sorted-set에서 만료된 소프트 삭제 컨테이너를 하드 삭제.
    """
    await asyncio.sleep(180)  # 시작 후 3분 대기
    while True:
        try:
            import time as _time

            from app.api.object_storage.containers import (
                _get_deleted_containers,
                _mark_container_deleted,
                _unmark_container_deleted,
            )
            from app.config import get_settings
            from app.services import swift
            from app.services.keystone import (
                get_admin_connection_for_project,
                list_all_project_ids,
            )

            settings = get_settings()
            retention_days = settings.os_trash_retention_days
            cutoff = int(_time.time()) - retention_days * 86400

            try:
                project_ids: set[str] = await _background_sdk(list_all_project_ids)
            except Exception:
                _logger.warning("trash_cleanup: 프로젝트 목록 조회 실패", exc_info=True)
                project_ids = set()

            for pid in project_ids:
                if not pid:
                    continue
                try:
                    conn = await _open_background_connection(get_admin_connection_for_project, pid)
                except Exception:
                    _logger.debug("trash_cleanup: 프로젝트 %s 연결 실패", pid, exc_info=True)
                    continue

                try:
                    # 컨테이너 목록 조회 (step 1·reconcile 공유)
                    all_containers: list = []
                    try:
                        all_containers = await _background_sdk(swift.list_containers, conn, False, True)
                    except Exception:
                        _logger.debug("trash_cleanup: pid=%s 컨테이너 목록 조회 실패", pid, exc_info=True)

                    # 1. 오브젝트 휴지통 — 모든 *-trash 버킷의 만료 항목 삭제
                    try:
                        trash_containers = [c for c in all_containers if c.get("is_trash")]
                        for tc in trash_containers:
                            # 원본 버킷 이름 추출 (suffix "-trash" 제거)
                            origin = tc["name"][: -len(swift.TRASH_SUFFIX)]
                            trash_count = tc.get("count", -1)
                            # C-2: 이미 빈 trash 버킷은 즉시 정리
                            if trash_count == 0:
                                try:
                                    await _background_sdk(swift.delete_container, conn, tc["name"])
                                    _logger.info(
                                        "trash_cleanup: 빈 휴지통 버킷 삭제 pid=%s bucket=%s",
                                        pid,
                                        tc["name"],
                                    )
                                except Exception:
                                    _logger.debug(
                                        "trash_cleanup: 빈 휴지통 버킷 삭제 실패 pid=%s bucket=%s",
                                        pid,
                                        tc["name"],
                                        exc_info=True,
                                    )
                                continue
                            try:
                                result = await _background_sdk(
                                    swift.purge_expired_trash_objects, conn, origin, retention_days
                                )
                                if result["purged"]:
                                    _logger.info(
                                        "trash_cleanup: pid=%s bucket=%s purged=%d",
                                        pid,
                                        origin,
                                        len(result["purged"]),
                                    )
                                # C-2: purge 후 trash 버킷이 비었으면 삭제
                                if trash_count >= 0 and len(result.get("purged", [])) >= trash_count:
                                    try:
                                        await _background_sdk(swift.delete_container, conn, tc["name"])
                                        _logger.info(
                                            "trash_cleanup: 빈 휴지통 버킷 삭제 pid=%s bucket=%s",
                                            pid,
                                            tc["name"],
                                        )
                                    except Exception:
                                        _logger.debug(
                                            "trash_cleanup: 빈 휴지통 버킷 삭제 실패 pid=%s bucket=%s",
                                            pid,
                                            tc["name"],
                                            exc_info=True,
                                        )
                            except Exception:
                                _logger.debug(
                                    "trash_cleanup: 오브젝트 purge 실패 pid=%s bucket=%s",
                                    pid,
                                    origin,
                                    exc_info=True,
                                )
                    except Exception:
                        _logger.debug("trash_cleanup: pid=%s 오브젝트 휴지통 처리 실패", pid, exc_info=True)

                    # C-1. Redis 재동기화 — Swift 메타에 있으나 Redis 누락된 소프트 삭제 버킷 복원
                    # Redis 유실 시 소프트 삭제 버킷이 사용자 목록에 부활하는 것을 ≤1h 내 자동 교정한다.
                    try:
                        current_redis_map = await _get_deleted_containers(pid)
                        normal_containers = [
                            c for c in all_containers if not c.get("is_trash") and not c.get("is_quarantine")
                        ]
                        reconciled = 0
                        for nc in normal_containers:
                            cname = nc["name"]
                            if cname in current_redis_map:
                                continue  # 이미 Redis에 있음
                            try:
                                meta_epoch = await _background_sdk(swift.get_container_deleted_at, conn, cname)
                            except Exception:
                                continue
                            if meta_epoch is not None:
                                await _background_checkpoint()
                                await _mark_container_deleted(pid, cname, meta_epoch, retention_days)
                                reconciled += 1
                                _logger.info(
                                    "trash_cleanup: Redis 재동기화 pid=%s name=%s epoch=%d",
                                    pid,
                                    cname,
                                    meta_epoch,
                                )
                        if reconciled:
                            _logger.info(
                                "trash_cleanup: reconcile 완료 pid=%s count=%d",
                                pid,
                                reconciled,
                            )
                    except Exception:
                        _logger.debug("trash_cleanup: pid=%s reconcile 실패", pid, exc_info=True)

                    # 2. 버킷 휴지통 — 만료된 소프트 삭제 컨테이너 하드 삭제 (reconcile 후 재조회)
                    try:
                        deleted_map = await _get_deleted_containers(pid)
                        for cname, epoch in deleted_map.items():
                            if epoch <= cutoff:
                                try:
                                    await _background_sdk(swift.delete_container, conn, cname)
                                    _logger.info("trash_cleanup: 버킷 영구 삭제 pid=%s name=%s", pid, cname)
                                except Exception:
                                    _logger.debug(
                                        "trash_cleanup: 버킷 삭제 실패 pid=%s name=%s", pid, cname, exc_info=True
                                    )
                                finally:
                                    await _background_checkpoint()
                                    await _unmark_container_deleted(pid, cname)
                    except Exception:
                        _logger.debug("trash_cleanup: pid=%s 버킷 휴지통 처리 실패", pid, exc_info=True)

                finally:
                    import contextlib as _cl

                    with _cl.suppress(Exception):
                        await _close_background_connection(conn)

        except Exception:
            _logger.warning("trash_cleanup: 루프 오류", exc_info=True)
        await asyncio.sleep(3600)  # 1시간


async def _deferred_create_tables() -> None:
    """DB 테이블 생성을 백그라운드에서 실행. API 기동을 차단하지 않는다."""
    from app.database import create_tables

    try:
        await create_tables()
    except Exception:
        _logger.warning(
            "DB 테이블 자동 생성 실패 (migrations/001_k3s_tables.sql 수동 실행 필요)",
            exc_info=True,
        )
    await _deferred_load_gpu_catalog()


async def _deferred_load_gpu_catalog() -> None:
    """DB의 GPU 장치 카탈로그를 PCI_DEVICE_MAP에 overlay. 실패해도 base map으로 동작.

    다중 replica 환경에서 각 pod가 startup 시 DB 카탈로그를 반드시 로드해야 한다.
    이전 구현은 `is_db_available()`가 처음에 False면 즉시 return하고 재시도하지 않아,
    DB 준비가 늦으면 해당 pod의 PCI_DEVICE_MAP에 DB overlay가 영구 누락되어
    하이퍼바이저 GPU 이름이 raw로 표시되는 문제가 있었다. 짧게 재시도한다.
    """
    from app.database import is_db_available
    from app.services.gpu_catalog import refresh_device_map_from_db

    for attempt in range(8):
        if is_db_available():
            try:
                await refresh_device_map_from_db()
                return
            except Exception:
                _logger.warning("GPU 장치 카탈로그 DB 로드 실패 (시도 %d) — 재시도", attempt + 1, exc_info=True)
        await asyncio.sleep(min(2**attempt, 30))
    _logger.warning("GPU 장치 카탈로그 DB 로드 최종 실패 — 내장/config 카탈로그로 동작")


_DIRECTORY_WARMUP_TIMEOUT = 30.0


async def _warm_native_directory() -> None:
    """Make the worker's first Keystone use cold-free: one directory read, result and errors discarded.

    The first read in a new process costs about 0.9 s (lazy admin client, service token, TLS connections for
    the fan-out) against about 0.1 s afterwards, and it lands on the first composer or authentication
    request. This is the same read-only directory read the composer makes with the service credential;
    nothing is kept (its memo dies with its operation), so no authority outlives it. It runs as a background
    task: readiness never waits for it, and a failure or timeout only costs the warm-up.
    """
    import time

    from app.services import managed_flavors

    started = time.perf_counter()
    try:
        await asyncio.wait_for(managed_flavors._pool_projects(), _DIRECTORY_WARMUP_TIMEOUT)
    except Exception:
        _logger.warning("Native directory warm-up skipped")
        return
    _logger.info("Native directory warmed", extra={"warmup_ms": round((time.perf_counter() - started) * 1000)})


_background_tasks: set[asyncio.Task[None]] = set()
_notification_collector = None


def _start_background(coroutine, *, name: str) -> None:
    _background_tasks.add(asyncio.create_task(coroutine, name=name))


@app.on_event("startup")
async def start_background_workers():
    global _notification_collector
    roles = {"snapshot": _snapshot_loop}
    # Redis 연결 pre-warm (첫 health check 지연 방지)
    try:
        from app.services.cache import _get_redis

        r = await _get_redis()
        await r.ping()
    except Exception:
        pass
    from app.services.backup_system_account import load_account

    try:
        await load_account()
    except Exception:
        _logger.warning("Backup system account identity unavailable during startup")
    from app.services.backup_account_reconciler import scheduler_loop as backup_account_reconciliation_loop

    _start_background(backup_account_reconciliation_loop(), name="backup-system-account-reconciliation")
    _start_background(_warm_native_directory(), name="native-directory-warmup")

    # DB 초기화 (database.url 설정 시)
    from app.database import init_db

    _db_cfg = _get_cfg()
    if _db_cfg.database_url:
        init_db(
            _db_cfg.database_url,
            pool_size=_db_cfg.database_pool_size,
            max_overflow=_db_cfg.database_max_overflow,
            connect_timeout=_db_cfg.database_connect_timeout,
            pool_timeout=_db_cfg.database_pool_timeout,
            unhealthy_seconds=_db_cfg.database_unhealthy_seconds,
        )
        if _db_cfg.database_auto_create_tables:
            # create_tables()를 await하지 않고 백그라운드 태스크로 실행해
            # API가 DB DDL 완료를 기다리지 않고 즉시 요청을 받을 수 있게 한다.
            _start_background(_deferred_create_tables(), name="database-initialization")
        else:
            _start_background(_deferred_load_gpu_catalog(), name="gpu-catalog-initialization")
        from app.services.layer_consume_resources import reconciliation_loop as consume_reconciliation_loop

        roles["block-consumer-reconciliation"] = consume_reconciliation_loop
        from app.services.managed_flavors import reconciliation_loop as flavor_reconciliation_loop

        roles["managed-flavor-reconciliation"] = flavor_reconciliation_loop
        from app.services.resource_policy_reconciliation import reconciliation_loop as policy_reconciliation_loop

        roles["resource-policy-reconciliation"] = policy_reconciliation_loop
        from app.services.flavor_discovery import discovery_loop as flavor_discovery_loop

        roles["flavor-discovery"] = flavor_discovery_loop
        from app.services.mail_delivery import scheduler_loop as mail_delivery_loop

        roles["email-delivery"] = mail_delivery_loop
        from app.services.usage_limit_notices import loop as usage_limit_notice_loop

        roles["usage-limit-notices"] = usage_limit_notice_loop
        from app.services.gpu_reservations import scheduler_loop as gpu_reservation_scheduler_loop

        roles["gpu-reservations"] = gpu_reservation_scheduler_loop
        from app.services.gpu_reservation_extension import loop as gpu_reservation_extension_loop

        roles["gpu-reservation-extensions"] = gpu_reservation_extension_loop
        from app.services.reservation_guest_tools import loop as reservation_guest_tools_loop

        roles["reservation-guest-tools"] = reservation_guest_tools_loop
    if _db_cfg.openstack_notifications_enabled:
        if not _db_cfg.database_url:
            raise RuntimeError("OpenStack notification collection requires a persistent database")
        from app.services.openstack_notifications import start_notification_collector

        _notification_collector = await start_notification_collector(_db_cfg)

    from app.services.auto_backup import scheduler_loop
    from app.services.auto_snapshot import scheduler_loop as snapshot_scheduler_loop
    from app.services.infrastructure_fabric import monitoring_loop as fabric_monitoring_loop

    _start_background(scheduler_loop(), name="volume-backup-dispatch")
    _start_background(snapshot_scheduler_loop(), name="volume-snapshot-dispatch")
    if _db_cfg.instance_usage_scheduler_enabled:
        from app.services.instance_usage_scheduler import scheduler_loop as instance_usage_scheduler_loop

        _start_background(instance_usage_scheduler_loop(), name="instance-usage-dispatch")
    # Register empty generations too, so disabling sources fences an older replica.
    _start_background(fabric_monitoring_loop(settings=_db_cfg), name="physical-fabric-observation")
    if _db_cfg.monitoring_host_healthcheck_enabled:
        from app.services.host_health import monitoring_loop

        roles["host-health"] = monitoring_loop
    if _db_cfg.monitoring_auto_sg_enabled and _db_cfg.monitoring_scrape_cidr:
        from app.services.gpu_monitoring import reconciliation_loop as gpu_monitoring_reconciliation_loop

        # Exporter security groups on GPU servers created elsewhere, resized onto GPU, or whose attach failed.
        roles["gpu-monitoring-security-groups"] = gpu_monitoring_reconciliation_loop
    if _svc_cfg.service_swift_enabled:
        roles["swift-trash-cleanup"] = _trash_cleanup_loop
    if _svc_cfg.service_mcp_enabled:
        await start_mcp_transport()
        roles["mcp-cleanup"] = _mcp_cleanup_loop

    if _db_cfg.worker_runtime_mode != "static" and _db_cfg.worker_runtime_reconcile_interval > 0:
        from app.services.worker_runtime import reconcile_loop

        # Local Engines and Kubernetes namespaces have independent target pools.
        _start_background(reconcile_loop(), name="worker-runtime-target-reconciliation")

    if _db_cfg.database_url:
        # Requests are also erased lazily on every read; this bounds how long ciphertext can linger.
        roles["signup-request-expiry"] = _signup_expiry_loop
        roles["identity-user-observation"] = _identity_observation_loop
    if _db_cfg.database_url:
        from app.services.library_builder import build_worker_loop

        _start_background(build_worker_loop(), name="library-build-dispatch")

    from app.services.work_dispatcher import run_roles

    _start_background(run_roles(roles), name="api-background-roles")


@app.on_event("shutdown")
async def shutdown_event():
    global _notification_collector
    from app.database import close_db
    from app.services import native_transport, prom_query

    tasks = tuple(_background_tasks)
    for task in tasks:
        if not task.done():
            task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    _background_tasks.clear()
    from app.services import host_health

    await host_health.aclose_client()

    from app.services.openstack_notifications import stop_notification_collector

    await stop_notification_collector(_notification_collector)
    _notification_collector = None
    await stop_mcp_transport()
    await close_db()
    await prom_query.aclose_client()
    # Only after all existing owners have drained. Failed shutdown falls back
    # to process-exit cleanup rather than closing another owner's live pools.
    native_transport.close_pools()
