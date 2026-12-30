"""Lumen usage limit events become one console notice and one mail per person, in the person's language."""

import hashlib
import hmac
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from string import Formatter
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from pydantic import SecretStr
from sqlalchemy import func, select, update

from app.api.common import announcements as announcement_routes
from app.api.identity import profile_locale
from app.models.announcement import Announcement, AnnouncementRead, UserLocale
from app.models.email_delivery import EmailDelivery, EmailPreference
from app.services import announcements, lumen_ingress, mail_delivery, service_proxy, user_locale, work_dispatcher
from app.services import usage_limit_notices as svc
from tests.test_mail_delivery import NOW, OTHER, USER, state  # noqa: F401 — fixture

RESET = datetime(2099, 1, 1, tzinfo=UTC)
_ROOT = Path(__file__).resolve().parents[2]
POOL = {
    "kind": "domain_monthly",
    "domain_id": "org",
    "dedupe_key": "domain_monthly:org:2026-12-01:100",
    "threshold": 100,
}


def event(**changes) -> svc.Event:
    values = {
        "id": 1,
        "kind": "user_monthly",
        "threshold": 80,
        "dedupe_key": "user_monthly:u:2026-12-01:80",
        "audience": "user",
        "user_id": USER,
        "domain_id": None,
        "label": None,
        "used": "51382.129",
        "limit": "60000",
        "resets_at": RESET.isoformat(),
    }
    return svc.Event.model_validate({**values, **changes})


@pytest_asyncio.fixture
async def store(state, monkeypatch):  # noqa: F811
    async with state.factory.kw["bind"].begin() as connection:
        for model in (AnnouncementRead, UserLocale):
            await connection.run_sync(model.__table__.create)
    for module in (svc, user_locale):
        monkeypatch.setattr(module, "get_session_factory", lambda: state.factory)
        monkeypatch.setattr(module, "is_db_available", lambda: True)
    monkeypatch.setattr(announcements, "_now", lambda: datetime.now(UTC))
    state.managers = {"org": [OTHER]}

    async def managers(domain_id):
        found = state.managers[domain_id]
        if isinstance(found, Exception):
            raise found
        return found

    monkeypatch.setattr(svc, "_managers", managers)
    return state


async def notices(store) -> list[Announcement]:
    async with store.factory() as session:
        return list(await session.scalars(select(Announcement).order_by(Announcement.id)))


async def send_mail(store) -> None:
    await mail_delivery._expand_announcements(NOW)
    # The row is stamped with the real clock, the mail fixture with a fixed one.
    async with store.factory() as session, session.begin():
        await session.execute(update(EmailDelivery).values(available_at=NOW))
    await mail_delivery._dispatch_pending(NOW, NOW, 50)


# ── Text ─────────────────────────────────────────────────────────────────────
def test_the_catalog_covers_every_console_language_with_the_same_placeholders():
    source = (_ROOT / "frontend/src/lib/i18n/locales.ts").read_text(encoding="utf-8")
    listed = re.search(r"LOCALES = \[(.*?)\]", source, re.S)[1]
    assert tuple(re.findall(r"'([^']+)'", listed)) == user_locale.LOCALES
    texts = svc.catalog()
    assert set(texts) == set(user_locale.LOCALES)

    def fields(text):
        return {name for _, name, _, _ in Formatter().parse(text) if name}

    for locale, messages in texts.items():
        expected = {key: fields(value) for key, value in texts["ko"].items()}
        assert {key: fields(value) for key, value in messages.items()} == expected, locale
        assert "429" in messages["advice"]
        if locale != "ko":
            assert not re.search("[가-힣]", "".join(messages.values())), locale


