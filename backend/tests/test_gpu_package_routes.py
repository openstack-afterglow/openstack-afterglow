"""Who may use which package route: every route with every role, against the real dependency and the real services."""

from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

import tests.test_gpu_package_requests as cases
import tests.test_gpu_resident_packages as scenarios
from app.api.compute import gpu_resident_packages as routes
from tests.test_gpu_package_requests import env  # noqa: F401 - the fixture

RID, ALICE, BOB, MANAGER = cases.RID, cases.ALICE, cases.BOB, cases.MANAGER
ELSEWHERE = {**ALICE, "domain_id": "other-domain"}
FOREIGN_MANAGER = {**MANAGER, "domain_id": "other-domain", "user_id": "foreign-manager"}
BASE = "/gpu-reservations/resident-packages"
SOME = str(uuid4())
ASKED = {"resident_id": RID, "packages": ["curl"], "reason": "needed for a course"}

MANAGER_ROUTES = [
    ("GET", "", None),
    ("GET", "/requests", None),
    ("GET", "/{operation_id}", None),
    ("POST", "/analysis", {"resident_id": RID, "repository": cases.PPA, "packages": ["btop"]}),
    ("POST", "/source", {"resident_id": RID, "source": "ppa-tools-ppa", "action": "remove"}),
    ("POST", "/check", {"resident_ids": [RID], "packages": ["btop"]}),
    ("POST", "/run", {"instances": [{"resident_id": RID, "check_id": SOME, "affected_ids": []}]}),
    ("POST", "/reboot", {"instances": [{"resident_id": RID, "affected_ids": []}]}),
    ("POST", "/{operation_id}/cancel", None),
    ("POST", "/requests/{request_id}/check", {"packages": ["btop"]}),
    ("POST", "/requests/{request_id}/approve", {"check_id": SOME, "digest": "0" * 64, "affected_ids": []}),
    ("POST", "/requests/{request_id}/reject", {"reason": "not now"}),
]
TEMPLATE_ROUTES = [
    ("GET", "/templates"),
    ("GET", "/instances/{resident_id}/apt-cache"),
    ("POST", "/instances/{resident_id}/apt-cache/refresh"),
    ("GET", "/templates/admin"),
    ("GET", "/templates/prefill/docker"),
    ("POST", "/templates/admin"),
    ("POST", "/templates/admin/{template_id}"),
    ("POST", "/templates/admin/{template_id}/{version}/confirm"),
]
PEOPLE_ROUTES = [
    ("GET", "/instances/{resident_id}", None),
    ("GET", "/instances/{resident_id}/search", None),
    ("GET", "/requests/mine", None),
    ("POST", "/requests", ASKED),
    ("POST", "/requests/{request_id}/cancel", None),
]


@asynccontextmanager
async def client(who):
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes.get_token_info] = lambda: who
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as value:
        yield value


async def everything(state):
    async with state.factory() as session:
        operations = (await session.scalars(select(scenarios.Operation))).all()
        asked = (await session.scalars(select(cases.Request))).all()
        return (
            sorted((row.id, row.revision, row.cancel_requested) for row in operations),
            sorted((row.id, row.revision, row.state) for row in asked),
            len((await session.scalars(select(cases.Analysis))).all()),
        )


def test_every_route_is_in_one_of_the_lists():
    known = {(method, path) for method, path, _ in MANAGER_ROUTES + PEOPLE_ROUTES}
    assert known | set(TEMPLATE_ROUTES) == {
        (*route.methods, route.path.removeprefix(BASE)) for route in routes.router.routes
    }


@pytest.mark.parametrize(("method", "path", "json"), MANAGER_ROUTES, ids=[f"{m} {p}" for m, p, _ in MANAGER_ROUTES])
async def test_routes_of_managers(env, method, path, json):  # noqa: F811
    checked = await cases.inspect(env)
    await scenarios.book(env)
    request = await cases.ask(env)
    url = BASE + path.format(operation_id=checked, request_id=request["id"])
    before = await everything(env)
    for who in (ALICE, BOB, ELSEWHERE, {**ALICE, "domain_id": ""}):
        async with client(who) as http:
            assert (await http.request(method, url, json=json)).status_code == 403, who
    # A manager of another domain passes the first door and finds nothing of this domain behind it.
    async with client(FOREIGN_MANAGER) as http:
        answer = await http.request(method, url, json=json)
    if path == "":
        assert answer.json()["instances"] == []
    elif path == "/requests":
        assert answer.json() == {"items": []}
    elif path in {"/check", "/run", "/reboot"}:
        (item,) = answer.json()["items"]
        assert item["operation"] is None and item["error_code"] == "gpu_resident_not_found"
    else:
        assert answer.status_code == 404, answer.text
    assert await everything(env) == before and env.fetches == []
    async with client(MANAGER) as http:
        assert (await http.request(method, url, json=json)).status_code in {200, 202, 409}


@pytest.mark.parametrize(("method", "path", "json"), PEOPLE_ROUTES, ids=[f"{m} {p}" for m, p, _ in PEOPLE_ROUTES])
async def test_routes_of_people(env, method, path, json):  # noqa: F811
    await cases.inspect(env)
    await scenarios.book(env)
    request = await cases.ask(env)
    url = BASE + path.format(resident_id=RID, request_id=request["id"])
    before = await everything(env)
    for who in (BOB, ELSEWHERE, FOREIGN_MANAGER):
        async with client(who) as http:
            answer = await http.request(method, url, json=json)
        if path == "/requests/mine":
            assert answer.json()["items"] == []
        else:
            assert answer.status_code == (403 if path == "/requests" else 404), (who, answer.text)
    if path.endswith("/cancel"):  # Not even a manager cancels in the name of somebody else.
        async with client(MANAGER) as http:
            assert (await http.request(method, url, json=json)).status_code == 404
    assert await everything(env) == before
    async with client(ALICE) as http:
        assert (await http.request(method, url, json=json)).status_code in {200, 201}


@pytest.mark.parametrize(
    "extra", [{"state": "approved"}, {"user_id": "bob"}, {"repository": {"address": "https://10.0.0.1/apt"}}], ids=str
)
async def test_a_person_cannot_send_anything_else(env, extra):  # noqa: F811
    await scenarios.book(env)
    async with client(ALICE) as http:
        assert (await http.post(BASE + "/requests", json={**ASKED, **extra})).status_code == (
            403 if "repository" in extra else 422
        )
    assert (await everything(env))[1] == []
