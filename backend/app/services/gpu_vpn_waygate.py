"""Small Waygate client for reservation VPN. Response bodies and transport errors are never logged."""

from __future__ import annotations

import re
import time
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from app.config import get_settings
from app.services import service_proxy

_WRITE_TIMEOUT = 55.0  # Gateway writes create a trust, a VM and ports; the same bound as the browser proxy.
_ENDPOINT_TTL = 300.0
_endpoint: tuple[str, float] | None = None
_PROBE_TTL = {True: 300.0, False: 60.0, None: 30.0}
_probe: tuple[bool | None, float] | None = None
_POLICY_FIELD = "supports_destination_policy"


class Rejected(Exception):
    """Waygate definitely refused the request, so it changed nothing."""

    def __init__(self, status: int, policy_unsupported: bool = False):
        super().__init__(f"waygate refused the request ({status})")
        self.status = status
        self.policy_unsupported = policy_unsupported


class Unknown(Exception):
    """The outcome is not known. Observe again before repeating a create."""


async def _base_url() -> str:
    global _endpoint
    if _endpoint is None or _endpoint[1] <= time.monotonic():
        url = await service_proxy.resolve_service_endpoint("waygate")
        if not url:
            raise Unknown
        _endpoint = (url, time.monotonic() + _ENDPOINT_TTL)
    return _endpoint[0]


async def supports_policy() -> bool | None:
    """Whether the installed Waygate API knows destination policies; None when it cannot be asked.

    An older API silently omits the field, so its own published schema is the only answer available before a gateway
    exists. A gateway's agent still has to confirm enforcement separately.
    """
    global _probe
    if _probe is None or _probe[1] <= time.monotonic():
        found = await _read_schema()
        _probe = (found, time.monotonic() + _PROBE_TTL[found])
    return _probe[0]


async def _read_schema() -> bool | None:
    try:
        parts = urlsplit(await _base_url())
        # The schema is published at the application root, next to the versioned API.
        path = re.sub(r"/v[0-9]+(?:\.[0-9]+)*$", "", parts.path.rstrip("/"))
        url = urlunsplit((parts.scheme, parts.netloc, f"{path}/openapi.json", "", ""))
        async with httpx.AsyncClient(timeout=3.0, verify=get_settings().ssl_verify) as client:
            response = await client.get(url, headers={"accept": "application/json"})
        if response.status_code == 404:
            return False
        if not response.is_success:
            return None
        return _POLICY_FIELD in response.json()["components"]["schemas"]["WaygateServerInfo"]["properties"]
    except (httpx.HTTPError, Unknown, ValueError):
        return None
    except (KeyError, TypeError):
        return False


class Waygate:
    """Calls for one project, made with either the caller's own token or a resident delegation token."""

    def __init__(self, token: str, project_id: str):
        self._headers = {"x-auth-token": token, "x-project-id": project_id, "accept": "application/json"}
        self.project_id = project_id

    async def _call(self, method: str, path: str, body: dict | None = None, *, text: bool = False) -> Any:
        url = service_proxy.join_version_aware_url(await _base_url(), f"/v1/servers{path}")
        timeout = httpx.Timeout(30.0 if method == "GET" else _WRITE_TIMEOUT, connect=5.0)
        try:
            async with httpx.AsyncClient(timeout=timeout, verify=get_settings().ssl_verify) as client:
                response = await client.request(method, url, json=body, headers=self._headers)
        except httpx.HTTPError:
            raise Unknown from None
        if response.is_success:
            if text:
                return response.text
            try:
                return response.json() if response.content else None
            except ValueError:
                raise Unknown from None
        if response.status_code in {408, 429} or not 400 <= response.status_code < 500:
            raise Unknown
        raise Rejected(response.status_code, "destination_policy_unsupported" in response.text[:2000])

    def _owned(self, items: Any) -> list[dict]:
        if not isinstance(items, list) or any(
            not isinstance(item, dict) or item.get("project_id") != self.project_id for item in items
        ):
            raise Unknown
        return items

    def _one(self, item: Any) -> dict:
        return self._owned([item])[0]

    async def servers(self) -> list[dict]:
        return self._owned(await self._call("GET", ""))

    async def server(self, server_id: str) -> dict | None:
        try:
            return self._one(await self._call("GET", f"/{server_id}"))
        except Rejected as exc:
            if exc.status == 404:
                return None
            raise

    async def create_server(self, name: str) -> dict:
        return self._one(await self._call("POST", "", {"name": name}))

    async def delete_server(self, server_id: str) -> None:
        await self._delete(f"/{server_id}")

    async def networks(self, server_id: str) -> list[dict]:
        return self._owned(await self._call("GET", f"/{server_id}/networks"))

    async def attach(self, server_id: str, network_id: str, subnet_id: str | None) -> dict:
        body = {"network_id": network_id, "subnet_id": subnet_id, "nat_mode": "snat", "allowed_ips": []}
        return self._one(await self._call("POST", f"/{server_id}/networks", body))

    async def detach(self, server_id: str, attachment_id: int) -> None:
        await self._delete(f"/{server_id}/networks/{attachment_id}")

    async def diagnostics(self, server_id: str) -> dict:
        answer = await self._call("GET", f"/{server_id}/diagnostics")
        if not isinstance(answer, dict):
            raise Unknown
        return answer

    async def clients(self, server_id: str) -> list[dict]:
        return self._owned(await self._call("GET", f"/{server_id}/clients"))

    async def create_client(self, server_id: str, name: str, owner: str) -> dict:
        # Always create closed. A Waygate without the field rejects it instead of creating an open profile.
        body = {"name": name, "owner_user_id": owner, "allowed_destinations": []}
        return self._one(await self._call("POST", f"/{server_id}/clients", body))

    async def update_client(self, server_id: str, client_id: str, body: dict) -> dict:
        return self._one(await self._call("PATCH", f"/{server_id}/clients/{client_id}", body))

    async def delete_client(self, server_id: str, client_id: str) -> None:
        await self._delete(f"/{server_id}/clients/{client_id}")

    async def client_config(self, server_id: str, client_id: str) -> str:
        return await self._call("GET", f"/{server_id}/clients/{client_id}/config", text=True)

    async def _delete(self, path: str) -> None:
        try:
            await self._call("DELETE", path)
        except Rejected as exc:
            if exc.status != 404:
                raise
