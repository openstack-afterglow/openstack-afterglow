"""Which flavors a Heat template would create servers with.

A template is another way in which a person chooses a flavor, so high-performance sizes are refused in it as well. What
cannot be read from the template and its parameters is refused too: otherwise a level of indirection would be enough to
avoid the rule.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from typing import Any

UNREADABLE = (
    "Write the server flavor in the template as a name or ID, or as {get_param: <name>} with a plain parameter value. "
    "Afterglow must know the size of every server before it submits the stack."
)
# Where a server's size is written. Services such as Trove or Magnum create the servers behind their own resources, and a
# person does not get such a server, so their types are not listed.
_SERVERS = {
    "OS::Nova::Server": "flavor",
    "AWS::EC2::Instance": "InstanceType",
    "AWS::AutoScaling::LaunchConfiguration": "InstanceType",
}
_SENLIN_SERVER = "os.nova.server"
# Properties whose value is the definition of further resources.
_DEFINITION_KEYS = frozenset({"resource_def", "resource"})
_MAX_NESTED = 8


class UnreadableFlavor(ValueError):
    """The template hides a size."""

    def __init__(self) -> None:
        super().__init__(UNREADABLE)


def _is_template(kind: str) -> bool:
    return "/" in kind or kind.endswith((".yaml", ".yml", ".template"))


def _is_resource_type(kind: str) -> bool:
    return "::" in kind or _is_template(kind)


def _literal(value: Any, parameters: Mapping[str, Any], defaults: Mapping[str, Any]) -> str:
    if isinstance(value, Mapping):
        name = value.get("get_param")
        if len(value) != 1 or not isinstance(name, str):
            raise UnreadableFlavor
        definition = defaults.get(name)
        value = parameters.get(name, definition.get("default") if isinstance(definition, Mapping) else None)
    if isinstance(value, bool) or not isinstance(value, (str, int)) or not str(value).strip():
        raise UnreadableFlavor
    return str(value).strip()


def flavor_references(
    template: Mapping[str, Any],
    parameters: Mapping[str, Any],
    parse: Callable[[str], dict[str, Any]],
    depth: int = 0,
) -> set[str]:
    """Names or IDs of the flavors of every server in the template, also in groups and nested stacks."""
    if depth > _MAX_NESTED:
        raise UnreadableFlavor
    declared = template.get("parameters")
    defaults = declared if isinstance(declared, Mapping) else {}
    found: set[str] = set()

    def definitions(value: Any) -> Iterator[Mapping[str, Any]]:
        """Every mapping that defines a resource, at any depth."""
        if isinstance(value, Mapping):
            kind = value.get("type")
            if "type" in value and ("properties" in value or not isinstance(kind, str) or _is_resource_type(kind)):
                yield value
            for key, child in value.items():
                if key in _DEFINITION_KEYS and not (isinstance(child, Mapping) and isinstance(child.get("type"), str)):
                    raise UnreadableFlavor
                yield from definitions(child)
        elif isinstance(value, list):
            for child in value:
                yield from definitions(child)

    resources = template.get("resources")
    if resources is not None and not isinstance(resources, Mapping):
        raise UnreadableFlavor
    for resource in (resources or {}).values():
        if not isinstance(resource, Mapping):
            raise UnreadableFlavor
        for definition in definitions(resource):
            kind = definition["type"]
            if not isinstance(kind, str) or _is_template(kind):
                raise UnreadableFlavor  # Heat would fetch another template from there.
            properties = definition.get("properties") or {}
            if not isinstance(properties, Mapping):
                raise UnreadableFlavor
            if kind == "OS::Heat::Stack":
                nested = properties.get("template")
                values = properties.get("parameters") or {}
                if not isinstance(nested, str) or not isinstance(values, Mapping):
                    raise UnreadableFlavor
                known = {}
                for name, value in values.items():
                    try:
                        known[name] = _literal(value, parameters, defaults)
                    except UnreadableFlavor:
                        known[name] = {}  # Only matters if the nested stack uses it as a flavor.
                found |= flavor_references(parse(nested), known, parse, depth + 1)
                continue
            key = "flavor" if kind.startswith(_SENLIN_SERVER) else _SERVERS.get(kind)
            if key is not None:
                found.add(_literal(properties.get(key), parameters, defaults))
    return found
