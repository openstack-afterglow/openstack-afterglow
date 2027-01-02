"""Base types of the closed consumer-MCP registry.

Domain tool modules (``tools_*.py``) define their entries with these types; ``registry``
assembles the one closed inventory from them.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.config import get_settings
from app.services.mcp_control_plane.authentication import McpPrincipal
from app.services.mcp_control_plane.catalogue_version import LATEST_CATALOGUE_VERSION, LEGACY_CATALOGUE_VERSION


class McpDomainArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    project_id: str | None = Field(default=None, min_length=1, max_length=64)


class McpDomainOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class McpMutationPreview(BaseModel):
    """Human-reviewable, non-secret mutation plan bound to final revalidation."""

    model_config = ConfigDict(extra="forbid")

    resource_identity: str
    current_state: str | None
    intended_transition: str
    dependent_resources: list[str]
    destructive: bool
    estimated_effect: str | None
    fingerprint: str


@dataclass(frozen=True)
class ConsumerCloudContext:
    principal: McpPrincipal

    @property
    def user_id(self) -> str:
        return self.principal.user_id

    @property
    def project_id(self) -> str:
        return self.principal.project_id

    @asynccontextmanager
    async def openstack_connection(self) -> AsyncIterator[object]:
        """Grant-scoped connection; the registry never exposes a credential string."""
        from app.services.mcp_control_plane.connection import consumer_connection

        async with consumer_connection(self.principal) as conn:
            yield conn


_GRANT_METADATA_TOOLS = frozenset({"afterglow_projects_list", "afterglow_capabilities_get", "afterglow_operation_get"})


@dataclass(frozen=True)
class RegistryEntry:
    name: str
    description: str
    arguments: type[McpDomainArguments]

    output: type[McpDomainOutput]
    minimum_scope: Literal["mcp:read", "mcp:write"]
    effect: Literal["read", "external_mutation"]
    service_flag: str | None
    timeout_seconds: int
    result_max_bytes: int
    handler: Callable[[ConsumerCloudContext, McpDomainArguments], Awaitable[McpDomainOutput]]
    preview_builder: Callable[[ConsumerCloudContext, McpDomainArguments], Awaitable[McpMutationPreview]] | None = None
    destructive: bool = False
    minimum_catalogue_version: int = LEGACY_CATALOGUE_VERSION
    public_confirmation: bool = False
    # Reference metadata only: the handler enforces these itself.
    service_permission: str | None = None
    management_role_required: bool = False

    def __post_init__(self) -> None:
        if self.effect == "external_mutation" and self.preview_builder is None:
            raise ValueError("External MCP mutations require a preview builder")
        if self.effect == "read" and self.preview_builder is not None:
            raise ValueError("Read-only MCP tools cannot define a mutation preview")
        if self.effect == "read" and self.destructive:
            raise ValueError("Read-only MCP tools cannot be destructive")

    @property
    def operation(self) -> Literal["read", "create", "update"] | None:
        """Per-project consent operation; `update` covers changing and deleting existing resources.

        Grant metadata tools (approved projects, enabled domains, this grant's
        own invocation status) read no project resource and need membership only.
        """
        if self.name in _GRANT_METADATA_TOOLS:
            return None
        if self.effect == "read":
            return "read"
        return "create" if self.name.endswith("_create") else "update"

    def mcp_input_schema(self) -> dict[str, Any]:
        """External MCP mutations add the envelope key without widening the domain model."""
        schema = self.input_schema()
        if self.effect != "external_mutation":
            return schema
        properties = dict(schema.get("properties", {}))
        properties["idempotency_key"] = {
            "type": "string",
            "description": "Opaque client-generated replay key (8-128 ASCII characters).",
            "minLength": 8,
            "maxLength": 128,
            "pattern": "^[A-Za-z0-9._:-]{8,128}$",
        }
        if self.public_confirmation:
            properties["confirmation"] = {
                "type": "string",
                "pattern": "^[0-9a-f]{64}$",
                "description": "Omit to preview. After approval, return the confirmation unchanged.",
            }
        schema["properties"] = properties
        schema["required"] = [*schema.get("required", []), "idempotency_key"]
        return schema

    def enabled(self) -> bool:
        return self.service_flag is None or bool(getattr(get_settings(), self.service_flag, False))

    def allowed_for(self, principal: McpPrincipal) -> bool:
        return self.supports_catalogue(principal) and self.enabled() and self.minimum_scope in principal.scopes

    def supports_catalogue(self, principal: McpPrincipal) -> bool:
        return self.minimum_catalogue_version <= principal.catalogue_version <= LATEST_CATALOGUE_VERSION

    def require_allowed(self, principal: McpPrincipal) -> None:
        if principal.catalogue_version < self.minimum_catalogue_version:
            raise ValueError("MCP tool requires a newer catalogue version; reconnect and approve access again.")
        if not self.allowed_for(principal):
            raise ValueError("MCP tool is unavailable")

    def input_schema(self) -> dict[str, Any]:
        return self.arguments.model_json_schema()

    def output_schema(self) -> dict[str, Any]:
        return self.output.model_json_schema()

    def mcp_output_schema(self) -> dict[str, Any]:
        schema = self.output_schema()
        if not self.public_confirmation:
            return schema
        return {
            "type": "object",
            "anyOf": [
                schema,
                {
                    "type": "object",
                    "properties": {
                        "preview": McpMutationPreview.model_json_schema(),
                        "confirmation": {"type": "string"},
                    },
                    "required": ["preview", "confirmation"],
                    "additionalProperties": False,
                },
            ],
        }
