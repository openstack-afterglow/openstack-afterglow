"""The cross-domain administrator inventory over real SDK calls to a loopback Keystone."""

import httpx
import pytest
from fastapi import FastAPI

from app.api.deps import get_admin_os_conn, get_os_conn, get_token_info, require_admin
from app.api.identity.admin_credentials import router
from app.services import credential_inventory as inventory
from tests.admin_gate import synthetic_verified_admin
from tests.fake_credential_keystone import two_domains

APPS, USERS = "/api/v1/admin/application-credentials/all", "/api/v1/admin/user-credentials/all"
KIM = {
    "user_id": "kim-tenant",
    "user_domain_id": "tenant",
    "project_id": "lab-default",
    "project_domain_id": "default",
}


@pytest.fixture
def world():
    fake = two_domains()
    with fake.serve():
        conn = fake.connect("admin-token")
        caller = {
            "user_id": "root",
            "domain_id": "default",
            "project_id": "lab-default",
            "connection_project_id": "lab-default",
            "is_system_admin": True,
        }
        app = FastAPI()
        app.include_router(router, prefix="/api/v1/admin")
        app.dependency_overrides[get_os_conn] = lambda: conn
        app.dependency_overrides[get_admin_os_conn] = lambda: conn
        app.dependency_overrides[get_token_info] = lambda: caller
        app.dependency_overrides[require_admin] = synthetic_verified_admin
        fake.caller = caller
        fake.client = lambda: httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        try:
            yield fake
        finally:
            conn.close()


async def read_all(client, path=APPS, **params):
    pages, after = [], None
    while True:
        response = await client.get(path, params={**params, **({"after": after} if after else {})})
        assert response.status_code == 200, response.text
        assert "no-store" in response.headers["Cache-Control"]
        pages.append(response.json())
        after = pages[-1]["next"]
        if after is None:
            return pages, [item for page in pages for item in page["items"]]


async def test_applications_of_all_domains_keep_equal_names_apart(world):
    world.application("a1", "kim-default", "lab-default")
    world.application("a2", "kim-tenant", "lab-default", expires_at="2030-01-01T00:00:00.000000", secret="LEAK")
    async with world.client() as client:
        pages, items = await read_all(client)
    rows = {item["id"]: item for item in items}
    assert set(rows) == {"a1", "a2"}
    assert (rows["a1"]["user_name"], rows["a2"]["user_name"]) == ("kim", "kim")
    assert (rows["a1"]["user_domain_name"], rows["a2"]["user_domain_name"]) == ("Default", "Tenant")
    # A user of one domain with a project of another: both domains are shown.
    assert rows["a2"]["project_domain_id"] == "default" and rows["a2"]["user_domain_id"] == "tenant"
    assert pages[0]["failures"] == [] and pages[-1]["scanned"] == pages[-1]["total"] == 3
    assert "LEAK" not in str(pages)


async def test_several_thousand_users_are_read_in_bounded_batches(world):
    for index in range(2400):
        domain = "default" if index % 2 else "tenant"
        world.user(f"u{index:05d}", "same-name", domain)
    for index in (0, 777, 2399):
        world.application(f"app-{index}", f"u{index:05d}", "lab-default")
    world.delay = 0.002  # Long enough for parallel calls to overlap.
    async with world.client() as client:
        pages, items = await read_all(client)
        assert {item["id"] for item in items} == {"app-0", "app-777", "app-2399"}
        assert len(pages) == 13 and pages[-1]["scanned"] == pages[-1]["total"] == 2403
        assert [page["scanned"] for page in pages] == sorted(page["scanned"] for page in pages)
        assert 1 < world.peak <= inventory.FANOUT
        # The directory was read once for all batches, and a second visit reads nothing.
        assert sum(path.startswith("/users?domain_id") for path in world.paths("GET")) == 2
        before = len(world.calls)
        await read_all(client)
        assert len(world.calls) == before
        await read_all(client, refresh=True)
        assert len(world.calls) > before


async def test_unreadable_users_and_domains_are_reported_and_not_cached(world):
    world.application("a1", "kim-default", "lab-default")
    world.fail = {"/users/kim-tenant/application_credentials": 503}
    async with world.client() as client:
        pages, items = await read_all(client)
        assert [item["id"] for item in items] == ["a1"]
        assert pages[0]["failures"] == [{"kind": "user", "id": "kim-tenant", "name": "kim", "reason": "unavailable"}]
        assert "UPSTREAM" not in str(pages)
        world.fail = {}
        world.application("a2", "kim-tenant", "lab-tenant")
        pages, items = await read_all(client)
        assert {item["id"] for item in items} == {"a1", "a2"} and pages[0]["failures"] == []


async def test_truncated_and_failed_directories_are_partial_not_empty(world):
    world.truncated = {"users", "credentials"}
    world.fail = {"/projects": 503}
    world.credential("c1", "kim-default", "lab-default")
    async with world.client() as client:
        body = (await client.get(USERS)).json()
    assert {(f["kind"], f["reason"]) for f in body["failures"]} == {
        ("projects", "unavailable"),
        ("domain", "truncated"),
        ("credentials", "truncated"),
    }
    # The project may exist; it is not called deleted.
    assert body["items"][0]["project_state"] == "unknown" and body["items"][0]["project_id"] == "lab-default"


