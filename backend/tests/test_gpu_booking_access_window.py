"""Access policy authority and strict interval validation."""

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.compute.gpu_reservations import own_booking_quota, router
from app.services import domain_scope
from tests.test_gpu_resident import TOKEN
from tests.test_gpu_resident import store as imported_store

window_store = imported_store
SETTINGS = "/api/v1/gpu-reservations/settings/booking-access-window"


async def test_settings_are_domain_scoped_and_manager_only(window_store, monkeypatch):
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    actor = {**TOKEN, "is_domain_manager": False}
    app.dependency_overrides[own_booking_quota.__defaults__[0].dependency] = lambda: actor
    monkeypatch.setattr(domain_scope, "domain_context", lambda *_: actor)
    default = {"pre_enabled": True, "pre_minutes": 15, "post_enabled": True, "post_minutes": 15}
    modified = {"pre_enabled": False, "pre_minutes": 0, "post_enabled": True, "post_minutes": 120}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as api:
        assert (await api.get(SETTINGS)).status_code == 403
        assert (await api.put(SETTINGS, json=modified)).status_code == 403
        actor["is_domain_manager"] = True
        result = await api.get(SETTINGS)
        assert result.status_code == 200, result.text
        assert result.headers["cache-control"] == "no-store"
        assert result.json() == {
            **default,
            "post_available": False,
            "post_unavailable_reason": "gpu_booking_post_access_unverified",
        }
        for invalid in ({"pre_minutes": -1}, {"post_minutes": 121}, {"pre_enabled": 1}, {"post_minutes": "5"}):
            assert (await api.put(SETTINGS, json={**default, **invalid})).status_code == 422
        assert (await api.put(SETTINGS, json={**modified, "domain_id": "another-domain"})).status_code == 422
        result = await api.put(SETTINGS, json=modified)
        assert result.status_code == 200
        assert (await api.get(SETTINGS)).json() == result.json()
        actor["domain_id"] = "another-domain"
        assert (await api.get(SETTINGS)).json()["pre_minutes"] == 15
