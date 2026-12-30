"""Deliver Lumen's usage limit events as announcements to one person, in the console and by mail.

Lumen decides who came close to or reached which limit and offers each event until it is confirmed. This module
finds the recipients (a person, or the current managers of a domain), stores one announcement and one mail
intent per person and event in a single transaction, and only then confirms. The unique ``dedupe_key`` makes a
repeated or concurrent delivery a no-op.

The announcement keeps the values, not only the text: the console renders them in any language, and the mail
uses the language the person last chose in the console, or Korean and English when none is known.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import NAMESPACE_URL, uuid5

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.database import get_session_factory, is_db_available
from app.models.announcement import Announcement
from app.services import mail_delivery, user_locale
from app.services.lumen_ingress import SERVICE_HEADER, sign_lumen_service
from app.services.user_locale import LOCALES, Locale

_logger = logging.getLogger(__name__)

SENDER = "Lumen"
_PATH = "/v1/internal/usage-limit-events"
_INTERVAL_SECONDS = 30
_PAGE = 100
_NAME_LENGTH = 40
# A prepaid balance has no reset; its notice leaves the console after this long.
_NO_RESET_LIFETIME = timedelta(days=31)
# thousands separator, decimal mark
_NUMBER_MARKS = {"nb": ("\u00a0", ","), "vi": (".", ",")}
_FALLBACK: tuple[Locale, ...] = ("ko", "en")


class Event(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int = Field(gt=0)
    kind: Literal["user_monthly", "user_weekly", "api_key_monthly", "api_key_weekly", "domain_monthly"]
    threshold: Literal[80, 100]
    dedupe_key: str = Field(min_length=1, max_length=120)
    audience: Literal["user", "domain_managers"]
    user_id: str | None = Field(default=None, min_length=1, max_length=64)
    domain_id: str | None = Field(default=None, min_length=1, max_length=64)
    label: str | None = Field(default=None, max_length=100)
    used: Decimal | None = Field(default=None, ge=0)
    limit: Decimal | None = Field(default=None, ge=0)
    resets_at: datetime | None = None

    def message(self) -> dict:
        """What the texts are rendered from. Pool numbers stay out unless the reader manages the domain."""
        member = self.kind == "domain_monthly" and self.audience == "user"
        numbers = not member and self.used is not None and self.limit is not None
        return {
            "kind": self.kind,
            "threshold": self.threshold,
            "member": member,
            "manager": self.audience == "domain_managers",
            "name": self.label,
            "used": format(self.used, "f") if numbers else None,
            "limit": format(self.limit, "f") if numbers else None,
            "resets_at": self.resets_at.astimezone(UTC).isoformat() if self.resets_at else None,
        }


# ── Text ─────────────────────────────────────────────────────────────────────
@lru_cache(maxsize=1)
def catalog() -> dict[str, dict[str, str]]:
    path = Path(__file__).resolve().parents[1] / "data" / "usage_limit_notices.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _number(value: str, locale: str) -> str:
    # Rounded down, so a limit that is almost reached never reads as reached.
    text = f"{Decimal(value).quantize(Decimal('0.01'), rounding=ROUND_DOWN):,.2f}".rstrip("0").rstrip(".")
    thousands, decimal = _NUMBER_MARKS.get(locale, (",", "."))
    return text.translate({ord(","): thousands, ord("."): decimal})


def render(message: dict, locale: Locale) -> tuple[str, str]:
    """Title and body of one notice in one language."""
    text = catalog()[locale]
    name = " ".join((message["name"] or "").split()) or "?"  # A mail subject is one line.
    name = name if len(name) <= _NAME_LENGTH else name[: _NAME_LENGTH - 1] + "…"
    limit = text[f"limit.{message['kind']}"].format(name=name)
    variant = f"member.{message['threshold']}" if message["member"] else str(message["threshold"])
    lines = [text[f"body.{variant}"].format(limit=limit)]
    if message["used"] is not None:
        lines.append(
            text["usage"].format(used=_number(message["used"], locale), limit=_number(message["limit"], locale))
        )
    if message["resets_at"]:
        at = datetime.fromisoformat(message["resets_at"]).astimezone(UTC)
        lines.append(text["reset"].format(time=at.strftime("%Y-%m-%d %H:%M UTC")))
    elif not message["member"]:
        lines.append(text["noReset"])
    lines += ["", text["advice"]]
    if not message["manager"]:
        lines.append(text["contact"])
    return text[f"title.{variant}"].format(limit=limit), "\n".join(lines)


def compose(message: dict, locale: Locale | None) -> tuple[str, str]:
    """The stored text, which is also the mail: one known language, or Korean followed by English."""
    parts = [(render(message, item), catalog()[item]["otherLanguages"]) for item in ([locale] if locale else _FALLBACK)]
    title = " / ".join(title for (title, _), _ in parts)
    return title, "\n\n———\n\n".join(f"{body}\n\n{languages}" for (_, body), languages in parts)


def translations(message: dict) -> dict[str, dict[str, str]]:
    return {locale: dict(zip(("title", "body"), render(message, locale), strict=True)) for locale in LOCALES}


# ── Delivery ─────────────────────────────────────────────────────────────────
async def _managers(domain_id: str) -> list[str]:
    from app.services import domain_projects, identity_roles
    from app.services.native_operation import NativeOperation

    async def resolve():
        async with NativeOperation() as operation:
            ks = await operation.run(lambda: operation.ks)
            catalogue = await operation.run(operation.catalog)
            return await operation.run(domain_projects._manager_users, ks, domain_id, catalogue, operation=operation)

    return sorted(await identity_roles._to_completion(resolve()))


async def _notify(user_id: str, event: Event) -> bool:
    """Store the console notice and its mail intent together; ``False`` when this person already has it."""
    key = f"{user_id}:{event.dedupe_key}"
    message = event.message()
    factory = get_session_factory()
    try:
        async with factory() as session, session.begin():
            if await session.scalar(select(Announcement.id).where(Announcement.dedupe_key == key)) is not None:
                return False
            title, body = compose(message, await user_locale.get(session, user_id))
            row = Announcement(
                created_by_user_id=mail_delivery.SYSTEM_ACTOR,
                created_by_username=SENDER,
                title=title,
                body=body,
                severity="danger" if event.threshold == 100 else "warning",
                target_type="user",
                target_id=user_id,
                ends_at=event.resets_at or datetime.now(UTC) + _NO_RESET_LIFETIME,
                is_active=True,
                message_data=message,
                dedupe_key=key,
            )
            session.add(row)
            await session.flush()
            await session.refresh(row)
            await mail_delivery.add_system_announcement_mail(
                session, row, operation_id=str(uuid5(NAMESPACE_URL, "afterglow:usage-limit:" + key))
            )
    except IntegrityError:
        async with factory() as session:
            if await session.scalar(select(Announcement.id).where(Announcement.dedupe_key == key)) is None:
                raise
        return False
    return True


async def deliver(event: Event) -> None:
    if event.resets_at is not None and event.resets_at <= datetime.now(UTC):
        return
    if event.audience == "user":
        recipients = [event.user_id] if event.user_id else []
    else:
        try:
            recipients = await _managers(event.domain_id) if event.domain_id else []
        except HTTPException as exc:
            if exc.status_code not in (403, 404, 409):
                raise
            recipients = []  # The domain is gone or has no managers; nobody is left to tell.
    if not recipients:
        _logger.warning("Lumen usage limit event has no recipient id=%d", event.id)
    for user_id in recipients:
        await _notify(user_id, event)


async def _request(
    client: httpx.AsyncClient, secret: bytes, method: str, url: str, body: bytes = b""
) -> httpx.Response:
    headers = {
        SERVICE_HEADER: sign_lumen_service(secret, timestamp=int(time.time()), method=method, url=url, body=body)
    }
    if body:
        headers["Content-Type"] = "application/json"
    response = await client.request(method, url, content=body or None, headers=headers)
    response.raise_for_status()
    return response


async def collect() -> int:
    """Take the events Lumen offers, deliver and confirm them; returns how many were confirmed."""
    from app.services.service_proxy import join_version_aware_url, resolve_service_endpoint
    from app.services.work_dispatcher import checkpoint

    settings = get_settings()
    secret = settings.service_lumen_ingress_secret.get_secret_value().encode()
    if not secret or get_session_factory() is None or not is_db_available():
        return 0
    endpoint = await resolve_service_endpoint("lumen")
    if not endpoint:
        return 0
    url = join_version_aware_url(endpoint, _PATH)
    async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0), verify=settings.ssl_verify) as client:
        listed = (await _request(client, secret, "GET", f"{url}?limit={_PAGE}")).json()["events"]
        done: list[int] = []
        waiting: set[str | None] = set()
        for item in listed:
            await checkpoint()
            domain_id = item["domain_id"]
            # A manager's notice has the numbers. If it cannot be delivered yet, the shorter one for the same
            # domain's members must not take its place.
            if domain_id is not None and domain_id in waiting:
                continue
            try:
                event = Event.model_validate(item)
                await deliver(event)
            except Exception as exc:
                _logger.warning("Lumen usage limit event deferred id=%s (%s)", item["id"], type(exc).__name__)
                waiting.add(domain_id)
                continue
            done.append(event.id)
        if done:
            await _request(client, secret, "POST", f"{url}/ack", json.dumps({"ids": done}).encode())
    return len(done)


async def loop() -> None:
    failed = False
    while True:
        try:
            await collect()
            failed = False
        except Exception as exc:
            # Said once per outage: an older Lumen without these routes answers 404 until it is upgraded.
            if not failed:
                status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                _logger.warning("Lumen usage limit events unavailable (%s, status=%s)", type(exc).__name__, status)
            failed = True
        await asyncio.sleep(_INTERVAL_SECONDS)