async def test_total_failure_is_an_error_not_an_empty_list(world):
    world.fail = {"/domains": 503}
    async with world.client() as client:
        for path in (APPS, USERS):
            response = await client.get(path)
            assert response.status_code == 503 and response.json() == {"detail": "credential_unavailable"}


async def test_user_list_hides_blobs_and_counts_internal_types(world):
    world.credential("c1", "kim-tenant", "lab-default")
    world.credential("t1", "kim-default", None, "totp", "TOTP-SEED")
    world.credential("t2", "kim-tenant", None, "TOTP", "TOTP-SEED")
    world.credential("r1", "kim-default", None, "totp-recovery", "RECOVERY")
    world.credential("gone", "deleted-user", "deleted-project", "cert", "CERT")
    async with world.client() as client:
        response = await client.get(USERS)
    body = response.json()
    rows = {item["id"]: item for item in body["items"]}
    assert set(rows) == {"c1", "gone"}
    assert body["managed"] == {"totp": 1, "TOTP": 1, "totp-recovery": 1}
    assert rows["gone"]["user_state"] == rows["gone"]["project_state"] == "deleted"
    assert rows["gone"]["user_id"] == "deleted-user"
    assert not any(word in response.text for word in ("SEED", "RECOVERY", "STORED-BLOB", "CERT", "blob"))


async def test_system_account_rows_are_counted_but_never_opened(world):
    # The service domain is "Default" by default; a second one of that name would be ambiguous.
    world.user("machine", "afterglow-auto-backup", "default")
    world.application("m1", "machine", "lab-default")
    world.credential("m2", "machine", "lab-default")
    async with world.client() as client:
        pages, items = await read_all(client)
        assert items == [] and pages[0]["managed"] == {"system-account": 1}
        assert (await client.get(USERS)).json()["managed"] == {"system-account": 1}
        owner = {
            "user_id": "machine",
            "user_domain_id": "default",
            "project_id": "lab-default",
            "project_domain_id": "default",
        }
        response = await client.delete(f"{USERS}/m2", params=owner)
    assert response.status_code == 403 and "m2" in world.credentials


@pytest.mark.parametrize("method", ["GET", "PATCH", "DELETE"])
async def test_internal_types_cannot_be_opened_changed_or_deleted(world, method):
    world.credential("t1", "kim-tenant", None, "totp", "TOTP-SEED")
    owner = {"user_id": "kim-tenant", "user_domain_id": "tenant", "sensitive": "true"}
    async with world.client() as client:
        response = await client.request(
            method, f"{USERS}/t1", params=owner, json={"blob": "x"} if method == "PATCH" else None
        )
    assert response.status_code == 403 and response.json() == {"detail": "credential_managed"}
    assert world.credentials["t1"]["blob"] == "TOTP-SEED" and "SEED" not in response.text


@pytest.mark.parametrize(
    "change",
    [
        {"user_id": "kim-default", "user_domain_id": "default"},
        {"user_domain_id": "default"},
        {"user_domain_id": None},
        {"project_id": "lab-tenant", "project_domain_id": "tenant"},
        {"project_domain_id": "tenant"},
        {"project_id": None, "project_domain_id": None},
    ],
)
@pytest.mark.parametrize("path", [APPS, USERS])
async def test_deletion_must_name_the_exact_owner(world, path, change):
    world.application("x", "kim-tenant", "lab-default")
    world.credential("x", "kim-tenant", "lab-default")
    wrong = {key: value for key, value in {**KIM, **change}.items() if value is not None}
    async with world.client() as client:
        refused = await client.delete(f"{path}/x", params=wrong)
        assert refused.status_code in (403, 404)
        assert "x" in world.credentials and "x" in world.applications["kim-tenant"]
        assert (await client.delete(f"{path}/x", params=KIM)).status_code == 204
    assert ("x" in world.credentials) != ("x" in world.applications["kim-tenant"])


async def test_deletion_invalidates_the_cached_list(world):
    world.application("a1", "kim-tenant", "lab-default")
    async with world.client() as client:
        assert len((await read_all(client))[1]) == 1
        await client.delete(f"{APPS}/a1", params=KIM)
        assert (await read_all(client))[1] == []


async def test_leftover_of_a_deleted_owner_can_be_deleted_as_such(world):
    world.credential("left", "gone-user", None, "cert", "x")
    async with world.client() as client:
        claimed = {"user_id": "gone-user", "user_domain_id": "default"}
        assert (await client.delete(f"{USERS}/left", params=claimed)).status_code == 403
        assert (await client.delete(f"{USERS}/left", params={"user_id": "gone-user"})).status_code == 204
    assert world.credentials == {}


async def test_creation_form_names_owners_of_every_domain_without_machine_accounts(world):
    world.user("machine", "afterglow-auto-backup", "default")
    async with world.client() as client:
        body = (await client.get(f"{USERS}/owners")).json()
    assert [(row["id"], row["domain_name"]) for row in body["users"]] == [
        ("kim-default", "Default"),
        ("kim-tenant", "Tenant"),
        ("root", "Default"),
    ]
    assert {row["id"] for row in body["projects"]} == {"lab-default", "lab-tenant"} and body["failures"] == []


