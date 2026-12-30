"""Remember the caller's own console language for mail and other text rendered on the server."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import get_token_info
from app.api.identity.iam import StrictBody
from app.services import user_locale

router = APIRouter()


class LocaleChoice(StrictBody):
    locale: user_locale.Locale


@router.put("/locale", status_code=204)
async def save_locale(payload: LocaleChoice, token_info: dict = Depends(get_token_info)) -> None:
    try:
        await user_locale.remember(token_info["user_id"], payload.locale)
    except (user_locale.LocaleStorageUnavailable, SQLAlchemyError) as exc:
        raise HTTPException(503, "locale_storage_unavailable") from exc
