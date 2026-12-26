"""Consumer-MCP tools: Nova resize/console log, Glance image lifecycle and Cinder snapshot/backup creation."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from functools import partial
from hashlib import sha256
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import HTTPException
from keystoneauth1.exceptions.catalog import CatalogException
from openstack.exceptions import EndpointNotFound
from pydantic import AfterValidator, Field, model_validator

from app.models.compute import FlavorInfo
from app.services import flavor_eligibility, high_performance, instance_resize, nova
from app.services.mcp_control_plane.catalog import _field, _flavor_visible
from app.services.mcp_control_plane.compute import McpComputeError, _safe_server
from app.services.mcp_control_plane.registry_types import (
    ConsumerCloudContext,
    McpDomainArguments,
    McpDomainOutput,
    McpMutationPreview,
    RegistryEntry,
)
from app.services.mcp_control_plane.sdk import McpSdkDispatchCancelled, check_mutation_dispatch, run_sdk
from app.services.mcp_control_plane.storage import McpStorageError, _get_backup, _get_snapshot, _get_volume
from app.services.waygate_managed import WaygateManagedResourceError, require_server_not_waygate_managed
from app.utils.log import mask_str

_CONSOLE_MAX_BYTES = 60 * 1024
_CONSOLE_URL = re.compile(r"[a-z][a-z0-9+.-]*://[^\s\"'<>]+", re.IGNORECASE)
_PRIVATE_KEY_MARKER = re.compile(r"-----(BEGIN|END) [A-Z0-9 ]*PRIVATE KEY-----")


class ComputeExtraError(ValueError):
    """A safe error for a rejected compute, image or storage operation."""


def _nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("Text must not be blank")
    return value


def _flavor_id(value: str) -> str:
    if value.strip() in {"", ".", ".."}:
        raise ValueError("Flavor ID is invalid")
    return value


Name = Annotated[
    str, Field(min_length=1, max_length=255, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$"), AfterValidator(_nonblank)
]
Visibility = Literal["private", "shared"]


class ServerArguments(McpDomainArguments):
    server_id: UUID = Field(strict=False)


class ResizeArguments(ServerArguments):
    # Nova also permits legacy non-UUID flavor IDs.
    flavor_id: Annotated[
        str, Field(min_length=1, max_length=255, pattern=r"^[a-zA-Z0-9._ -]+$"), AfterValidator(_flavor_id)
    ]


class ResizeOutput(McpDomainOutput):
    id: str
    status: str
    requested_action: Literal["resize", "resize_confirm", "resize_revert"]
    flavor_id: str | None = None


class ConsoleArguments(ServerArguments):
    lines: int = Field(default=100, ge=1, le=500)


class ConsoleOutput(McpDomainOutput):
    server_id: str
    output: str
    truncated: bool


class ImageCreateArguments(ServerArguments):
    name: Name


class ImageArguments(McpDomainArguments):
    image_id: UUID = Field(strict=False)


class ImageUpdateArguments(ImageArguments):
    name: Name | None = None
    min_disk: int | None = Field(default=None, ge=0, le=2**31 - 1)
    min_ram: int | None = Field(default=None, ge=0, le=2**31 - 1)
    tags: list[Name] | None = Field(default=None, max_length=128)
    visibility: Visibility | None = None

    @model_validator(mode="after")
    def require_changes(self) -> ImageUpdateArguments:
        if all(getattr(self, name) is None for name in ("name", "min_disk", "min_ram", "tags", "visibility")):
            raise ValueError("Provide at least one image field to update")
        return self


class ImageMutationOutput(McpDomainOutput):
    id: str
    name: str | None
    status: str
    visibility: Visibility
    requested_action: Literal["create", "update", "delete"]


class VolumeCreateChildArguments(McpDomainArguments):
    volume_id: UUID = Field(strict=False)
    name: Name


class SnapshotCreateArguments(VolumeCreateChildArguments):
    description: str | None = Field(default=None, max_length=255)
    force: bool = False


class BackupCreateArguments(VolumeCreateChildArguments):
    incremental: bool = False


class VolumeChildOutput(McpDomainOutput):
    id: str
    name: str | None
    status: str
    source_volume_id: str
    size_gb: int
    created_at: str | None
    requested_action: Literal["create"] = "create"


@asynccontextmanager
async def _cloud(context: ConsumerCloudContext, service: str) -> AsyncIterator[Any]:
    try:
        async with context.openstack_connection() as conn:
            yield conn
    except (ComputeExtraError, McpComputeError, McpStorageError, McpSdkDispatchCancelled, WaygateManagedResourceError):
        raise
    except (EndpointNotFound, CatalogException) as exc:
        raise ComputeExtraError(f"{service} is unavailable for this project") from exc
    except Exception as exc:
        raise ComputeExtraError(f"{service} operation is unavailable") from exc


def _preview(
    identity: str,
    state: str,
    action: str,
    effect: str,
    *,
    details: dict[str, Any] | None = None,
    dependencies: list[str] | None = None,
    destructive: bool = False,
) -> McpMutationPreview:
    fingerprint = sha256(
        json.dumps(
            {"identity": identity, "state": state, "action": action, "details": details},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return McpMutationPreview(
        resource_identity=identity,
        current_state=state,
        intended_transition=action,
        dependent_resources=dependencies or [],
        destructive=destructive,
        estimated_effect=effect,
        fingerprint=fingerprint,
    )


def _owned_server(conn: Any, project_id: str, server_id: str) -> tuple[Any, str]:
    server = conn.compute.get_server(server_id)
    if _field(server, "id") != server_id:
        raise ComputeExtraError("Nova server identity cannot be proven")
    summary = _safe_server(server, project_id=project_id)
    return server, summary["status"].upper()


def _visible_flavor(conn: Any, project_id: str, flavor_id: str) -> FlavorInfo:
    flavor = conn.compute.get_flavor(flavor_id)
    if _field(flavor, "id") != flavor_id or not _flavor_visible(
        conn, flavor, project_id=project_id, flavor_id=flavor_id
    ):
        raise ComputeExtraError("Nova target flavor is not visible to the project")
    info = nova._flavor_info(conn.compute, flavor, raw=type(flavor) is dict)
    if not flavor_eligibility.is_flavor_frontend_visible(info):
        raise ComputeExtraError("Nova target flavor is not visible to the project")
    return info


def _resize_target(
    conn: Any, project_id: str, server_id: str, flavor_id: str
) -> tuple[FlavorInfo, instance_resize.ResizeTarget, str]:
    server, status = _owned_server(conn, project_id, server_id)
    require_server_not_waygate_managed(server)
    info = nova._server_to_info(server)
    instance_resize.require_resizable(info)
    target = _visible_flavor(conn, project_id, flavor_id)
    flavors = [] if info._flavor_snapshot is not None else nova._list_flavors(conn, project_id=project_id)
    allocation = instance_resize.target_for(info, flavors)
    if instance_resize.target_blockers(target, allocation):
        raise ComputeExtraError("Nova target flavor is not eligible for this resize")
    return target, allocation, status


def _dispatch_resize(
    conn: Any,
    project_id: str,
    server_id: str,
    target: FlavorInfo,
    allocation: instance_resize.ResizeTarget,
    status: str,
) -> None:
    server, current_status = _owned_server(conn, project_id, server_id)
    require_server_not_waygate_managed(server)
    info = nova._server_to_info(server)
    # Eligibility may perform slow quota reads. Refuse a changed server allocation.
    if current_status != status or instance_resize.target_for(info, [allocation.current]) != allocation:
        raise ComputeExtraError("Nova server state changed during resize admission")
    if _visible_flavor(conn, project_id, target.id) != target:
        raise ComputeExtraError("Nova target flavor changed during resize admission")
    check_mutation_dispatch()
    conn.compute.resize_server(server_id, target.id)


async def _resize(
    context: ConsumerCloudContext, arguments: ResizeArguments, *, preview: bool
) -> ResizeOutput | McpMutationPreview:
    server_id = str(arguments.server_id)
    async with _cloud(context, "Nova") as conn:
        try:
            target, allocation, status = await run_sdk(
                _resize_target, conn, context.project_id, server_id, arguments.flavor_id
            )
            await flavor_eligibility.require_flavor_eligible(
                conn, context.project_id, target, current_flavor=allocation.current
            )
        except (
            HTTPException,
            flavor_eligibility.FlavorEligibilityDenied,
            flavor_eligibility.FlavorEligibilityUnavailable,
        ) as exc:
            raise ComputeExtraError("Nova resize is not eligible for this project or server state") from exc
        if refused := await high_performance.refused_text(target, current=allocation.current):
            raise ComputeExtraError(refused)
        if preview:
            return _preview(
                f"nova-server:{server_id}",
                status,
                "resize",
                f"request a Nova resize to flavor {target.id}; confirm or revert after VERIFY_RESIZE",
                details={"flavor": target.id, "current_flavor": allocation.current.id},
                dependencies=[f"nova-flavor:{target.id}"],
            )
        await run_sdk(_dispatch_resize, conn, context.project_id, server_id, target, allocation, status)
    return ResizeOutput(id=server_id, status=status, flavor_id=arguments.flavor_id, requested_action="resize")


def _finish_resize_worker(
    conn: Any,
    project_id: str,
    server_id: str,
    *,
    confirm: bool,
    preview: bool,
) -> ResizeOutput | McpMutationPreview:
    server, status = _owned_server(conn, project_id, server_id)
    require_server_not_waygate_managed(server)
    if status != "VERIFY_RESIZE":
        raise ComputeExtraError("Nova server must be in VERIFY_RESIZE")
    action = "resize_confirm" if confirm else "resize_revert"
    if preview:
        return _preview(
            f"nova-server:{server_id}",
            status,
            action,
            "finalize the resize and discard the rollback copy"
            if confirm
            else "restore the original server allocation",
            details={"updated_at": _field(server, "updated_at")},
        )
    check_mutation_dispatch()
    if confirm:
        conn.compute.confirm_server_resize(server_id)
    else:
        conn.compute.revert_server_resize(server_id)
    return ResizeOutput(id=server_id, status=status, requested_action=action)


async def _finish_resize(
    context: ConsumerCloudContext, arguments: ServerArguments, *, confirm: bool, preview: bool
) -> ResizeOutput | McpMutationPreview:
    async with _cloud(context, "Nova") as conn:
        return await run_sdk(
            _finish_resize_worker, conn, context.project_id, str(arguments.server_id), confirm=confirm, preview=preview
        )


def _console_tail(text: str, lines: int) -> tuple[str, bool]:
    end = len(text) - int(text.endswith("\n"))
    for _ in range(lines):
        end = text.rfind("\n", 0, end)
        if end == -1:
            break
    text = text[end + 1 :]
    # Remove partial PEM blocks too: Nova may start in the middle of one.
    start = None
    cutoff = 0
    for marker in _PRIVATE_KEY_MARKER.finditer(text):
        if marker[1] == "BEGIN":
            if start is None:
                start = marker.start()
        elif start is None:
            cutoff = marker.end()
        else:
            start = None
    if cutoff:
        text = "***" + text[cutoff:start]
    elif start is not None:
        text = text[:start] + "***"
    tail = mask_str(_CONSOLE_URL.sub("***", text))
    # JSON escaping can expand control characters and Unicode. Bound the wire
    # representation, leaving space for envelope fields in the registry limit.
    if len(json.dumps(tail)) - 2 <= _CONSOLE_MAX_BYTES:
        return tail, end != -1
    lower, upper = max(1, len(tail) - _CONSOLE_MAX_BYTES), len(tail)
    while lower < upper:
        middle = (lower + upper) // 2
        if len(json.dumps(tail[middle:])) - 2 > _CONSOLE_MAX_BYTES:
            lower = middle + 1
        else:
            upper = middle
    return tail[lower:], True


def _console_worker(conn: Any, project_id: str, server_id: str, lines: int) -> ConsoleOutput:
    _owned_server(conn, project_id, server_id)
    output = conn.compute.get_server_console_output(server_id, length=lines)
    text = _field(output, "output")
    if not isinstance(text, str):
        raise ComputeExtraError("Nova console output is malformed")
    tail, truncated = _console_tail(text, lines)
    return ConsoleOutput(server_id=server_id, output=tail, truncated=truncated)


async def _console_log_get(context: ConsumerCloudContext, arguments: ConsoleArguments) -> ConsoleOutput:
    async with _cloud(context, "Nova") as conn:
        return await run_sdk(_console_worker, conn, context.project_id, str(arguments.server_id), arguments.lines)


def _owned_image(conn: Any, project_id: str, image_id: str) -> Any:
    image = conn.image.get_image(image_id)
    if _field(image, "id") != image_id or _field(image, "owner") != project_id:
        raise ComputeExtraError("Glance image identity and project ownership cannot be proven")
    if _field(image, "visibility") not in ("private", "shared"):
        raise ComputeExtraError("Only private or shared Glance images can be managed")
    return image


def _image_output(image: Any, action: Literal["create", "update", "delete"]) -> ImageMutationOutput:
    return ImageMutationOutput(
        id=_field(image, "id"),
        name=_field(image, "name"),
        status=_field(image, "status"),
        visibility=_field(image, "visibility"),
        requested_action=action,
    )


def _image_create_worker(
    conn: Any, project_id: str, server_id: str, name: str, *, preview: bool
) -> ImageMutationOutput | McpMutationPreview:
    try:
        server, status = _owned_server(conn, project_id, server_id)
    except (EndpointNotFound, CatalogException) as exc:
        raise ComputeExtraError("Nova is unavailable for this project") from exc
    require_server_not_waygate_managed(server)
    if conn.image is None:
        raise ComputeExtraError("Glance is unavailable for this project")
    if preview:
        return _preview(
            f"nova-server:{server_id}",
            status,
            "create",
            "request a Glance image snapshot from this Nova server",
            details={"name": name},
        )
    check_mutation_dispatch()
    created = conn.compute.create_server_image(server_id, name=name)
    image_id = str(UUID(_field(created, "id")))
    return _image_output(_owned_image(conn, project_id, image_id), "create")


async def _image_create(
    context: ConsumerCloudContext, arguments: ImageCreateArguments, *, preview: bool
) -> ImageMutationOutput | McpMutationPreview:
    async with _cloud(context, "Glance") as conn:
        return await run_sdk(
            _image_create_worker, conn, context.project_id, str(arguments.server_id), arguments.name, preview=preview
        )


def _image_change_worker(
    conn: Any, project_id: str, image_id: str, changes: dict[str, Any] | None, *, preview: bool
) -> ImageMutationOutput | McpMutationPreview:
    image = _owned_image(conn, project_id, image_id)
    delete = changes is None
    if delete:
        protected = _field(image, "is_protected")
        if protected is None:
            protected = _field(image, "protected")
        if protected is not False:
            raise ComputeExtraError("Glance image must be unprotected before deletion")
    if preview:
        if delete:
            effect = "delete this Glance image"
        else:
            effect = "update Glance image fields: " + ", ".join(changes)
            if "visibility" in changes:
                effect += f"; set visibility to {changes['visibility']}"
        return _preview(
            f"glance-image:{image_id}",
            _field(image, "status"),
            "delete" if delete else "update",
            effect,
            details={"visibility": _field(image, "visibility"), "changes": changes},
            destructive=delete,
        )
    check_mutation_dispatch()
    if delete:
        conn.image.delete_image(image_id, ignore_missing=False)
        return _image_output(image, "delete")
    conn.image.update_image(image, **changes)
    return _image_output(_owned_image(conn, project_id, image_id), "update")


async def _image_change(
    context: ConsumerCloudContext, arguments: ImageArguments, *, preview: bool
) -> ImageMutationOutput | McpMutationPreview:
    changes = None
    if isinstance(arguments, ImageUpdateArguments):
        changes = arguments.model_dump(exclude={"project_id", "image_id"}, exclude_none=True)
    async with _cloud(context, "Glance") as conn:
        return await run_sdk(
            _image_change_worker, conn, context.project_id, str(arguments.image_id), changes, preview=preview
        )


def _volume_child_worker(
    conn: Any, project_id: str, arguments: SnapshotCreateArguments | BackupCreateArguments, *, preview: bool
) -> VolumeChildOutput | McpMutationPreview:
    volume_id = str(arguments.volume_id)
    volume = _get_volume(conn, project_id=project_id, volume_id=volume_id)
    if volume["id"] != volume_id:
        raise ComputeExtraError("Cinder volume identity cannot be proven")
    status = volume["status"]
    snapshot = isinstance(arguments, SnapshotCreateArguments)
    if status != "available" and not (snapshot and arguments.force and status == "in-use"):
        raise ComputeExtraError("Cinder volume state does not permit this operation")

    attributes = {"volume_id": volume_id, "name": arguments.name}
    if snapshot:
        kind = "snapshot"
        attributes["is_forced"] = status == "in-use"
        if arguments.description is not None:
            attributes["description"] = arguments.description
    else:
        kind = "backup"
        attributes.update(is_incremental=arguments.incremental, force=False)
    if preview:
        if snapshot:
            mode = "forced in-use " if attributes["is_forced"] else ""
        else:
            mode = "incremental " if arguments.incremental else "full "
        return _preview(
            f"cinder-volume:{volume_id}",
            status,
            "create",
            f"request a {mode}Cinder {kind} of this volume",
            details={"kind": kind, **attributes},
        )
    storage = conn.block_storage
    check_mutation_dispatch()
    if snapshot:
        child = storage.create_snapshot(**attributes)
        get_child = _get_snapshot
    else:
        child = storage.create_backup(**attributes)
        get_child = _get_backup
    child_id = str(UUID(_field(child, "id")))
    safe = get_child(conn, project_id=project_id, **{f"{kind}_id": child_id})
    if safe["id"] != child_id or safe["source_volume_id"] != volume_id:
        raise ComputeExtraError("Cinder created resource identity and parent cannot be proven")
    return VolumeChildOutput.model_validate(safe)


async def _volume_child_create(
    context: ConsumerCloudContext, arguments: SnapshotCreateArguments | BackupCreateArguments, *, preview: bool
) -> VolumeChildOutput | McpMutationPreview:
    async with _cloud(context, "Cinder") as conn:
        return await run_sdk(_volume_child_worker, conn, context.project_id, arguments, preview=preview)


def _mutation(
    name: str,
    description: str,
    arguments: type[McpDomainArguments],
    output: type[McpDomainOutput],
    worker: Callable[..., Awaitable[McpDomainOutput | McpMutationPreview]],
    *,
    destructive: bool = False,
) -> RegistryEntry:
    return RegistryEntry(
        name=name,
        description=description,
        arguments=arguments,
        output=output,
        minimum_scope="mcp:write",
        effect="external_mutation",
        service_flag=None,
        timeout_seconds=30,
        result_max_bytes=64 * 1024,
        handler=partial(worker, preview=False),
        preview_builder=partial(worker, preview=True),
        destructive=destructive,
    )


ENTRIES: tuple[RegistryEntry, ...] = (
    _mutation(
        "afterglow_vm_resize",
        "Request a Nova server resize to an eligible project-visible flavor while the server is active or shut off.",
        ResizeArguments,
        ResizeOutput,
        _resize,
    ),
    _mutation(
        "afterglow_vm_resize_confirm",
        "Confirm a Nova server resize in VERIFY_RESIZE and commit the new flavor.",
        ServerArguments,
        ResizeOutput,
        partial(_finish_resize, confirm=True),
    ),
    _mutation(
        "afterglow_vm_resize_revert",
        "Revert a Nova server resize in VERIFY_RESIZE to restore the original allocation.",
        ServerArguments,
        ResizeOutput,
        partial(_finish_resize, confirm=False),
    ),
    RegistryEntry(
        name="afterglow_vm_console_log_get",
        description="Read a bounded tail of the Nova server serial console log without exposing a console URL.",
        arguments=ConsoleArguments,
        output=ConsoleOutput,
        minimum_scope="mcp:read",
        effect="read",
        service_flag=None,
        timeout_seconds=15,
        result_max_bytes=64 * 1024,
        handler=_console_log_get,
    ),
    _mutation(
        "afterglow_image_create",
        "Request a named Glance image snapshot from a current-project Nova server.",
        ImageCreateArguments,
        ImageMutationOutput,
        _image_create,
    ),
    _mutation(
        "afterglow_image_update",
        "Update a current-project Glance image name, minimum disk, minimum RAM, tags, or private/shared visibility.",
        ImageUpdateArguments,
        ImageMutationOutput,
        _image_change,
    ),
    _mutation(
        "afterglow_image_delete",
        "Delete an unprotected private or shared Glance image owned by the current project.",
        ImageArguments,
        ImageMutationOutput,
        _image_change,
        destructive=True,
    ),
    _mutation(
        "afterglow_volume_snapshot_create",
        "Request a Cinder snapshot of a current-project volume, including in-use volumes only if explicitly forced.",
        SnapshotCreateArguments,
        VolumeChildOutput,
        _volume_child_create,
    ),
    _mutation(
        "afterglow_volume_backup_create",
        "Request a full or incremental Cinder backup of an available current-project volume.",
        BackupCreateArguments,
        VolumeChildOutput,
        _volume_child_create,
    ),
)
