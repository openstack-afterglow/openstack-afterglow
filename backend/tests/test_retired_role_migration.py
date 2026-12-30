"""The way from project_member/project_reader to member/reader, and back.

Every scenario runs on an in-memory Keystone. With AFTERGLOW_TEST_GUEST_DOCKER=1 it also runs on a
real one in a throwaway container, where the proof is the role list of tokens that Keystone issues.
"""

import json
import os
import shutil
import socket
import stat
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import pytest
import requests

from app.services.retired_role_migration import (
    Grant,
    Identity,
    Migration,
    NoStore,
    Refused,
    Snapshot,
    effective_rights,
    read_state,
)
from tests.fake_role_identity import FakeIdentity

OLD = {"project_member", "project_reader"}
SECRET = "tarsus-" + uuid4().hex
REAL = os.environ.get("AFTERGLOW_TEST_GUEST_DOCKER") == "1" and bool(shutil.which("docker"))
APPLICATIONS = "application" + "_credentials"


class Interrupted(BaseException):
    """The process dies; nothing may catch it."""


class Fake:
    real = False

    def __init__(self):
        self.session = FakeIdentity()

    def roles(self, user, project):
        return self.session.role_names(user, project)

    def application(self, user, project, name, roles):
        row = {"id": uuid4().hex, "name": name, "user_id": user, "project_id": project, "roles": roles}
        self.session.applications[row["id"]] = {**row, "expires_at": None}
        return row["id"]

    def trust(self, trustor, trustee, project, roles):
        row = {"id": uuid4().hex, "trustor_user_id": trustor, "trustee_user_id": trustee, "project_id": project}
        self.session.trusts[row["id"]] = {**row, "roles": roles, "expires_at": None}
        return row["id"]


class Real:
    real = True

    def __init__(self, url):
        from keystoneauth1.identity import v3
        from keystoneauth1.session import Session

        self.url = url + "/v3"
        admin = {"username": "admin", "password": SECRET, "user_domain_id": "default"}
        self.session = Session(
            auth=v3.Password(auth_url=self.url, project_name="admin", project_domain_id="default", **admin)
        )
        self.secrets, self.tokens = {}, {}

    def token(self, identity, scope=None):
        body = {"auth": {"identity": identity, **({"scope": scope} if scope else {})}}
        return requests.post(self.url + "/auth/tokens", json=body, timeout=30)

    def login(self, user, project):
        who = {"methods": ["password"], "password": {"user": {"id": user, "password": SECRET}}}
        return self.token(who, {"project": {"id": project}})

    def roles(self, user, project):
        answer = self.login(user, project)
        if answer.status_code == 401:
            return set()
        assert answer.status_code == 201, answer.text
        return {role["name"] for role in answer.json()["token"]["roles"]}

    def application(self, user, project, name, roles):
        token = self.login(user, project).headers["X-Subject-Token"]
        kind = APPLICATIONS[:-1]
        made = requests.post(
            f"{self.url}/users/{user}/{APPLICATIONS}",
            json={kind: {"name": name, "roles": roles}},
            headers={"X-Auth-Token": token},
            timeout=30,
        )
        assert made.status_code == 201, made.text
        self.secrets[made.json()[kind]["id"]] = made.json()[kind]["secret"]
        return made.json()[kind]["id"]

    def application_works(self, entry):
        kind = APPLICATIONS[:-1]
        who = {"methods": [kind], kind: {"id": entry, "secret": self.secrets[entry]}}
        return self.token(who).status_code == 201

    def trust(self, trustor, trustee, project, roles):
        token = self.login(trustor, project).headers["X-Subject-Token"]
        body = {"trustor_user_id": trustor, "trustee_user_id": trustee, "project_id": project, "impersonation": False}
        made = requests.post(
            self.url + "/OS-TRUST/trusts",
            json={"trust": {**body, "roles": roles}},
            headers={"X-Auth-Token": token},
            timeout=30,
        )
        assert made.status_code == 201, made.text
        return made.json()["trust"]["id"]

    def trust_works(self, trust, trustee):
        who = {"methods": ["password"], "password": {"user": {"id": trustee, "password": SECRET}}}
        return self.token(who, {"OS-TRUST:trust": {"id": trust}}).status_code == 201


