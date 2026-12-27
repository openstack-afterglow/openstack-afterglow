"""Internal K3s service endpoints for Afterglow integration."""

from __future__ import annotations

import asyncio
import hmac
import logging
import re

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import JSONResponse
from openstack.exceptions import ResourceNotFound
from pydantic import BaseModel, ConfigDict

from app.config import get_settings
from app.services import gpu_admission, identity_roles, nova
from app.services.gpu_inventory import (
    GpuQuotaDenied,
    GpuQuotaUnavailable,
    require_gpu_quota,
)
from app.services.resource_policy_store import get_service_project_connection

_logger = logging.getLogger(__name__)

_RESOURCE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

router = APIRouter()


class GpuAdmissionRequest(BaseModel):
    project_id: str
    flavor_id: str


class GpuAdmissionResponse(BaseModel):
    gpu_required: bool


def _require_gpu_admission_token(
    x_afterglow_k3s_admission_token: str | None = Header(None, alias="X-Afterglow-K3s-Admission-Token"),
) -> None:
    configured_token = get_settings().k3s_gpu_admission_token.strip()
    candidate = x_afterglow_k3s_admission_token.strip() if isinstance(x_afterglow_k3s_admission_token, str) else ""
    if (
        not configured_token
        or not candidate
        or not hmac.compare_digest(
            configured_token.encode("utf-8"),
            candidate.encode("utf-8"),
        )
    ):
        raise HTTPException(status_code=401, detail="Unauthorized")


def _get_project_flavor(conn, project_id: str, flavor_id: str):
    """Read native visibility for the target project, not the admin token's scope."""
    try:
        flavor = conn.compute.get_flavor(flavor_id)
    except ResourceNotFound:
        return None
    if flavor is None:
        return None
    if flavor.is_public is not True:
        access = list(conn.compute.get_flavor_access(flavor_id))
        if not any((entry.get("tenant_id") or entry.get("project_id")) == project_id for entry in access):
            return None
    # Older Nova microversions omit specs from flavor details. Do not mistake a
    # metadata failure for a CPU flavor (or swallow it as a missing flavor).
    if not flavor.extra_specs:
        flavor = conn.compute.fetch_flavor_extra_specs(flavor)
    return flavor


@router.post("/gpu-admission", response_model=GpuAdmissionResponse)
async def k3s_gpu_admission(
    req: GpuAdmissionRequest,
    _: None = Depends(_require_gpu_admission_token),
) -> dict[str, bool]:
    """Validate internal K3s node GPU admission against Afterglow quota authority."""

    project_id = req.project_id.strip() if isinstance(req.project_id, str) else ""
    flavor_id = req.flavor_id.strip() if isinstance(req.flavor_id, str) else ""
    if not _RESOURCE_ID_RE.fullmatch(project_id) or not _RESOURCE_ID_RE.fullmatch(flavor_id):
        raise HTTPException(status_code=400, detail="Invalid project_id or flavor_id")

    try:
        conn = await get_service_project_connection()
    except Exception as exc:
        _logger.error("GPU admission service connection unavailable")
        raise HTTPException(status_code=503, detail="OpenStack service connection unavailable") from exc

    try:
        try:
            flavor = await asyncio.to_thread(_get_project_flavor, conn, project_id, flavor_id)
        except Exception as exc:
            _logger.error("GPU admission flavor visibility or metadata unavailable")
            raise HTTPException(status_code=503, detail="OpenStack compute service unavailable") from exc
        if flavor is None:
            raise HTTPException(status_code=400, detail="Flavor not found")

        try:
            gpu_required = await require_gpu_quota(conn, flavor, project_id=project_id)
        except GpuQuotaDenied as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except GpuQuotaUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except HTTPException:
            raise
        except Exception as exc:
            _logger.error("GPU quota decision failed")
            raise HTTPException(status_code=503, detail="GPU quota decision failed") from exc

        return {"gpu_required": bool(gpu_required)}
    finally:
        await asyncio.to_thread(conn.close)


class GpuReservationRequest(GpuAdmissionRequest):
    model_config = ConfigDict(extra="forbid", strict=True)

    provisioning_key: str


class GpuReservationResponse(GpuAdmissionResponse):
    provisioning_key: str


@router.post("/gpu-admission/reservations", response_model=GpuReservationResponse, status_code=201)
async def k3s_gpu_reservation(
    req: GpuReservationRequest,
    _: None = Depends(_require_gpu_admission_token),
):
    """Authorize one Stampede worker Nova POST, but only after the SQL commit."""
    project_id, flavor_id, key = req.project_id, req.flavor_id, req.provisioning_key
    if not _RESOURCE_ID_RE.fullmatch(project_id) or not _RESOURCE_ID_RE.fullmatch(flavor_id):
        raise HTTPException(400, "Invalid project_id or flavor_id")
    if not gpu_admission.KEY_PATTERN.fullmatch(key):
        raise HTTPException(400, "Invalid provisioning_key")

    conn = None
    try:
        conn = await get_service_project_connection()

        def project_flavor():
            flavor = conn.compute.get_flavor(flavor_id)
            if flavor is None or flavor.id != flavor_id:
                raise gpu_admission.NoMatchingFlavor
            if flavor.is_public is not True and not any(
                (entry.get("tenant_id") or entry.get("project_id")) == project_id
                for entry in conn.compute.get_flavor_access(flavor_id)
            ):
                raise gpu_admission.NoMatchingFlavor
            info = nova._flavor_info(conn.compute, flavor, raw=False)
            if not any(
                spec == "pci_passthrough:alias"
                or (
                    spec.startswith("resources")
                    and spec.partition(":")[2] not in {"", "VCPU", "PCPU", "MEMORY_MB", "DISK_GB"}
                )
                for spec in info.extra_specs
            ):
                raise gpu_admission.NoMatchingFlavor
            return info

        async def load_flavor():
            try:
                return await identity_roles._to_completion(asyncio.to_thread(project_flavor))
            except Exception as exc:
                raise gpu_admission.NoMatchingFlavor from exc

        async def check_fit(flavor):
            from app.services.flavor_capacity import evaluate_flavor_capacities

            # Drover submits without an availability-zone override.
            fits = await evaluate_flavor_capacities([flavor], project_id=project_id, availability_zone=None)
            fit = fits.get(flavor.id)
            if fit is not None and fit.status == "insufficient":
                raise gpu_admission.NoFreeGpu
            # Unknown physical fit is not a positive claim. Nova is the scheduler;
            # it can reject the attempt even if quota usage/limits are provable.

        await gpu_admission.reserve(
            conn,
            project_id,
            flavor_id,
            source=gpu_admission.DROVER,
            provisioning_key=key,
            load_flavor=load_flavor,
            check_fit=check_fit,
        )
    except gpu_admission.ReservationExists:
        return JSONResponse(status_code=409, content={"code": "gpu_reservation_exists"})
    except gpu_admission.NoMatchingFlavor:
        return JSONResponse(status_code=409, content={"code": "no_matching_gpu_flavor"})
    except gpu_admission.NoFreeGpu:
        return JSONResponse(status_code=409, content={"code": "no_free_gpu"})
    except GpuQuotaDenied:
        return JSONResponse(status_code=409, content={"code": "gpu_quota_exceeded"})
    except Exception:
        _logger.warning("K3s GPU reservation unavailable")
        return JSONResponse(status_code=503, content={"code": "gpu_reservation_unavailable"})
    finally:
        if conn is not None:
            try:
                await asyncio.to_thread(conn.close)
            except Exception:
                _logger.warning("K3s GPU reservation connection cleanup failed")
    return {"gpu_required": True, "provisioning_key": key}