async def test_issue_for_a_project_of_another_domain_with_implied_roles(world):
    """Both blocked issuing before: a foreign-domain project, and a role that implies another."""
    world.tokens["admin-token"]["project"] = "lab-tenant"
    world.caller.update(project_id="lab-tenant", connection_project_id="lab-tenant")
    async with world.client() as client:
        context = (await client.get(f"{APPS}/context")).json()
        member = next(role for role in context["roles"] if role["name"] == "member")
        assert member["implies"] == ["reader-id"]
        assert (context["domain_id"], context["project_domain_id"]) == ("default", "tenant")
        assert (context["user_name"], context["project_name"], context["project_domain_name"]) == (
            "root",
            "lab",
            "Tenant",
        )
        response = await client.post(APPS, json={"name": "robot", "role_ids": ["member-id"]})
    assert response.status_code == 201, response.text
    assert response.json()["secret"] == "ISSUED-APP-SECRET"
    assert {role["id"] for role in response.json()["roles"]} == {"member-id", "reader-id"}


async def test_extra_role_that_is_not_implied_is_revoked(world, monkeypatch):
    monkeypatch.setattr("app.services.admin_credentials.implied_roles", lambda *_: {})
    async with world.client() as client:
        response = await client.post(APPS, json={"name": "robot", "role_ids": ["member-id"]})
    assert response.status_code == 403 and "ISSUED" not in response.text
    assert not world.applications.get("root")


async def test_issue_without_an_own_project_says_so(world):
    world.caller["project_id"] = "lab-tenant"  # A project that is only being looked at.
    async with world.client() as client:
        response = await client.get(f"{APPS}/context")
    assert response.status_code == 409 and response.json() == {"detail": "credential_project_required"}


async def test_administrator_creates_and_edits_for_a_named_user(world):
    body = {"user_id": "kim-tenant", "project_id": "lab-default", "type": "ec2", "blob": '{"access":"a","secret":"b"}'}
    async with world.client() as client:
        created = await client.post(USERS, json=body)
        assert created.status_code == 201 and created.json()["user_domain_id"] == "tenant"
        row_id = created.json()["id"]
        shown = await client.get(f"{USERS}/{row_id}", params={**KIM, "sensitive": "true"})
        assert shown.json()["blob"] == body["blob"]
        changed = await client.patch(f"{USERS}/{row_id}", params=KIM, json={"project_id": "lab-tenant"})
        assert changed.status_code == 200 and changed.json()["project_domain_id"] == "tenant"
        managed = await client.post(USERS, json={**body, "type": "totp"})
        assert managed.status_code == 403 and managed.json() == {"detail": "credential_managed"}


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", APPS),
        ("GET", USERS),
        ("GET", f"{APPS}/context"),
        ("GET", f"{USERS}/owners"),
        ("POST", APPS),
        ("POST", USERS),
        ("GET", f"{APPS}/x"),
        ("GET", f"{USERS}/x"),
        ("PATCH", f"{USERS}/x"),
        ("DELETE", f"{APPS}/x"),
        ("DELETE", f"{USERS}/x"),
    ],
)
async def test_non_administrators_are_refused_before_any_native_call(world, method, path):
    world.caller["is_system_admin"] = False
    async with world.client() as client:
        response = await client.request(method, path, params=KIM, json={} if method in ("POST", "PATCH") else None)
    assert response.status_code == 403 and world.calls == []


async def test_names_of_web_keys_are_shown_and_never_needed(world, monkeypatch):
    import hashlib

    from fastapi import HTTPException

    from app.services import own_access_keys

    mine, other = (hashlib.sha256(access).hexdigest() for access in (b"mine", b"other"))
    world.credential(mine, "kim-tenant", "lab-default", "ec2", '{"access":"mine","secret":"STORED-BLOB"}')
    world.credential(other, "kim-tenant", "lab-default", "ec2", '{"access":"other","secret":"STORED-BLOB"}')
    # The second record names another owner, so its name does not belong to this row.
    known = {(mine, "kim-tenant", "lab-default"): "backup", (other, "kim-default", "lab-default"): "foreign"}

    async def names():
        return known

    monkeypatch.setattr(own_access_keys, "names", names)
    async with world.client() as client:
        listed = await client.get(USERS)
        assert {row["id"]: row["key_name"] for row in listed.json()["items"]} == {mine: "backup", other: ""}
        detail = await client.get(f"{USERS}/{mine}", params=KIM)
        assert detail.json()["key_name"] == "backup"

        async def unreadable():
            raise HTTPException(503, "credential_unavailable")

        monkeypatch.setattr(own_access_keys, "names", unreadable)
        without = await client.get(USERS)
    assert without.status_code == 200 and [row["key_name"] for row in without.json()["items"]] == ["", ""]
    for response in (listed, detail, without):
        assert "STORED-BLOB" not in response.text and "blob" not in response.text
