"""Template publication, resident scope and version-bound approval."""

import base64
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.models.gpu_apt_template import GpuAptTemplateVersion
from app.services import gpu_apt_templates as templates
from tests import test_gpu_package_requests as cases
from tests import test_gpu_package_routes as routes
from tests import test_gpu_resident_packages as resident
from tests.test_gpu_package_requests import env  # noqa: F401

ADMIN = {**cases.MANAGER, "_live_system_admin": True, "is_system_admin": True}
KEY = bytes.fromhex("c6080400000000010800")


@pytest.fixture
async def catalog(env, monkeypatch):  # noqa: F811
    async with env.factory.begin() as session:
        connection = await session.connection()
        await connection.run_sync(GpuAptTemplateVersion.__table__.create)
    calls = []

    async def fetch(self, url, limit):
        calls.append((url, limit))
        return KEY

    monkeypatch.setattr(templates.analysis.Fetcher, "get", fetch)
    return calls


@pytest.mark.parametrize(
    "change",
    [
        {"script": "echo unsafe"},
        {"uri": "http://repo.example/apt"},
        {"suites": ["noble\nTrusted: yes"]},
        {"architectures": ["amd64\nSigned-By: rogue"]},
        {"releases": ["rocky:9"]},
        {"packages": ["-o"]},
    ],
)
def test_recipe_only_accepts_bounded_structured_values(change):
    with pytest.raises(ValidationError):
        templates.Recipe(**{**templates.DOCKER, **change})


async def test_publication_role_guard_and_key_confirmation(catalog):
    for who in (cases.MANAGER, cases.ALICE, routes.FOREIGN_MANAGER):
        async with routes.client(who) as http:
            for method, path in routes.TEMPLATE_ROUTES:
                if not path.startswith(("/templates/admin", "/templates/prefill")):
                    continue
                path = path.format(template_id=uuid4(), version=1)
                assert (await http.request(method, routes.BASE + path)).status_code == 403
    assert not catalog
    app = FastAPI()
    app.include_router(routes.routes.router)
    app.dependency_overrides[routes.routes.require_admin] = lambda: ADMIN
    app.dependency_overrides[routes.routes.get_token_info] = lambda: ADMIN
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        base = routes.BASE + "/templates"
        assert (await http.get(base)).json()["items"] == []
        prefill = (await http.get(base + "/prefill/docker")).json()
        assert not catalog
        result = await http.post(base + "/admin", json=prefill)
        assert result.status_code == 201, result.text
        draft = result.json()
        assert (await http.get(base)).json()["items"] == [] and len(catalog) == 1
        path = f"{base}/admin/{draft['id']}/1/confirm"
        assert (await http.post(path, json={"fingerprint": "F" * 40})).status_code == 409
        result = await http.post(path, json={"fingerprint": draft["fingerprint"]})
        assert result.json()["confirmed_by"] == ADMIN["user_id"] and len(catalog) == 1
        assert (await http.get(base)).json()["items"][0]["id"] == draft["id"]
        assert "key_data" not in result.json()


async def test_request_preview_install_and_version_reconfirmation(env, catalog):  # noqa: F811
    await cases.inspect(env)
    booking = await resident.book(env)
    recipe = templates.Recipe(**{**templates.DOCKER, "packages": ["btop"]})
    draft = await templates.draft(ADMIN, recipe)
    choice = {"id": draft["id"], "version": 1}
    await templates.confirm(ADMIN, draft["id"], 1, draft["fingerprint"])
    for who in (cases.ALICE, routes.FOREIGN_MANAGER):
        async with routes.client(who) as http:
            response = await http.post(routes.BASE + "/check", json={"resident_ids": [cases.RID], "template": choice})
            if who is cases.ALICE:
                assert response.status_code == 403
            else:
                assert response.json()["items"][0]["error_code"] == "gpu_resident_not_found"
    request, _ = await cases.requests.create(
        cases.ALICE,
        cases.requests.CreateRequest(
            resident_id=cases.RID,
            template=choice,
            reason="for a class",
        ),
    )
    assert request["template"]["id"] == draft["id"]
    checked = await cases.look(env, request, report=cases.planned(("btop", None, "1.3")))
    assert checked["request"]["repository"]["template_version"] == 1
    next_draft = await templates.draft(ADMIN, recipe, draft["id"])
    assert (await templates.listing())["items"][0]["version"] == 1
    await cases.approve(request, checked, booking)
    await resident.tick(env)
    sent = env.guests.started[-1][2]["repository"]
    assert base64.b64decode(sent["key"]) == KEY and sent["suite"] == "noble" and len(catalog) == 2
    assert await cases.state(env, request) == "installed"
    await templates.confirm(ADMIN, draft["id"], 2, next_draft["fingerprint"])
    assert (await templates.listing())["items"][0]["version"] == 2
    async with env.factory() as session:
        with resident.refused("template_changed"):
            await templates.approved(session, draft["id"], 1)