@pytest.mark.parametrize("locale", user_locale.LOCALES)
def test_every_notice_renders_in_every_language(locale):
    name = "k{0}\n" + "가" * 95
    for kind in ("user_monthly", "user_weekly", "api_key_monthly", "api_key_weekly", "domain_monthly"):
        for threshold in (80, 100):
            for audience in ("user", "domain_managers"):
                message = event(kind=kind, threshold=threshold, audience=audience, label=name).message()
                title, body = svc.render(message, locale)
                assert "{" not in "".join((title + body).split("k{0}"))
                assert "2099-01-01 00:00 UTC" in body
                assert "\n" not in title
                assert 0 < len(title) <= 200
                assert len(svc.compose(message, None)[0]) <= 200


def test_numbers_follow_the_language_and_never_round_up_to_the_limit():
    assert svc._number("51382.129", "ko") == "51,382.12"
    assert svc._number("51382.5", "vi") == "51.382,5"
    assert svc._number("60000", "nb") == "60\u00a0000"
    assert svc._number("99.999", "en") == "99.99"
    assert "51,382.12 / 60,000" in svc.render(event().message(), "ko")[1]


def test_a_member_never_gets_pool_numbers_even_if_lumen_sent_them():
    message = event(**POOL, used="940", limit="1000", resets_at=None).message()
    assert (message["used"], message["limit"]) == (None, None)
    near = event(**{**POOL, "threshold": 80}, resets_at=None).message()
    for locale in user_locale.LOCALES:
        assert not re.search("940|1.?000", "".join(svc.render(message, locale)))
        assert not re.search("80|৮০", "".join(svc.render(near, locale)))
    manager = event(**POOL, audience="domain_managers", used="940", limit="1000").message()
    assert "940" in svc.render(manager, "en")[1]


# ── Delivery ─────────────────────────────────────────────────────────────────
async def test_one_notice_and_one_mail_in_the_chosen_language(store):
    await user_locale.remember(USER, "en")
    await user_locale.remember(USER, "ja")
    assert [await svc._notify(USER, event()) for _ in range(3)] == [True, False, False]
    [row] = await notices(store)
    assert (row.target_type, row.target_id, row.severity) == ("user", USER, "warning")
    assert mail_delivery._utc(row.ends_at) == RESET
    assert row.title == "Lumen 月間利用上限の80%以上を使用しました"
    for _ in range(3):
        await send_mail(store)
    [mail] = store.sent
    assert (mail["To"], mail["Subject"]) == ("alice@example.test", row.title)
    text = mail.get_body(("plain",)).get_content()
    assert "51,382.12 / 60,000" in text
    assert "429" in text


async def test_an_unknown_language_gets_korean_and_english(store):
    await svc._notify(USER, event(threshold=100))
    await send_mail(store)
    [mail] = store.sent
    assert mail["Subject"] == "Lumen 월 사용 한도에 도달했습니다 / Lumen monthly usage limit: reached"
    text = mail.get_body(("plain",)).get_content()
    assert "재시도를 멈춰야" in text
    assert "stop retrying" in text


async def test_opting_out_of_announcement_mail_keeps_the_console_notice(store):
    async with store.factory() as session, session.begin():
        session.add(
            EmailPreference(user_id=USER, identity_domain_id="home", announcements=False, resource_alerts=False)
        )
    await svc._notify(USER, event())
    await send_mail(store)
    assert store.sent == []
    assert len(await notices(store)) == 1
    async with store.factory() as session:
        assert await session.scalar(select(EmailDelivery.error_code)) == "notifications_disabled"


async def test_a_failed_mail_intent_leaves_no_notice_behind(store, monkeypatch):
    async def broken(*_arguments, **_values):
        raise RuntimeError("no mail table")

    with monkeypatch.context() as patch:
        patch.setattr(mail_delivery, "add_system_announcement_mail", broken)
        with pytest.raises(RuntimeError):
            await svc._notify(USER, event())
    assert await notices(store) == []
    assert await svc._notify(USER, event()) is True


async def test_an_ended_period_and_a_domain_without_managers_are_finished(store):
    await svc.deliver(event(resets_at=(datetime.now(UTC) - timedelta(seconds=1)).isoformat()))
    store.managers["org"] = HTTPException(404, "domain_not_found")
    await svc.deliver(event(**POOL, audience="domain_managers", user_id=None))
    assert await notices(store) == []


