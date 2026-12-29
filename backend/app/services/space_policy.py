"""Which kind of space a request is about, and which features that space does not offer.

This is the one answer for API routes, MCP tools, workers and CLI paths. The kind of a
domain comes from ``account_spaces.domain_kind``: the configured account/personal domain
ids first, then the operator's reserved native names and the domain kind marker. A display
name never decides.

Personal projects, the Personal domain and the Accounts domain are separated system spaces:
they offer no GPU/HPC reservation and no project or domain management. Organization and
legacy spaces keep everything. When the kind cannot be read, the gated feature is refused.
"""

import asyncio
from enum import StrEnum

from fastapi import HTTPException

from app.services import account_spaces, keystone

UNAVAILABLE = "space_feature_unavailable"
UNKNOWN = "space_kind_unavailable"


class SpaceKind(StrEnum):
    PERSONAL_PROJECT = "personal_project"
    PERSONAL_DOMAIN = "personal_domain"
    ACCOUNTS_DOMAIN = "accounts_domain"
    ORGANIZATION = "organization"
    LEGACY = "legacy"


_DOMAIN_KINDS = {
    "personal": SpaceKind.PERSONAL_DOMAIN,
    "account": SpaceKind.ACCOUNTS_DOMAIN,
    "organization": SpaceKind.ORGANIZATION,
    "legacy": SpaceKind.LEGACY,
}
RESTRICTED = frozenset({SpaceKind.PERSONAL_PROJECT, SpaceKind.PERSONAL_DOMAIN, SpaceKind.ACCOUNTS_DOMAIN})


def _exact(manager_name: str, resource_id: str):
    try:
        row = getattr(keystone._get_admin_ks_client(), manager_name).get(resource_id)
    except Exception as exc:
        status = getattr(exc, "status_code", None) or getattr(exc, "http_status", None)
        if status == 404:
            raise HTTPException(404, f"{manager_name[:-1]}_not_found") from exc
        raise HTTPException(503, UNKNOWN) from exc
    if account_spaces._field(row, "id") != resource_id:
        raise HTTPException(503, UNKNOWN)
    return row


def _read_domain_kind(domain_id: str) -> str:
    return account_spaces.domain_kind(_exact("domains", domain_id))


def _read_project_domain(project_id: str) -> str:
    domain_id = account_spaces._field(_exact("projects", project_id), "domain_id")
    if not isinstance(domain_id, str) or not domain_id:
        raise HTTPException(503, UNKNOWN)
    return domain_id


def domain_space_sync(domain_id: str) -> SpaceKind:
    if not isinstance(domain_id, str) or not domain_id:
        raise HTTPException(503, UNKNOWN)
    kind = account_spaces.configured_domain_kind(domain_id) or _read_domain_kind(domain_id)
    if kind not in _DOMAIN_KINDS:
        raise HTTPException(503, UNKNOWN)
    return _DOMAIN_KINDS[kind]


def project_space_sync(project_id: str) -> SpaceKind:
    if not isinstance(project_id, str) or not project_id:
        raise HTTPException(503, UNKNOWN)
    kind = domain_space_sync(_read_project_domain(project_id))
    return SpaceKind.PERSONAL_PROJECT if kind == SpaceKind.PERSONAL_DOMAIN else kind


def _refuse(kind: SpaceKind) -> None:
    if kind in RESTRICTED:
        raise HTTPException(403, UNAVAILABLE)


async def allows_deferred_work(domain_id: str) -> bool:
    """A deferred grant/provisioning step cannot proceed without a current classification."""
    try:
        return await asyncio.to_thread(domain_space_sync, domain_id) not in RESTRICTED
    except HTTPException:
        return False


async def require_domain_target(domain_id: str) -> None:
    """The domain a gated feature acts on."""
    _refuse(await asyncio.to_thread(domain_space_sync, domain_id))


async def require_project_target(project_id: str) -> None:
    """The project a gated feature acts on, whoever asks."""
    _refuse(await asyncio.to_thread(project_space_sync, project_id))


async def require_principal(principal: dict) -> None:
    """The caller's own working space.

    A browser principal already carries the ``domain_kind`` proven for this request; an MCP
    actor carries only the domain id, which is read here.
    """
    domain_id = principal.get("domain_id")
    if not isinstance(domain_id, str) or not domain_id:
        raise HTTPException(503, UNKNOWN)
    kind = account_spaces.configured_domain_kind(domain_id) or principal.get("domain_kind")
    if kind in _DOMAIN_KINDS:
        _refuse(_DOMAIN_KINDS[kind])
    else:
        await require_domain_target(domain_id)
