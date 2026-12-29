"""FastAPI dependencies for ``services.space_policy``. Workers and MCP call the service directly."""

from fastapi import Depends

from app.api.deps import get_token_info
from app.services import space_policy


async def require_reservation_space(token_info: dict = Depends(get_token_info)) -> None:
    """Router dependency of every GPU/HPC reservation route."""
    await space_policy.require_principal(token_info)


async def require_managed_domain_path(domain_id: str) -> None:
    """Route dependency for ``{domain_id}`` management routes."""
    await space_policy.require_domain_target(domain_id)


async def require_managed_project_path(project_id: str) -> None:
    """Route dependency for ``{project_id}`` management routes."""
    await space_policy.require_project_target(project_id)
