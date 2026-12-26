"""Canonical GPU guest installer, rendered with the Afterglow public origin.

The source keeps a placeholder for the origin. Every served or embedded copy carries the configured public
origin, so a guest that downloaded it registers with the Afterglow that served it without --afterglow-url.
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

INSTALLER_SOURCE = Path(__file__).resolve().parent.parent / "data" / "install-gpu-monitoring.sh"
_PLACEHOLDER = b"__AFTERGLOW_SERVED_ORIGIN__"
_ORIGIN_RE = re.compile(r"^https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?\Z")


def public_origin(value: str | None) -> str:
    """Return the configured origin without a trailing slash, or "" unless it is a plain http(s) origin."""
    origin = (value or "").strip().rstrip("/")
    return origin if _ORIGIN_RE.match(origin) else ""


@cache
def render_installer(origin: str) -> bytes:
    """Installer bytes with ``origin`` as the served default; an empty origin keeps the placeholder."""
    body = INSTALLER_SOURCE.read_bytes()
    if _PLACEHOLDER not in body:
        raise RuntimeError("GPU monitoring installer has no served-origin placeholder")
    if not origin:
        return body
    if not _ORIGIN_RE.match(origin):
        raise ValueError("GPU installer origin must be a plain http(s) origin")
    return body.replace(_PLACEHOLDER, origin.encode(), 1)