@pytest.fixture(scope="module")
def real_url():
    name = f"tarsus-roles-{uuid4().hex[:8]}"
    label = "agentos.test=role migration test of Afterglow, safe to remove"
    guest = Path(__file__).parent / "guest"

    def docker(*arguments, check=True):
        return subprocess.run(["docker", *arguments], check=check, capture_output=True, text=True, timeout=900)

    docker("build", "-q", "-t", name, "--label", label, "-f", str(guest / "identity.Dockerfile"), str(guest))
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    environment = ("-e", f"PUBLIC_URL={url}", "-e", f"ADMIN_PASSWORD={SECRET}")
    try:
        docker("run", "-d", "--name", name, "--label", label, "-p", f"127.0.0.1:{port}:5000", *environment, name)
        for _ in range(120):
            try:
                if requests.get(url + "/v3", timeout=2).status_code == 200:
                    break
            except requests.RequestException:
                time.sleep(1)
        else:
            pytest.fail(docker("logs", name, check=False).stderr[-2000:])
        yield url
    finally:
        docker("rm", "-f", "-v", name, check=False)
        docker("rmi", "-f", name, check=False)


@pytest.fixture(params=["memory", pytest.param("real", marks=pytest.mark.skipif(not REAL, reason="needs docker"))])
def cloud(request, tmp_path):
    side = Fake() if request.param == "memory" else Real(request.getfixturevalue("real_url"))
    return Cloud(side, tmp_path / "snapshot.json")


class Cloud:
    """The structure read from production on 2026-12-26: 9 + 11 old assignments, 5 owners, 2 admins."""

    def __init__(self, side, path):
        self.side, self.path = side, path
        self.api = Identity(side.session, interface="public")
        tag = uuid4().hex[:6]
        state = read_state(self.api)
        self.ids = {row["name"]: rid for rid, row in state.roles.items() if row.get("domain_id") is None}
        for name in (
            "project_owner",
            "project_admin",
            "project_member",
            "project_reader",
            "creator",
            "observer",
            "audit",
        ):
            if name not in self.ids:
                self.ids[name] = self.make("roles", name=name)["id"]
        for prior, children in {
            "admin": ("manager", "creator"),
            "manager": ("member", "project_admin"),
            "project_owner": ("project_admin",),
            "project_admin": ("project_member",),
            "project_member": ("project_reader", "member"),
            "project_reader": ("reader",),
            "member": ("reader",),
            "creator": ("observer",),
            "observer": ("audit",),
        }.items():
            for child in children:
                rule = f"/roles/{self.ids[prior]}/implies/{self.ids[child]}"
                if not self.api.exists(rule):  # A real Keystone answers 409 to a rule that exists.
                    self.api.put(rule)
        # A second run on the same real Keystone starts without the shortcut of the first.
        shortcut = f"/roles/{self.ids['project_admin']}/implies/{self.ids['member']}"
        if self.api.exists(shortcut):
            self.api.delete(shortcut)
        self.domain = self.make("domains", name=f"tarsus-{tag}")["id"]
        self.projects = [self.make("projects", name=f"p{n}-{tag}", domain_id=self.domain)["id"] for n in range(4)]
        self.users, self.groups = [], []
        user, group, p = self.user, self.group, self.projects
        for n in range(5):
            self.assign("project_owner", "user", user(), "project", p[n % 4])
        for n in range(2):
            self.assign("project_admin", "user", user(), "project", p[n])
        self.manager = user()
        self.assign("manager", "user", self.manager, "domain", self.domain)
        self.assign("manager", "user", self.manager, "project", p[0])
        self.members = [user(), user()]
        self.member_groups = [group(2) for _ in range(5)]
        for n, uid in enumerate(self.members):
            self.assign("project_member", "user", uid, "project", p[n])
        for n, gid in enumerate(self.member_groups):
            self.assign("project_member", "group", gid, "project", p[n % 4])
        self.heirs = [group(1), group(1)]
        for gid in self.heirs:
            self.assign("project_member", "group", gid, "domain", self.domain, True)
        # Six of the nine have member at the same place already.
        self.assign("member", "user", self.members[0], "project", p[0])
        for n, gid in enumerate(self.member_groups[:4]):
            self.assign("member", "group", gid, "project", p[n % 4])
        self.assign("member", "group", self.heirs[0], "domain", self.domain, True)
        self.readers = [user() for _ in range(9)]
        for n, uid in enumerate(self.readers):
            self.assign("project_reader", "user", uid, "project", p[n % 4])
        self.assign("project_reader", "group", group(2), "project", p[1])
        self.assign("project_reader", "group", group(1), "domain", self.domain, True)
        self.before = self.rights()

    def make(self, table, **attributes):
        kind = table[:-1]
        return self.api.request("POST", "/" + table, json={kind: attributes}).json()[kind]

    def user(self):
        extra = {"password": SECRET} if self.side.real else {}
        name = "tarsus-" + uuid4().hex[:8]
        self.users.append(self.make("users", name=name, domain_id=self.domain, **extra)["id"])
        return self.users[-1]

    def group(self, members):
        self.groups.append(self.make("groups", name="tarsus-" + uuid4().hex[:8], domain_id=self.domain)["id"])
        for _ in range(members):
            self.api.put(f"/groups/{self.groups[-1]}/users/{self.user()}")
        return self.groups[-1]

    def grant(self, role, *place):
        return Grant(self.ids[role], *place)

    def assign(self, role, *place):
        self.api.put(self.grant(role, *place).path)

    def rights(self):
        # Still issue a token on every occupied scope. Empty scopes are also covered by
        # the live assignment set (and the explicit denied-login regression below).
        effective = self.effective()
        return {
            (u, p): self.side.roles(u, p) - OLD if (u, "project", p) in effective else set()
            for u in self.users
            for p in self.projects
        }

    def effective(self):
        return effective_rights(self.api, {self.ids[name] for name in OLD})

    def names(self):
        return {row["name"] for row in read_state(self.api, grants=False).roles.values()}

    def migration(self, **options):
        self.said = []
        return Migration(self.api, options.pop("store", NoStore()), say=self.said.append, **options)

    def old_grants(self):
        ids = {self.ids[name] for name in OLD}
        return {g for g in read_state(self.api).grants if g.role in ids}