# ── Collection ───────────────────────────────────────────────────────────────
@pytest.fixture
def lumen(store, monkeypatch):
    shared = "unit-test-only-" * 4
    store.offered, store.confirmed, store.answer = [], [], 200

    def handler(request: httpx.Request) -> httpx.Response:
        version, timestamp, _ = request.headers["X-Lumen-Service"].split(":")
        assert version == "v1"
        assert request.headers["X-Lumen-Service"] == lumen_ingress.sign_lumen_service(
            shared.encode(), timestamp=int(timestamp), method=request.method, url=request.url, body=request.content
        )
        assert "x-auth-token" not in request.headers
        if store.answer != 200:
            return httpx.Response(store.answer)
        if request.method == "GET":
            assert str(request.url) == "http://lumen.test/v1/internal/usage-limit-events?limit=100"
            return httpx.Response(200, json={"events": store.offered})
        assert request.url.path == "/v1/internal/usage-limit-events/ack"
        store.confirmed += json.loads(request.content)["ids"]
        return httpx.Response(204)

    client = httpx.AsyncClient
    monkeypatch.setattr(svc.httpx, "AsyncClient", lambda **_: client(transport=httpx.MockTransport(handler)))

    async def endpoint(_service):
        return "http://lumen.test/v1"

    async def checkpoint():
        return None

    store.settings_for_lumen = SimpleNamespace(service_lumen_ingress_secret=SecretStr(shared), ssl_verify=True)
    monkeypatch.setattr(svc, "get_settings", lambda: store.settings_for_lumen)
    monkeypatch.setattr(service_proxy, "resolve_service_endpoint", endpoint)
    monkeypatch.setattr(work_dispatcher, "checkpoint", checkpoint)
    return store


def offered(ident, **changes) -> dict:
    return {**json.loads(event(id=ident, **changes).model_dump_json()), "created_at": "2026-12-30T00:00:00Z"}


def test_the_signature_is_the_one_lumen_checks():
    # The same bytes as lumen/services/afterglow_ingress.verify_service.
    key = b"k" * 32
    body = hashlib.sha256(b"").hexdigest().encode()
    message = b"\n".join((b"service-v1", b"1800000000", b"GET", b"/v1/x", b"limit=5", body))
    url = "http://lumen/v1/x?limit=5"
    signed = lumen_ingress.sign_lumen_service(key, timestamp=1_800_000_000, method="get", url=url)
    assert signed == "v1:1800000000:" + hmac.new(key, message, hashlib.sha256).hexdigest()


async def test_a_lost_confirmation_does_not_repeat_the_notice(lumen):
    lumen.offered = [offered(1)]
    assert [await svc.collect(), await svc.collect()] == [1, 1]
    assert lumen.confirmed == [1, 1]
    assert len(await notices(lumen)) == 1


async def test_managers_get_the_numbers_and_a_manager_who_used_the_pool_is_told_once(lumen):
    managers = offered(1, **POOL, audience="domain_managers", user_id=None, used="940", limit="1000")
    lumen.offered = [managers, offered(2, **POOL, user_id=OTHER), offered(3, **POOL, user_id=USER)]
    assert await svc.collect() == 3
    told = {row.target_id: row for row in await notices(lumen)}
    assert set(told) == {USER, OTHER}
    assert "940" in told[OTHER].body
    assert "940" not in told[USER].body
    assert told[USER].message_data["used"] is None


async def test_an_undeliverable_event_waits_with_its_domain_and_the_others_go_on(lumen):
    lumen.managers["org"] = HTTPException(503, "identity_unavailable")
    managers = offered(1, **POOL, audience="domain_managers", user_id=None)
    unknown = {**offered(4), "kind": "a_later_kind"}
    lumen.offered = [managers, offered(2, **POOL, user_id=OTHER), unknown, offered(3)]
    assert await svc.collect() == 1
    assert lumen.confirmed == [3]
    lumen.managers["org"] = [OTHER]
    lumen.offered = lumen.offered[:2]
    assert await svc.collect() == 2
    assert [row.target_id for row in await notices(lumen)] == [USER, OTHER]


