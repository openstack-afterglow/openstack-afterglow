"""The console language a person last chose, for text the server sends without a browser.

``LOCALES`` mirrors ``frontend/src/lib/i18n/locales.ts``; a test compares the two.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal, get_args

from sqlalchemy.exc import IntegrityError, OperationalError

from app.database import get_session_factory, is_db_available
from app.models.announcement import UserLocale

Locale = Literal["ko", "en", "ja", "zh-CN", "sw", "nb", "ms", "vi", "bn"]
LOCALES: tuple[Locale, ...] = get_args(Locale)


class LocaleStorageUnavailable(RuntimeError):
    pass


def _factory():
    factory = get_session_factory()
    if factory is None or not is_db_available():
        raise LocaleStorageUnavailable
    return factory


async def get(session, user_id: str) -> Locale | None:
    row = await session.get(UserLocale, user_id)
    return row.locale if row is not None and row.locale in LOCALES else None


async def remember(user_id: str, locale: Locale) -> None:
    for attempt in range(3):
        try:
            async with _factory()() as session, session.begin():
                row = await session.get(UserLocale, user_id)
                if row is None:
                    session.add(UserLocale(user_id=user_id, locale=locale))
                elif row.locale != locale:
                    row.locale, row.updated_at = locale, datetime.now(UTC)
            return
        except (IntegrityError, OperationalError):  # Another tab stored the row at the same moment.
            if attempt == 2:
                raise