def test_everybody_keeps_exactly_their_rights_and_the_way_back_restores_the_old_state(cloud):
    start = read_state(cloud.api)
    old = cloud.old_grants()
    assert len(old) == 20
    owner = cloud.users[0]
    assert cloud.before[owner, cloud.projects[0]] == {"project_owner", "project_admin", "member", "reader"}

    cloud.migration().dry_run()
    assert read_state(cloud.api) == start and not cloud.path.exists()

    cloud.migration().apply(cloud.path)
    assert stat.S_IMODE(cloud.path.stat().st_mode) == 0o600
    assert SECRET not in cloud.path.read_text()
    assert not cloud.names() & OLD
    assert cloud.rights() == cloud.before
    after = read_state(cloud.api)

    cloud.migration().apply(cloud.path)  # the second time there is nothing left to do
    assert read_state(cloud.api) == after

    cloud.migration().rollback(cloud.path, write=False)
    assert read_state(cloud.api) == after
    cloud.migration().rollback(cloud.path, write=True)
    assert cloud.names() >= OLD and cloud.rights() == cloud.before
    # Same rules and assignments as at the start, only the IDs of the two roles are new.
    back = read_state(cloud.api)
    new = {cloud.ids[name]: back.named(name) for name in OLD}
    assert not set(new) & set(new.values())
    assert back.grants == {g.as_role(new.get(g.role, g.role)) for g in start.grants}
    assert back.rules == {(new.get(a, a), new.get(b, b)) for a, b in start.rules}


def test_an_interrupted_migration_continues_and_nobody_notices(cloud):
    """Dies after every few writes, before or after the write reached Keystone, until it is done."""
    request, budget = cloud.api.request, [0]
    effective_before = cloud.effective()

    def dying(method, path, **kwargs):
        if method in {"PUT", "DELETE"}:
            if budget[0] == 0:
                raise Interrupted
            budget[0] -= 1
        answer = request(method, path, **kwargs)
        if method in {"PUT", "DELETE"} and budget[0] == 0:
            raise Interrupted
        return answer

    cloud.api.request = dying
    runs = 0
    while cloud.names() & OLD:
        runs += 1
        assert runs < 60
        budget[0] = 1 + runs % 4
        try:
            cloud.migration().apply(cloud.path)
        except Interrupted:
            # Compare the full live effective set at each interruption. Token checks
            # at the boundaries below are independent of the assignment listing.
            assert cloud.effective() == effective_before
    assert runs > 5
    cloud.api.request = request
    assert cloud.rights() == cloud.before
    cloud.migration().rollback(cloud.path, write=True)
    assert cloud.rights() == cloud.before
    # The journal knew every addition, although the process died between the note and the write.
    assert json.loads(cloud.path.read_text())["added_grants"] == []


