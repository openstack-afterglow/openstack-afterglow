"""Authenticated compatibility proxy for tenant-facing Drover routes."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from app.api.deps import get_token_info
from app.services.service_proxy import proxy

router = APIRouter(dependencies=[Depends(get_token_info)])

_PROXY_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"]


@router.api_route("", methods=_PROXY_METHODS)
@router.api_route("/{path:path}", methods=_PROXY_METHODS)
async def proxy_drover(path: str = "", *, request: Request) -> Response:
    upstream_path = "/v1/" if not path else f"/v1/{path}"
    parts = path.rstrip("/").split("/")
    application_route = parts[0] == "application-templates" or (
        len(parts) >= 3 and parts[0] == "clusters" and parts[2] == "applications"
    )
    if application_route:
        return await proxy("drover", request, upstream_path, sensitive=True)
    return await proxy("drover", request, upstream_path)
