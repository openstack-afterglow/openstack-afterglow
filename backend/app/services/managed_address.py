"""How a floating IP that serves only Afterglow's own SSH is recognized, so that it is never offered to people."""

from __future__ import annotations

from typing import Any

# Set on every private-only GPU resident server; empty until its address is known.
MANAGEMENT_ADDRESS_KEY = "afterglow_gpu_management_address"
_NOTE = "Afterglow management SSH only, not for users. GPU resident "


def floating_ip_note(resident_id: str) -> str:
    return _NOTE + resident_id


def is_management_floating_ip(description: Any) -> bool:
    return isinstance(description, str) and description.startswith(_NOTE)


def user_addresses(addresses: Any, metadata: Any) -> Any:
    """Nova's address map without the management address recorded in the server's metadata."""
    hidden = metadata.get(MANAGEMENT_ADDRESS_KEY) if isinstance(metadata, dict) else None
    if not hidden or not isinstance(addresses, dict):
        return addresses
    return {
        name: [item for item in items if not (isinstance(item, dict) and item.get("addr") == hidden)]
        if isinstance(items, list)
        else items
        for name, items in addresses.items()
    }
