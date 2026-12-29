"""Generate the public MCP tool reference (``/docs/mcp``) from the closed registry.

    cd backend && AFTERGLOW_ALLOW_INSECURE=1 uv run python scripts/generate_mcp_reference.py [--check]

``tests/test_mcp_reference.py`` fails when the checked-in JSON differs from the registry.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.services.mcp_control_plane import registry  # noqa: E402
from app.services.mcp_control_plane.catalogue_version import (  # noqa: E402
    BOOKING_FINISH_FEATURE,
    BOOKING_KEY_FEATURE,
    LATEST_CATALOGUE_VERSION,
    LEGACY_CATALOGUE_VERSION,
    PROJECT_SERVICE_FEATURE,
    RESERVATION_FEATURES,
)

OUTPUT = BACKEND.parent / "frontend" / "src" / "lib" / "docs" / "mcp" / "reference.json"
SOURCES = BACKEND / "app" / "services" / "mcp_control_plane"
UUID_EXAMPLE = "00000000-0000-0000-0000-000000000000"

# Registry domain -> reference page. Operation tracking belongs to the platform page.
SERVICE_ALIASES = {"operations": "platform"}
SERVICE_ORDER = (
    "platform",
    "compute",
    "reservations",
    "storage",
    "network",
    "load_balancer",
    "dns",
    "file_storage",
    "object_storage",
    "database",
    "key_manager",
    "k3s",
    "waygate",
    "palimpsest",
    "orchestration",
    "identity",
)
# Longest matching tool-name prefix decides the console screen; None means the console has none.
CONSOLE_SCREENS: dict[str, str | None] = {
    "": "/dashboard",
    "projects_list": "/dashboard/account/mcp",
    "capabilities_get": "/dashboard/account/mcp",
    "operation_get": "/dashboard/account/mcp",
    "vm_": "/dashboard/compute/instances",
    "flavor_": "/dashboard/compute/instances",
    "image_": "/dashboard/compute/images",
    "keypair_": "/dashboard/compute/keypairs",
    "reservation_": "/dashboard/compute/gpu-reservations",
    "volume_": "/dashboard/volumes",
    "volume_snapshot_": "/dashboard/volumes/snapshots",
    "volume_backup_": "/dashboard/volumes/backups",
    "network_": "/dashboard/network/networks",
    "subnet_": "/dashboard/network/networks",
    "port_": "/dashboard/network/networks",
    "security_group_": "/dashboard/network/security-groups",
    "router_": "/dashboard/network/routers",
    "floating_ip_": "/dashboard/network/floating-ips",
    "load_balancer_": "/dashboard/network/loadbalancers",
    "dns_": None,
    "orchestration_": None,
    "database_instance_": "/dashboard/database/instances",
    "file_storage_": "/dashboard/file-storage",
    "object_storage_": "/dashboard/object-storage/buckets",
    "key_manager_": "/dashboard/secrets",
    "k3s_": "/dashboard/drover",
    "waygate_": "/dashboard/network/waygate",
    "palimpsest_": "/palimpsest/packages",
    "identity_context_": "/dashboard/account",
    "identity_project_member_": "/dashboard/iam/projects",
    "identity_application_credential_": "/dashboard/account/api-access",
}
# Modules whose literal error messages a service's tools can return.
ERROR_MODULES = {
    "platform": ("dashboard.py", "operations.py"),
    "compute": ("compute.py", "catalog.py", "tools_compute_extra.py", "instance_management.py"),
    "reservations": ("tools_reservations.py",),
    "storage": ("storage.py",),
    "network": ("network.py", "network_management.py", "tools_network_routing.py"),
    "load_balancer": ("tools_load_balancer.py",),
    "dns": ("tools_dns.py",),
    "file_storage": ("file_storage.py", "tools_file_storage.py"),
    "object_storage": ("object_storage.py", "tools_object_storage.py"),
    "database": ("database.py",),
    "key_manager": ("key_manager.py",),
    "k3s": ("k3s.py", "tools_project_services.py"),
    "waygate": ("waygate.py", "tools_project_services.py"),
    "palimpsest": ("tools_palimpsest.py",),
    "orchestration": ("tools_orchestration.py",),
    "identity": ("tools_identity.py",),
}
# Errors shared by every service: (id, applies to, literal message, module that owns it).
COMMON_ERRORS = (
    ("token", "all", "MCP bearer token is invalid", "transport.py"),
    ("rate", "all", "MCP request limit exceeded", "transport.py"),
    ("unavailable", "all", "MCP tool is unavailable", "registry_types.py"),
    ("catalogue", "catalogue", "MCP tool requires a newer catalogue version", "registry_types.py"),
    ("consent", "all", "MCP project does not allow", "authority.py"),
    ("timeout", "all", "MCP tool timed out", "registry.py"),
    ("size", "all", "MCP tool result exceeds its safe output limit", "registry.py"),
    ("held", "write", "A resident GPU instance is being resized", "registry.py"),
    ("dispatch", "write", "MCP authority denied before dispatch authorization", "transport.py"),
    ("unknown", "write", "MCP mutation outcome is unknown after dispatch authorization", "transport.py"),
    ("confirmation", "confirm", "MCP confirmation does not match", "transport.py"),
)
_ERROR_NAME = re.compile(r"(Error|Required|Denied)$")


def _module_errors(module: str) -> list[str]:
    """Literal messages of ``raise SomethingError("...")`` and module-level message constants."""
    tree = ast.parse((SOURCES / module).read_text(encoding="utf-8"))
    constants = {
        target.id: node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    found: list[str] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and node.exc.args):
            continue
        name = node.exc.func.attr if isinstance(node.exc.func, ast.Attribute) else getattr(node.exc.func, "id", "")
        if not _ERROR_NAME.search(name):
            continue
        argument = node.exc.args[0]
        if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
            found.append(argument.value)
        elif isinstance(argument, ast.Name) and argument.id in constants:
            found.append(constants[argument.id])
        elif isinstance(argument, ast.JoinedStr):
            found.append(
                "".join(part.value if isinstance(part, ast.Constant) else "…" for part in argument.values).strip()
            )
    return found


def _resolve(schema: dict[str, Any], definitions: dict[str, Any]) -> dict[str, Any]:
    while "$ref" in schema:
        schema = {**definitions[schema["$ref"].rsplit("/", 1)[-1]], **{k: v for k, v in schema.items() if k != "$ref"}}
    return schema


def _variants(schema: dict[str, Any], definitions: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
    schema = _resolve(schema, definitions)
    options = schema.get("anyOf") or schema.get("oneOf")
    if not options:
        return [schema], False
    resolved = [_resolve(option, definitions) for option in options]
    return [option for option in resolved if option.get("type") != "null"], any(
        option.get("type") == "null" for option in resolved
    )


def _type_name(schema: dict[str, Any], definitions: dict[str, Any]) -> str:
    variants, nullable = _variants(schema, definitions)
    names: list[str] = []
    for variant in variants:
        if "enum" in variant or "const" in variant:
            names.append(variant.get("type", "string"))
        elif variant.get("type") == "array":
            names.append(f"{_type_name(variant.get('items', {}), definitions)}[]")
        else:
            names.append(variant.get("format") or variant.get("type") or "object")
    if nullable:
        names.append("null")
    return " | ".join(dict.fromkeys(names))


def _constraints(schema: dict[str, Any], definitions: dict[str, Any]) -> list[str]:
    variants, _ = _variants(schema, definitions)
    result: list[str] = []
    for variant in variants:
        if variant.get("type") == "array":
            variant = {**_resolve(variant.get("items", {}), definitions), **variant}
        if "enum" in variant:
            result.append("enum: " + ", ".join(str(value) for value in variant["enum"]))
        if "const" in variant:
            result.append(f"const: {variant['const']}")
        for key, label in (
            ("minimum", "min"),
            ("maximum", "max"),
            ("minLength", "min length"),
            ("maxLength", "max length"),
            ("minItems", "min items"),
            ("maxItems", "max items"),
            ("pattern", "pattern"),
        ):
            if key in variant:
                result.append(f"{label}: {variant[key]}")
    if "default" in schema and schema["default"] is not None:
        result.append(f"default: {json.dumps(schema['default'])}")
    return list(dict.fromkeys(result))


def _fields(
    schema: dict[str, Any], definitions: dict[str, Any], prefix: str = "", depth: int = 0
) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    for name, value in schema.get("properties", {}).items():
        result.append({"name": prefix + name, "type": _type_name(value, definitions)})
        for variant in _variants(value, definitions)[0]:
            array = variant.get("type") == "array"
            child = _resolve(variant.get("items", {}), definitions) if array else variant
            if child.get("properties") and depth < 2:
                result.extend(_fields(child, definitions, f"{prefix}{name}{'[]' if array else ''}.", depth + 1))
    return result


_NAMED_EXAMPLES: dict[str, Any] = {
    "idempotency_key": "example-20260101-01",
    "cidr": "192.0.2.0/24",
    "remote_ip_prefix": "192.0.2.0/24",
    "gateway_ip": "192.0.2.1",
    "ip_address": "192.0.2.10",
    "fixed_ip_address": "192.0.2.10",
    "access_to": "192.0.2.0/24",
    "expires_at": "2027-01-01T00:00:00+09:00",
    "starts_at": "2027-01-01T00:00:00+09:00",
    "ends_at": "2027-01-02T00:00:00+09:00",
    "email": "admin@example.com",
}
_STRING_CANDIDATES = (
    "example",
    "example.com.",
    "www.example.com.",
    UUID_EXAMPLE,
    UUID_EXAMPLE.replace("-", ""),
    "sha256:" + "0" * 64,
    "0" * 64,
    "192.0.2.10",
    "latest",
)
# Arguments that cross-field validators require beyond the JSON schema.
EXAMPLE_OVERRIDES: dict[str, dict[str, Any]] = {
    "afterglow_dns_zone_create": {"name": "example.com."},
    "afterglow_dns_recordset_create": {"name": "www.example.com.", "records": ["192.0.2.10"]},
    "afterglow_load_balancer_member_create": {"address": "192.0.2.10", "protocol_port": 80},
    "afterglow_reservation_create": {
        "booking": {
            "reservation_id": UUID_EXAMPLE,
            "resident_id": UUID_EXAMPLE,
            "starts_at": "2027-01-01T00:00:00+09:00",
            "ends_at": "2027-01-02T00:00:00+09:00",
            "key_name": "example",
        }
    },
    "afterglow_reservation_key_add": {"key": {"github_username": "octocat"}},
}


def _example(name: str, schema: dict[str, Any], definitions: dict[str, Any]) -> Any:
    variant = _variants(schema, definitions)[0][0]
    if "const" in variant:
        return variant["const"]
    if "enum" in variant:
        return variant["enum"][0]
    kind = variant.get("type")
    if kind == "object" or variant.get("properties"):
        return {
            key: _example(key, value, definitions)
            for key, value in variant.get("properties", {}).items()
            if key in variant.get("required", [])
        }
    if kind == "array":
        return [_example(name, variant.get("items", {}), definitions)] * max(1, variant.get("minItems", 1))
    if kind == "integer" or kind == "number":
        return max(variant.get("minimum", 1), 1) if variant.get("maximum", 1) >= 1 else variant.get("minimum", 0)
    if kind == "boolean":
        return False
    if name in _NAMED_EXAMPLES:
        return _NAMED_EXAMPLES[name]
    if variant.get("format") == "uuid":
        return UUID_EXAMPLE
    if variant.get("format") == "date-time":
        return _NAMED_EXAMPLES["starts_at"]
    for candidate in _STRING_CANDIDATES:
        if "pattern" in variant and not re.search(variant["pattern"], candidate):
            continue
        if variant.get("minLength", 0) <= len(candidate) <= variant.get("maxLength", 10_000):
            return candidate
    raise ValueError(f"No example value for {name}: {variant}")


def _arguments_example(entry: Any, schema: dict[str, Any]) -> dict[str, Any]:
    definitions = schema.get("$defs", {})
    properties = schema.get("properties", {})
    required = [name for name in schema.get("required", [])]
    example = {name: _example(name, properties[name], definitions) for name in required}
    example.update(EXAMPLE_OVERRIDES.get(entry.name, {}))
    transport = ("idempotency_key", "confirmation")

    def valid() -> bool:
        try:
            entry.arguments.model_validate_json(json.dumps({k: v for k, v in example.items() if k not in transport}))
        except ValueError:
            return False
        return True

    if valid():
        return example
    # Update-style models need at least one change: add the first optional attribute that satisfies them.
    for name, value in properties.items():
        if name in example or name in (*transport, "project_id"):
            continue
        try:
            example[name] = _example(name, value, definitions)
        except ValueError:
            continue
        if valid():
            return example
        del example[name]
    raise ValueError(f"Add EXAMPLE_OVERRIDES for {entry.name}")


def _service(name: str) -> str:
    domain = next(domain for prefix, domain in registry._INVENTORY_DOMAIN_PREFIXES if name.startswith(prefix))
    return SERVICE_ALIASES.get(domain, domain)


def _console(short: str) -> str | None:
    return CONSOLE_SCREENS[max((prefix for prefix in CONSOLE_SCREENS if short.startswith(prefix)), key=len)]


def _parameters(
    schema: dict[str, Any], definitions: dict[str, Any], prefix: str = "", depth: int = 0
) -> list[dict[str, Any]]:
    """Argument rows, with the attributes of nested objects under dotted names."""
    required = set(schema.get("required", []))
    rows: dict[str, dict[str, Any]] = {}
    for name, value in schema.get("properties", {}).items():
        row: dict[str, Any] = {
            "name": prefix + name,
            "type": _type_name(value, definitions),
            "required": name in required,
        }
        if constraints := _constraints(value, definitions):
            row["constraints"] = constraints
        if description := _resolve(value, definitions).get("description") or value.get("description"):
            row["description"] = description
        rows[row["name"]] = row
        for variant in _variants(value, definitions)[0]:
            array = variant.get("type") == "array"
            child = _resolve(variant.get("items", {}), definitions) if array else variant
            if not child.get("properties") or depth >= 2:
                continue
            for nested in _parameters(child, definitions, f"{prefix}{name}{'[]' if array else ''}.", depth + 1):
                previous = rows.get(nested["name"])
                if previous is None:
                    rows[nested["name"]] = nested
                else:  # An attribute shared by alternative shapes is required only if every shape requires it.
                    previous["required"] = previous["required"] and nested["required"]
    return list(rows.values())


def _tool(entry: Any) -> dict[str, Any]:
    schema = entry.mcp_input_schema()
    definitions = schema.get("$defs", {})
    params = _parameters(schema, definitions)
    output = entry.output_schema()
    write = entry.effect == "external_mutation"
    if entry.operation is None:
        role = "project_reader"
    elif entry.management_role_required:
        role = "project_admin"
    else:
        role = "project_member" if write else "project_reader"
    flag = entry.service_flag
    return {
        "name": entry.name,
        "description": entry.description,
        "effect": "write" if write else "read",
        "scope": entry.minimum_scope,
        "operation": entry.operation,
        "role": role,
        "servicePermission": entry.service_permission,
        "serviceFlag": flag.removeprefix("service_").removesuffix("_enabled") if flag else None,
        "destructive": entry.destructive,
        "confirmation": "two_step" if entry.public_confirmation else ("direct" if write else None),
        "catalogueVersion": entry.minimum_catalogue_version,
        "timeoutSeconds": entry.timeout_seconds,
        "maxResultBytes": entry.result_max_bytes,
        "params": params,
        "results": _fields(output, output.get("$defs", {})),
        "example": {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": entry.name, "arguments": _arguments_example(entry, schema)},
        },
        "console": _console(entry.name.removeprefix("afterglow_")),
    }


def build_reference() -> dict[str, Any]:
    entries = registry.registry_entries()
    grouped: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        grouped.setdefault(_service(entry.name), []).append(_tool(entry))
    if set(grouped) != set(SERVICE_ORDER):
        raise ValueError(f"SERVICE_ORDER does not match the registry: {sorted(set(grouped) ^ set(SERVICE_ORDER))}")
    for identity, _, message, module in COMMON_ERRORS:
        if message not in (SOURCES / module).read_text(encoding="utf-8"):
            raise ValueError(f"Common MCP error {identity} is no longer raised by {module}")
    return {
        "registryVersion": registry.REGISTRY_VERSION,
        "catalogue": {
            "legacy": LEGACY_CATALOGUE_VERSION,
            "latest": LATEST_CATALOGUE_VERSION,
            "features": {
                "2": list(RESERVATION_FEATURES),
                "3": [PROJECT_SERVICE_FEATURE],
                "4": [BOOKING_KEY_FEATURE],
                "5": [BOOKING_FINISH_FEATURE],
            },
        },
        "commonErrors": [
            {"id": identity, "applies": applies, "message": message} for identity, applies, message, _ in COMMON_ERRORS
        ],
        "services": [
            {
                "id": service,
                "errors": sorted({message for module in ERROR_MODULES[service] for message in _module_errors(module)}),
                "tools": sorted(grouped[service], key=lambda tool: tool["name"]),
            }
            for service in SERVICE_ORDER
        ],
    }


def render() -> str:
    return json.dumps(build_reference(), ensure_ascii=False, indent="\t") + "\n"


def main() -> int:
    content = render()
    if "--check" in sys.argv:
        if OUTPUT.read_text(encoding="utf-8") != content:
            print("MCP reference is stale: run backend/scripts/generate_mcp_reference.py", file=sys.stderr)
            return 1
        return 0
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(content, encoding="utf-8")
    print(f"wrote {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
