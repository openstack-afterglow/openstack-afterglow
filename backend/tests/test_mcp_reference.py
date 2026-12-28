"""The public MCP reference must describe the registry that is actually served."""

import importlib.util
import json
from pathlib import Path

import jsonschema

from app.services.mcp_control_plane import registry

ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "generate_mcp_reference", ROOT / "backend/scripts/generate_mcp_reference.py"
)
generator = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(generator)


def _tools():
    reference = json.loads(generator.OUTPUT.read_text(encoding="utf-8"))
    return {tool["name"]: tool for service in reference["services"] for tool in service["tools"]}


def test_checked_in_reference_matches_registry():
    assert generator.OUTPUT.read_text(encoding="utf-8") == generator.render(), (
        "MCP reference is stale: cd backend && uv run python scripts/generate_mcp_reference.py"
    )


def test_every_registry_tool_is_documented_with_a_valid_example():
    tools = _tools()
    assert set(tools) == {entry.name for entry in registry.registry_entries()}
    for entry in registry.registry_entries():
        arguments = tools[entry.name]["example"]["params"]["arguments"]
        jsonschema.validate(arguments, entry.mcp_input_schema())


def test_roles_scopes_and_service_permissions_follow_the_registry():
    tools = _tools()
    assert all((tool["effect"] == "write") == (tool["scope"] == "mcp:write") for tool in tools.values())
    assert all(tool["role"] == "project_member" for tool in tools.values() if tool["effect"] == "write")
    assert tools["afterglow_identity_project_member_list"]["role"] == "project_admin"
    assert tools["afterglow_palimpsest_key_revoke"]["servicePermission"] == "palimpsest-keys_admin"
    assert tools["afterglow_waygate_client_create"]["confirmation"] == "two_step"


def test_console_links_point_to_existing_screens():
    routes = ROOT / "frontend/src/routes"
    for tool in _tools().values():
        if tool["console"] is not None:
            assert (routes / tool["console"].lstrip("/") / "+page.svelte").is_file(), (tool["name"], tool["console"])
