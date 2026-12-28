"""Domain-manager allocations and explicit system-admin budget ceilings."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.deps import CacheMode, cache_mode, get_admin_os_conn, require_admin, require_domain_manager
from app.api.identity.iam import IamRoute
from app.models.domain_quotas import DefaultsUpdate, OperationReconcile, PolicyUpdate, ProjectQuotaUpdate
from app.services import activity, domain_monitoring, domain_quota_summary, domain_quotas, quota_native

router = APIRouter(route_class=IamRoute)


async def _record(token_info, action, *, resource_type, resource_id, status="success", extra):
    """Record who changed which limit. The request middleware records refusals."""
    await activity.record(
        project_id=token_info.get("project_id") or "",
        user_id=token_info.get("user_id") or "",
        username=token_info.get("username") or "",
        resource_type=resource_type,
        action=action,
        status=status,
        resource_id=resource_id,
        service="afterglow",
        extra=extra,
    )


async def record_project_change(token_info, project_id, result, requested, *, exception):
    """``exception`` marks an administrator edit of one project."""
    await _record(
        token_info,
        "project.quota_exception" if exception else "project.quota_update",
        resource_type="project",
        resource_id=project_id,
        status="success" if result["status"] == "updated" else "failed",
        extra={
            "administrator_exception": exception,
            "domain_id": result.get("domain_id"),
            "operation_id": result.get("operation_id"),
            "outcome": result["status"],
            "previous_limits": result.get("previous", {}),
            "requested_limits": requested,
            "service_errors": result.get("errors", {}),
        },
    )


@router.get("/iam/quotas")
async def domain_quotas_snapshot(token_info: dict = Depends(require_domain_manager)):
    async with domain_quotas.manager_connection(token_info) as (conn, domain_id):
        return await domain_quotas.snapshot(conn, domain_id)


@router.put("/iam/quotas/defaults")
async def set_project_defaults(req: DefaultsUpdate, token_info: dict = Depends(require_domain_manager)):
    async with domain_quotas.manager_connection(token_info) as (conn, domain_id):
        result = await domain_quotas.update_policy(
            conn,
            domain_id,
            req.revision,
            req.defaults,
            defaults=True,
            token_info=token_info,
            cleared=req.cleared,
        )
        await _record(
            token_info,
            "domain.quota_defaults",
            resource_type="domain",
            resource_id=domain_id,
            extra={"defaults": result["defaults"], "revision": result["revision"]},
        )
        return result


async def _exact_project(conn, domain_id, project_id):
    if await domain_quotas.project_domain(conn, project_id) != domain_id:
        raise HTTPException(403, "quota_project_domain_mismatch")


@router.get("/iam/projects/{project_id}/quotas")
async def project_quotas(project_id: str, token_info: dict = Depends(require_domain_manager)):
    async with domain_quotas.manager_connection(token_info) as (conn, domain_id):
        await _exact_project(conn, domain_id, project_id)
        return await quota_native.read_project(conn, project_id)


@router.put("/iam/projects/{project_id}/quotas")
async def set_project_quotas(
    project_id: str, req: ProjectQuotaUpdate, token_info: dict = Depends(require_domain_manager)
):
    async with domain_quotas.manager_connection(token_info) as (conn, domain_id):
        result = await domain_quotas.update_project(
            conn, project_id, req.limits(), domain_id=domain_id, token_info=token_info, expected=req.expected
        )
        await record_project_change(token_info, project_id, result, req.limits(), exception=False)
        return result


@router.post("/iam/quotas/operations/{operation_id}/retry")
async def retry_project_quotas(operation_id: str, token_info: dict = Depends(require_domain_manager)):
    """Repeat the unfinished services of an operation in the manager's own domain."""
    async with domain_quotas.manager_connection(token_info) as (conn, domain_id):
        result = await domain_quotas.retry_operation(conn, domain_id, operation_id, token_info=token_info)
        await record_project_change(
            token_info, result["project_id"], result, {"retry_of": operation_id}, exception=False
        )
        return result


@router.get("/iam/monitoring")
async def monitoring(token_info: dict = Depends(require_domain_manager)):
    async with domain_quotas.manager_connection(token_info) as (conn, domain_id):
        return await domain_monitoring.manager_workspace(conn, domain_id)


@router.get("/iam/monitoring/forecast")
async def monitoring_forecast(token_info: dict = Depends(require_domain_manager)):
    async with domain_quotas.manager_connection(token_info) as (conn, domain_id):
        return await domain_monitoring.manager_forecast(conn, domain_id)


@router.get("/admin/domain-quotas", dependencies=[Depends(require_admin)])
async def admin_domain_quota_summary(
    domain_id: Annotated[list[str] | None, Query(max_length=200)] = None,
    conn=Depends(get_admin_os_conn),
    cm: CacheMode = Depends(cache_mode),
):
    """Limits, allocations and use of every domain. Repeat ``domain_id`` to ask again for unfinished rows."""
    return await domain_quota_summary.summary(
        conn, domain_ids=set(domain_id) if domain_id else None, refresh=cm.refresh
    )


@router.get("/admin/domain-quotas/{domain_id}/projects", dependencies=[Depends(require_admin)])
async def admin_domain_project_quotas(
    domain_id: str,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=domain_quota_summary.PROJECT_PAGE)] = domain_quota_summary.PROJECT_PAGE,
    conn=Depends(get_admin_os_conn),
    cm: CacheMode = Depends(cache_mode),
):
    """One page of projects of any domain that holds projects, also without a domain limit."""
    return await domain_quota_summary.project_page(conn, domain_id, offset=offset, limit=limit, refresh=cm.refresh)


@router.get("/admin/domains/{domain_id}/quotas", dependencies=[Depends(require_admin)])
async def admin_domain_quotas(domain_id: str, conn=Depends(get_admin_os_conn)):
    return await domain_quotas.snapshot(conn, domain_id)


@router.put("/admin/domains/{domain_id}/quotas")
async def set_domain_ceiling(
    domain_id: str, req: PolicyUpdate, token_info: dict = Depends(require_admin), conn=Depends(get_admin_os_conn)
):
    result = await domain_quotas.update_policy(
        conn,
        domain_id,
        req.revision,
        req.ceilings,
        confirm_over_allocation=req.confirm_over_allocation,
        cleared=req.cleared,
    )
    await _record(
        token_info,
        "domain.quota_limit",
        resource_type="domain",
        resource_id=domain_id,
        extra={
            "limits": result["ceilings"],
            "revision": result["revision"],
            "confirmed_over_allocation": req.confirm_over_allocation,
            "over_allocated": result["over_allocated"],
        },
    )
    return result


@router.post("/admin/domains/{domain_id}/quotas/operations/{operation_id}/retry")
async def retry_native_operation(
    domain_id: str, operation_id: str, token_info: dict = Depends(require_admin), conn=Depends(get_admin_os_conn)
):
    result = await domain_quotas.retry_operation(conn, domain_id, operation_id)
    await record_project_change(token_info, result["project_id"], result, {"retry_of": operation_id}, exception=True)
    return result


@router.post(
    "/admin/domains/{domain_id}/quotas/operations/{operation_id}/reconcile", dependencies=[Depends(require_admin)]
)
async def reconcile_native_operation(
    domain_id: str, operation_id: str, req: OperationReconcile, conn=Depends(get_admin_os_conn)
):
    if not req.native_calls_settled:
        raise HTTPException(422, "quota_native_settlement_confirmation_required")
    return await domain_quotas.reconcile_operation(conn, domain_id, operation_id)
