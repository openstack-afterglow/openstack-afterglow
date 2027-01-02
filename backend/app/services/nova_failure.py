"""Operator-facing detail for a Nova server that failed while building.

``openstack.compute.wait_for_server`` reports only ``Server:<id> transitioned to
failure state ERROR``. Nova may attach a ``fault`` to the server, but Nova saves
the ERROR state before it records the fault, so a lookup made at the instant the
state flips can miss it. Faults from Neutron/HAProxy outages are also raw HTML
error pages. This module turns that into one readable line, and says so when
Nova recorded no fault at all.
"""

from __future__ import annotations

import asyncio
import html
import re
from collections.abc import Awaitable, Callable
from typing import Any

MAX_DETAIL_CHARS = 300
FAULT_ATTEMPTS = 3
FAULT_RETRY_DELAY_SECONDS = 0.5

_HTML_TAG = re.compile(r"<[^>]*>")
_WHITESPACE = re.compile(r"\s+")


def sanitize_fault_text(raw: Any) -> str:
    """Strip HTML markup, collapse whitespace and bound the length."""
    text = html.unescape(_HTML_TAG.sub(" ", str(raw or "")))
    text = _WHITESPACE.sub(" ", text).strip()
    if len(text) > MAX_DETAIL_CHARS:
        return text[: MAX_DETAIL_CHARS - 1].rstrip() + "…"
    return text


def fault_message(server: Any) -> str:
    """Return the sanitized Nova fault message of an SDK server, or ``""``."""
    raw_fault = getattr(server, "fault", None)
    if not raw_fault:
        return ""
    message = raw_fault.get("message", "") if isinstance(raw_fault, dict) else getattr(raw_fault, "message", "")
    return sanitize_fault_text(message)


async def resolve_create_failure_detail(
    fetch_server: Callable[[str], Awaitable[Any]],
    server_id: str | None,
    fallback: str,
    *,
    attempts: int = FAULT_ATTEMPTS,
    delay: float = FAULT_RETRY_DELAY_SECONDS,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
) -> str:
    """Best explanation for a server that failed to build.

    Re-reads the server a few times because the fault can be written just after
    the ERROR state. If the server cannot be read, the original text is kept. If
    Nova recorded no fault, the original text gains an explicit note and the
    server ID so an operator knows where to look.
    """
    if not server_id:
        return fallback
    for attempt in range(attempts):
        if attempt:
            await sleep(delay * attempt)
        try:
            server = await fetch_server(server_id)
        except Exception:
            return fallback
        message = fault_message(server)
        if message:
            return message
    return f"{fallback} (Nova가 실패 원인(fault)을 기록하지 않았습니다. 서버 ID: {server_id}. 해당 컴퓨트 호스트의 nova-compute 로그를 확인하세요)"
