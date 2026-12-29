"""Consumer MCP tool catalogue versions, independent of the wire protocol."""

LEGACY_CATALOGUE_VERSION = 1
LATEST_CATALOGUE_VERSION = 5

RESERVATION_FEATURES = (
    "Find high-performance computing resources and available time slots.",
    "View your bookings and their SSH connection information.",
    "Create, extend or cancel your bookings after preview and confirmation (write consent required).",
)


PROJECT_SERVICE_FEATURE = "Manage Drover and Waygate resources and inspect Palimpsest packages and keys."
BOOKING_KEY_FEATURE = "Add SSH public keys to your own booking (write consent and confirmation required)."
BOOKING_FINISH_FEATURE = "End your own running booking now after preview and confirmation (write consent required)."
NEW_FEATURES = (
    *RESERVATION_FEATURES,
    PROJECT_SERVICE_FEATURE,
    BOOKING_KEY_FEATURE,
    BOOKING_FINISH_FEATURE,
)


def catalogue_instructions(current: int) -> str:
    text = f"Tool catalogue version: {current}. Latest: {LATEST_CATALOGUE_VERSION}. "
    if current < LATEST_CATALOGUE_VERSION:
        text += (
            "Reconnect and approve access again, or create and configure a new personal MCP key, to get new features. "
        )
    return (
        text
        + "Version 2: "
        + " ".join(RESERVATION_FEATURES)
        + f" Version 3: {PROJECT_SERVICE_FEATURE} Version 4: {BOOKING_KEY_FEATURE}"
        + f" Version 5: {BOOKING_FINISH_FEATURE} See afterglow_capabilities_get for the tool list."
    )