async def test_an_older_lumen_or_a_missing_secret_changes_nothing(lumen):
    lumen.answer = 404
    with pytest.raises(httpx.HTTPStatusError):
        await svc.collect()
    lumen.settings_for_lumen.service_lumen_ingress_secret = SecretStr("")
    assert await svc.collect() == 0
    assert await notices(lumen) == []


# ── Console ──────────────────────────────────────────────────────────────────
@pytest_asyncio.fixture
async def http(store):
    app = FastAPI()
    app.include_router(announcement_routes.router, prefix="/api/v1/announcements")
    app.include_router(profile_locale.router, prefix="/api/v1/profile")
    # Both routers depend on the same signed-in caller; take it from the route instead of naming it again.
    for route in announcement_routes.router.routes:
        for dependency in route.dependant.dependencies:
            app.dependency_overrides[dependency.call] = lambda: {**store.current_user, "project_id": "project"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://local.test") as client:
        yield client


async def test_the_reader_sees_the_notice_in_any_language(store, http):
    await svc._notify(USER, event())
    [stored] = (await http.get("/api/v1/announcements")).json()
    [korean] = (await http.get("/api/v1/announcements?locale=ko")).json()
    [bengali] = (await http.get("/api/v1/announcements?locale=bn")).json()
    assert stored["title"].count(" / ") == 1
    assert korean["title"] == "Lumen 월 사용 한도의 80% 이상을 사용했습니다"
    assert bengali["title"].startswith("Lumen – মাসিক")
    assert korean["locales"] == list(user_locale.LOCALES)
    assert not {"message_data", "dedupe_key", "target_id"} & set(korean)
    assert (await http.get("/api/v1/announcements?locale=xx")).status_code == 422
    texts = (await http.get(f"/api/v1/announcements/{korean['id']}/translations")).json()
    assert set(texts) == set(user_locale.LOCALES)
    assert texts["bn"] == {"title": bengali["title"], "body": bengali["body"]}


async def test_other_people_and_plain_announcements_have_no_translations(store, http):
    await svc._notify(OTHER, event(user_id=OTHER))
    plain = await announcements.create_announcement(
        title="Notice",
        body="Body",
        severity="info",
        target_type="all",
        target_id=None,
        starts_at=None,
        ends_at=None,
        created_by_user_id="a",
        created_by_username="operator",
    )
    foreign = next(row.id for row in await notices(store) if row.target_id == OTHER)
    for ident in (foreign, plain["id"], 999):
        assert (await http.get(f"/api/v1/announcements/{ident}/translations")).status_code == 404
    [mine] = (await http.get("/api/v1/announcements?locale=ja")).json()
    assert (mine["title"], mine["locales"]) == ("Notice", [])
    # A personal notice is not an administrator's announcement.
    assert [row["id"] for row in await announcements.list_admin_announcements()] == [plain["id"]]
    with pytest.raises(announcements.AnnouncementNotFoundError):
        await announcements.update_announcement(foreign, title="x")
    with pytest.raises(announcements.AnnouncementNotFoundError):
        await announcements.delete_announcement(foreign)


async def test_the_language_choice_is_the_callers_own(store, http):
    for locale in ("ja", "bn"):
        assert (await http.put("/api/v1/profile/locale", json={"locale": locale})).status_code == 204
    assert (await http.put("/api/v1/profile/locale", json={"locale": "xx"})).status_code == 422
    assert (await http.put("/api/v1/profile/locale", json={"locale": "ko", "user_id": OTHER})).status_code == 422
    async with store.factory() as session:
        assert await user_locale.get(session, USER) == "bn"
        assert await user_locale.get(session, OTHER) is None
        assert await session.scalar(select(func.count()).select_from(UserLocale)) == 1
        await session.execute(update(UserLocale).values(locale="retired"))
        session.expire_all()
        assert await user_locale.get(session, USER) is None