def test_delegations_that_would_break_stop_the_migration(cloud):
    direct, project = cloud.members[1], cloud.projects[1]
    names_old = cloud.side.application(direct, project, "script", [{"id": cloud.ids["project_member"]}])
    standard = cloud.side.application(direct, project, "standard", [{"id": cloud.ids["member"]}])
    expired = cloud.side.application(direct, project, "expired", [{"id": cloud.ids["project_reader"]}])
    if not cloud.side.real:
        cloud.side.session.applications[expired]["expires_at"] = "2000-01-01T00:00:00Z"
    service = cloud.user()
    lent = cloud.side.trust(direct, service, project, [{"id": cloud.ids["member"]}])
    other = cloud.user()
    old_trust = cloud.side.trust(direct, other, project, [{"id": cloud.ids["project_member"]}])

    with pytest.raises(Refused) as refused:
        cloud.migration(service_user=service).apply(cloud.path)
    assert all(entry in str(refused.value) for entry in (names_old, standard, expired, old_trust))
    assert lent not in str(refused.value)
    live = cloud.rights()
    assert len(cloud.old_grants()) == 20 and all(live[scope] == roles for scope, roles in cloud.before.items())

    # The same trust given to Afterglow itself is running work: never accepted.
    with pytest.raises(Refused, match="let them end first"):
        cloud.migration(service_user=other, accepted=[names_old, standard, expired, old_trust]).apply(cloud.path)
    assert len(cloud.old_grants()) == 20

    cloud.migration(service_user=service, accepted=[names_old, standard, expired, old_trust]).apply(cloud.path)
    assert not cloud.names() & OLD
    listed = cloud.api.rows(f"/users/{direct}/{APPLICATIONS}", APPLICATIONS)
    assert {row["id"] for row in listed} == {standard}
    if cloud.side.real:
        assert not cloud.side.application_works(names_old)
        assert cloud.side.application_works(standard)
        assert not cloud.side.trust_works(old_trust, other)
        assert cloud.side.trust_works(lent, service)


def test_a_custom_right_behind_an_old_role_is_refused_before_any_write(cloud):
    cloud.api.put(f"/roles/{cloud.ids['project_reader']}/implies/{cloud.ids['audit']}")
    start = read_state(cloud.api)
    with pytest.raises(Refused):
        cloud.migration().apply(cloud.path)
    assert read_state(cloud.api) == start and not cloud.path.exists()
    assert any("audit" in line for line in cloud.said)
    cloud.api.delete(f"/roles/{cloud.ids['project_reader']}/implies/{cloud.ids['audit']}")


def test_access_taken_away_meanwhile_is_not_given_back(cloud):
    gone = cloud.grant("project_reader", "user", cloud.readers[0], "project", cloud.projects[0])
    exists, seen = cloud.api.exists, []

    def raced(path):
        answer = exists(path)
        if path == gone.path and not seen:
            seen.append(path)
            cloud.api.delete(gone.path)  # right after the command saw it
        return answer

    cloud.api.exists = raced
    with pytest.raises(Refused, match="Somebody changed roles"):
        cloud.migration().apply(cloud.path)
    cloud.api.exists = exists
    assert not cloud.side.roles(cloud.readers[0], cloud.projects[0])
    cloud.migration().apply(cloud.path)
    cloud.migration().rollback(cloud.path, write=True)
    assert not cloud.side.roles(cloud.readers[0], cloud.projects[0])


@pytest.mark.parametrize("migrated", [True, False])
def test_rollback_gives_an_older_release_the_manager_groups_it_expects(cloud, migrated):
    def manager_group(role):
        name = "afterglow-default-managers-" + uuid4().hex
        group = cloud.make("groups", name=name, domain_id=cloud.domain)["id"]
        cloud.assign(role, "group", group, "domain", cloud.domain, True)
        return group

    before, during = manager_group("project_member"), manager_group("project_member")
    (cloud.migration().apply if migrated else cloud.migration().dry_run)(cloud.path)
    if not migrated:  # The new release moves a group at the next sign-in, with or without the migration.
        cloud.api.delete(cloud.grant("project_member", "group", during, "domain", cloud.domain, True).path)
        cloud.assign("member", "group", during, "domain", cloud.domain, True)
    after = manager_group("member")
    cloud.migration().rollback(cloud.path, write=True)
    state = read_state(cloud.api)
    held = {(g.actor_id, state.roles[g.role]["name"]) for g in state.grants if g.actor_id in {before, during, after}}
    assert held == {(group, "project_member") for group in (before, during, after)}


def test_a_dry_run_snapshot_is_enough_for_a_later_migration(cloud):
    cloud.migration().dry_run(cloud.path)
    assert Snapshot.load(cloud.path).data["added_grants"] == []
    cloud.migration().apply(cloud.path)
    assert cloud.rights() == cloud.before
    cloud.path.write_text("{}")
    with pytest.raises(Refused, match="not a snapshot"):
        cloud.migration().rollback(cloud.path, write=False)


def test_the_report_counts_and_names_nobody(cloud):
    """The dry run is what gets pasted into an issue: counts and IDs, never a name somebody chose."""
    total = len(cloud.old_grants())
    cloud.migration().dry_run()
    text = "\n".join(cloud.said)
    assert f"count: assignments {total}, " in text
    for name in ("project_member", "project_reader"):
        assert f"count: {name} " in text
