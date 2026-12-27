"""Consumer MCP tool catalogue versions, independent of the wire protocol."""

LEGACY_CATALOGUE_VERSION = 1
LATEST_CATALOGUE_VERSION = 2

NEW_FEATURES = (
    "Find high-performance computing resources and available time slots.",
    "View your bookings and their SSH connection information.",
    "Create, extend or cancel your bookings after preview and confirmation (write consent required).",
)


def catalogue_instructions(current: int) -> str:
    text = f"Tool catalogue version: {current}. Latest: {LATEST_CATALOGUE_VERSION}. "
    if current < LATEST_CATALOGUE_VERSION:
        text += (
            "Reconnect and approve access again, or create and configure a new personal MCP key, to get new features. "
        )
    return text + "Version 2: " + " ".join(NEW_FEATURES) + " See afterglow_capabilities_get for the tool list."
