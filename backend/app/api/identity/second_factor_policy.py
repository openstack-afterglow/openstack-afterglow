"""System-administrator settings for interactive second-factor enforcement."""

from fastapi import APIRouter, Depends

from app.api.common.errors import public_service_error
from app.api.deps import require_admin
from app.api.identity.iam import IamRoute
from app.models.second_factor_policy import SecondFactorPolicyUpdate
from app.services import domain_auth as svc
from app.services import second_factor_policy

router = APIRouter(route_class=IamRoute)


async def _answer(work):
    try:
        return await work
    except svc.DomainAuthUnavailable as exc:
        raise public_service_error(503, "second_factor_unavailable") from exc
    except svc.DomainAuthError as exc:
        return svc.domain_auth_error_response(exc)


@router.get("/second-factor-policy")
async def policy(actor: dict = Depends(require_admin)):
    return await _answer(second_factor_policy.read_policy())


@router.put("/second-factor-policy")
async def update_policy(req: SecondFactorPolicyUpdate, actor: dict = Depends(require_admin)):
    return await _answer(second_factor_policy.update_policy(req, actor=actor))
