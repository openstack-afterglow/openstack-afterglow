"""A resident's vCPU and memory chosen as two numbers, with the real composer, publisher and Placement arithmetic."""

import copy
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient

from app.api.compute import gpu_resident_resize as routes
from app.models.db import GpuResidentInstance
from app.services import (
    flavor_capacity,
    flavor_composition,
    flavor_eligibility,
    gpu_audio,
    managed_flavors,
    nova,
)
from app.services import gpu_resident_resize as resize
from app.services import gpu_resident_resize_native as native
from tests.gpu_resident_resize_cloud import GPU as CATALOG_GPU
from tests.gpu_resident_resize_cloud import OLD, PROJECT, RID, Cloud, flavor
from tests.test_flavor_capacity import GPU_A1, GPU_A2, ONE, ROOT_A, ROOT_B, allocation
from tests.test_flavor_capacity import cloud as cloud
from tests.test_gpu_resident_resize import CODE, DOMAIN, MANAGER, drive, read
from tests.test_gpu_resident_resize import env as env
from tests.test_managed_flavors import AUDIO, GPU, host, profile
from tests.test_managed_flavors import environment as environment

URL = f"/gpu-reservations/resident-instances/{RID}/resize"
GIB = 1024
AUDIO_A1, AUDIO_A2 = (f"6f1d3a62-6c1b-4d5e-9a10-0000000001a{index}" for index in (1, 2))
# Captured before any fixture replaces them.
EVALUATE, REQUIRE = flavor_eligibility.evaluate_project_flavors, flavor_eligibility.require_flavor_eligible
CAPACITIES, SAME_HOST = flavor_capacity.evaluate_flavor_capacities, native.same_host_capacity


def policy_host(root, *, cpu=128, ram=1024 * GIB):
    return {**host(cpu=cpu, ram=ram, gpu=2, audio=2), "id": root, "name": root[-1]}


class SizeCloud(Cloud):
    """The resident's cloud, whose project also sees every flavor that the publisher granted to it."""

    def __init__(self, published, current):
        super().__init__()
        self.published = published
        self.catalog = [current]
        self.current = current
        self.live[OLD].flavor_id = current.id

    def visible(self):
        return [*self.catalog, *self.published()]

    def flavors(self):
        return [SimpleNamespace(id=item.id, ephemeral=0, swap="") for item in self.visible()]

    def info(self, conn, sid):
        used = next(item for item in self.visible() if item.id == self.get_server(sid).flavor_id)
        snapshot = {"vcpus": used.vcpus, "ram": used.ram, "disk": used.disk, "extra_specs": used.extra_specs}
        return SimpleNamespace(id=sid, flavor_id="", flavor_name=used.name, _flavor_snapshot=snapshot)


@pytest_asyncio.fixture
async def sizes(env, environment, cloud, monkeypatch):
    """One GPU host that is nearly full with the resident itself. ``use(vcpus, ram)`` sets its present size."""
    managed = environment
    managed.policy["hosts"] = [policy_host(ROOT_A)]
    managed.policy["gpu_profiles"] = [profile("h100")]
    managed.projects[PROJECT] = {"domain_id": DOMAIN, "limits": {GPU: 8}}
    specs = managed_flavors.compose_shape(
        managed.policy["hosts"], managed.policy["gpu_profiles"], vcpus=2, ram_mb=GIB, gpu_profile_id="h100", gpu_count=1
    )["extra_specs"]
    quota = {name: {"limit": -1, "in_use": 0, "reserved": 0} for name in ("instances", "cores", "ram")}
    hidden, lookups, authorizations = set(), [], []

    def published():
        return [
            flavor_composition._flavor({**vars(row), "extra_specs": managed.compute.specs[fid]})
            for fid, row in managed.compute.rows.items()
            if PROJECT in managed.compute.access[fid] and fid not in hidden
        ]

    cloud.add_host(ROOT_A, vcpu=(32, 0), ram=(128 * GIB, 0), zone="nova")
    for child, resource, used in ((GPU_A1, GPU, 1), (GPU_A2, GPU, 0), (AUDIO_A1, AUDIO, 1), (AUDIO_A2, AUDIO, 0)):
        cloud.add_device(ROOT_A, child, resource, used)
    route = cloud._route
    state = SimpleNamespace(
        env=env, managed=managed, placement=cloud, quota=quota, hidden=hidden, authorizations=authorizations
    )

    def placement(path, params):
        if path == f"/placement/allocations/{OLD}":
            return 200, {
                "project_id": PROJECT,
                "allocations": {
                    ROOT_A: {"resources": {"VCPU": state.current.vcpus, "MEMORY_MB": state.current.ram}},
                    GPU_A1: {"resources": {GPU: 1}},
                    AUDIO_A1: {"resources": {AUDIO: 1}},
                },
            }
        provider = next(
            (row for row in cloud.providers if path == f"/placement/resource_providers/{row['uuid']}"), None
        )
        return (200, provider) if provider else route(path, params)

    def use(vcpus, ram, *, others=(0, 0), marked=True):
        given = specs if marked else {**CATALOG_GPU}
        state.current = flavor(f"g.{vcpus}", vcpus, ram, specs=given)
        env.cloud = SizeCloud(published, state.current)
        cloud.usages[ROOT_A] = {"VCPU": vcpus + others[0], "MEMORY_MB": ram + others[1]}

    def list_flavors(conn):
        lookups.append(1)
        assert conn is env.cloud, "the project's own view decides what it can use"
        return env.cloud.visible()

    @asynccontextmanager
    async def operator(project_id, info):
        assert (project_id, info["project_id"], info["user_id"]) == (PROJECT, PROJECT, "manager")
        yield SimpleNamespace(compute=managed.compute)

    async def authorize(info, project_id, **options):
        assert info["project_id"] == project_id == PROJECT and not options.get("admin")
        authorizations.append(options)
        return ("login",)

    monkeypatch.setattr(cloud, "_route", placement)
    monkeypatch.setattr(flavor_composition, "_operator", operator)
    monkeypatch.setattr(flavor_composition, "_authorize", authorize)
    monkeypatch.setattr(flavor_eligibility, "evaluate_project_flavors", EVALUATE)
    monkeypatch.setattr(flavor_eligibility, "require_flavor_eligible", REQUIRE)
    monkeypatch.setattr(
        flavor_eligibility.compute_pools, "project_pool_snapshot", AsyncMock(return_value={"enabled": False})
    )
    monkeypatch.setattr(
        flavor_eligibility.gpu_quota,
        "get_effective_gpu_quota_status",
        AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(flavor_capacity, "evaluate_flavor_capacities", CAPACITIES)
    monkeypatch.setattr(native, "same_host_capacity", SAME_HOST)
    monkeypatch.setattr(
        resize.flavor_automation_policy, "load_policy", AsyncMock(side_effect=lambda: copy.deepcopy(managed.policy))
    )
    monkeypatch.setattr(nova, "list_flavors", list_flavors)
    monkeypatch.setattr(
        nova, "find_project_flavor", lambda conn, wanted: next((i for i in conn.visible() if i.id == wanted), None)
    )
    monkeypatch.setattr(nova, "get_project_quota", lambda *args, **kwargs: copy.deepcopy(quota))
    monkeypatch.setattr(resize, "PUBLISH_POLL", 0)
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes.require_domain_manager] = lambda: {**MANAGER, "identity_domain_id": "home"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        state.client = client
        state.use = use
        use(14, 64 * GIB)
        yield state


async def ask(sizes, vcpus, ram, changes=None, **extra):
    body = {"vcpus": vcpus, "ram_mb": ram, "confirmation": "lab-gpu", "affected_ids": [], **extra, **(changes or {})}
    return await sizes.client.post(URL, json=body)


async def options(sizes):
    response = await sizes.client.get(URL + "/composer-options")
    assert response.status_code == 200, response.text
    return response.json()


def offers(snapshot, vcpus, ram):
    (variant,) = snapshot["variants"]
    return any(
        all(
            region[axis]["min"] <= value <= region[axis]["max"] and value % region[axis]["step"] == 0
            for axis, value in (("vcpus", vcpus), ("ram_mb", ram))
        )
        for region in variant["regions"]
    )


async def untouched(sizes):
    assert sizes.env.cloud.events == [] and await read(sizes.env) is None
    assert (await read(sizes.env, GpuResidentInstance)).status == "ready"


@pytest.mark.parametrize("vcpus", [14, 15])
async def test_an_unusual_current_size_is_reported_and_counts_as_available(sizes, vcpus):
    # 32 vCPU and 128 GiB on the host; others use 12 and 48 GiB, so nothing of this size is free next to it.
    sizes.use(vcpus, 64 * GIB, others=(12, 48 * GIB))
    result = await options(sizes)
    assert result["current"] == {"vcpus": vcpus, "ram_mb": 64 * GIB, "gpu_profile_id": "h100", "gpu_count": 1}
    assert [(row["gpu_profile_id"], row["gpu_count"]) for row in result["variants"]] == [("h100", 1)]
    assert result["quota"] == {"vcpus": None, "ram_mb": None}
    assert offers(result, 20, 80 * GIB) and offers(result, 14, 64 * GIB) and offers(result, 2, GIB)
    assert not offers(result, 22, 80 * GIB) and not offers(result, 20, 81 * GIB) and not offers(result, 15, GIB)


async def test_the_quota_includes_what_the_instance_gives_back(sizes):
    sizes.quota["cores"] = {"limit": 20, "in_use": 18, "reserved": 0}
    sizes.quota["ram"] = {"limit": 100 * GIB, "in_use": 100 * GIB, "reserved": 0}
    result = await options(sizes)
    assert result["quota"] == {"vcpus": 16, "ram_mb": 64 * GIB}
    assert offers(result, 16, 64 * GIB)
    assert not offers(result, 18, 64 * GIB) and not offers(result, 16, 65 * GIB)
    refused = await ask(sizes, 18, 64 * GIB)
    assert (refused.status_code, refused.json()["detail"]) == (409, CODE + "quota")
    assert sizes.managed.compute.rows == {}, "a refused size must not leave a flavor behind"
    await untouched(sizes)


async def test_room_on_another_host_is_offered_too(sizes):
    sizes.managed.policy["hosts"].append(policy_host(ROOT_B))
    sizes.use(14, 64 * GIB, others=(18, 64 * GIB))
    sizes.placement.add_host(ROOT_B, vcpu=(48, 0), ram=(32 * GIB, 0), zone="nova")
    gpu, audio = (f"6f1d3a62-6c1b-4d5e-9a10-0000000001b{index}" for index in (1, 2))
    sizes.placement.add_device(ROOT_B, gpu, GPU)
    sizes.placement.add_device(ROOT_B, audio, AUDIO)
    query = "|".join(["VCPU:1,MEMORY_MB:1", *(f"resources_PCI{i}={rc}:1" for i, rc in enumerate(sorted((GPU, AUDIO))))])
    sizes.placement.answers[query] = [allocation({ROOT_B: ONE, gpu: {GPU: 1}, audio: {AUDIO: 1}})]
    result = await options(sizes)
    assert offers(result, 14, 64 * GIB) and offers(result, 48, 32 * GIB)
    assert not offers(result, 16, 64 * GIB)


async def test_a_host_limit_is_refused_and_publishes_nothing(sizes):
    refused = await ask(sizes, 34, 64 * GIB)
    assert (refused.status_code, refused.json()["detail"]) == (409, CODE + "capacity")
    assert sizes.managed.compute.rows == {}
    await untouched(sizes)


async def test_no_size_is_published_while_a_disk_is_being_copied(sizes, monkeypatch):
    monkeypatch.setattr(resize.auto_backup, "in_flight", AsyncMock(return_value=True))
    refused = await ask(sizes, 18, 65 * GIB)
    assert (refused.status_code, refused.json()["detail"]) == (409, CODE + "backup_running")
    assert sizes.managed.compute.rows == {}
    await untouched(sizes)


async def test_an_unknown_host_state_offers_and_accepts_nothing(sizes):
    sizes.placement.failures["/placement/allocation_candidates"] = (503, b"down")
    sizes.placement.failures[f"/placement/allocations/{OLD}"] = (503, b"down")
    result = await options(sizes)
    assert result["status"] == "unavailable" and result["current"]["vcpus"] == 14
    refused = await ask(sizes, 16, 64 * GIB)
    assert (refused.status_code, refused.json()["detail"]) == (503, CODE + "capacity_unavailable")
    await untouched(sizes)


async def test_a_new_size_is_published_and_the_resident_moves_to_it(sizes):
    accepted = await ask(sizes, 18, 65 * GIB)
    assert accepted.status_code == 202, accepted.text
    assert (accepted.json()["target"]["vcpus"], accepted.json()["target"]["ram_mb"]) == (18, 65 * GIB)
    (fid,) = sizes.managed.compute.rows
    assert sizes.managed.state["custom_intents"][fid]["vcpus"] == 18, "reconciliation keeps it published"
    assert any(item.get("write") for item in sizes.authorizations)
    row = await drive(sizes.env)
    assert (row.result, row.error_code) == ("succeeded", None)
    resident = await read(sizes.env, GpuResidentInstance)
    assert resident.status == "ready" and resident.instance_request["flavor_id"] == fid
    assert sizes.env.cloud.created == [fid]
    sizes.env.cloud.assert_kept()


async def test_a_new_size_that_does_not_start_goes_back_to_the_unusual_one(sizes):
    assert (await ask(sizes, 18, 65 * GIB)).status_code == 202
    (fid,) = sizes.managed.compute.rows
    sizes.env.cloud.outcomes[fid] = "ERROR"
    row = await drive(sizes.env)
    assert (row.result, row.facts["previous"]["vcpus"]) == ("restored", 14)
    assert sizes.env.cloud.created == [fid, sizes.current.id]
    sizes.env.cloud.assert_kept()


async def test_an_existing_size_is_used_without_publishing(sizes):
    sizes.env.cloud.catalog.append(flavor("g.16", 16, 64 * GIB, specs=sizes.current.extra_specs | {}))
    sizes.managed.state["custom_intents"]["g.16"] = {}
    accepted = await ask(sizes, 16, 64 * GIB)
    assert accepted.json()["target"]["name"] == "g.16"
    assert sizes.managed.compute.rows == {}


async def test_waits_for_a_flavor_that_the_project_cannot_use_yet(sizes, monkeypatch):
    """Nova accepted the flavor, but the project's own list shows it a little later."""
    listing, waits = nova.list_flavors, []

    async def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 2:
            sizes.hidden.clear()

    def late(conn):
        if not waits:
            sizes.hidden.update(sizes.managed.compute.rows)
        return listing(conn)

    monkeypatch.setattr(nova, "list_flavors", late)
    monkeypatch.setattr(resize.asyncio, "sleep", sleep)
    accepted = await ask(sizes, 18, 65 * GIB)
    assert accepted.status_code == 202, accepted.text
    assert len(waits) == 2 and len(sizes.managed.compute.rows) == 1


async def test_a_flavor_that_stays_unusable_is_reported_as_preparing_and_can_be_asked_again(sizes, monkeypatch):
    listing = nova.list_flavors

    def never(conn):
        sizes.hidden.update(sizes.managed.compute.rows)
        return listing(conn)

    with monkeypatch.context() as patch:
        patch.setattr(nova, "list_flavors", never)
        patch.setattr(resize, "PUBLISH_WAIT", 0)
        waiting = await ask(sizes, 18, 65 * GIB)
    assert (waiting.status_code, waiting.json()["detail"]) == (409, CODE + "preparing")
    await untouched(sizes)
    sizes.hidden.clear()
    assert (await ask(sizes, 18, 65 * GIB)).status_code == 202
    assert len(sizes.managed.compute.rows) == 1, "the same flavor, not a second one"


async def test_the_worker_waits_for_a_new_flavor_before_it_touches_the_server(sizes):
    assert (await ask(sizes, 18, 65 * GIB)).status_code == 202
    sizes.hidden.update(sizes.managed.compute.rows)
    from app.services import gpu_resident_resize_worker as worker

    await worker.tick(now=sizes.env.now)
    row = await read(sizes.env)
    assert (row.step, row.result, sizes.env.cloud.events) == ("preflight", None, [])
    sizes.hidden.clear()
    assert (await drive(sizes.env)).result == "succeeded"


async def test_a_flavor_that_never_returns_ends_the_change_with_the_same_server(sizes):
    assert (await ask(sizes, 18, 65 * GIB)).status_code == 202
    sizes.hidden.update(sizes.managed.compute.rows)
    row = await drive(sizes.env)
    assert (row.result, row.error_code) == ("failed", CODE + "flavor_unavailable")
    assert sizes.env.cloud.events == [] and list(sizes.env.cloud.live) == [OLD]


async def test_only_existing_sizes_are_offered_when_the_policy_has_other_gpu_requests(sizes):
    """A manual flavor with its own GPU alias cannot be composed, but its siblings still work."""
    sizes.use(14, 64 * GIB, marked=False)
    sizes.env.cloud.catalog += [flavor("g.16", 16, 64 * GIB), flavor("g.64", 64, 64 * GIB)]
    sizes.managed.policy["gpu_profiles"][0]["extra_specs"]["pci_passthrough:alias"] = "other:1,h100-audio:1"
    sizes.managed.policy["gpu_profiles"][0]["alias_resource_classes"]["other"] = GPU
    refused = await ask(sizes, 18, 64 * GIB)
    assert (refused.status_code, refused.json()["detail"]) == (409, CODE + "size_unsupported")
    await untouched(sizes)
    result = await options(sizes)
    assert not offers(result, 18, 64 * GIB) and not offers(result, 64, 64 * GIB)


@pytest.mark.parametrize(
    "vcpus,ram,code",
    [(14, 64 * GIB, "unchanged"), (15, 64 * GIB, "size_unsupported"), (16, 64 * GIB + 1, "size_unsupported")],
)
async def test_a_size_that_cannot_be_composed_is_named(sizes, vcpus, ram, code):
    refused = await ask(sizes, vcpus, ram)
    assert (refused.status_code, refused.json()["detail"]) == (409, CODE + code)
    await untouched(sizes)


async def test_earlier_clients_still_choose_a_flavor(sizes):
    sizes.env.cloud.catalog.append(flavor("g.16", 16, 64 * GIB, specs=sizes.current.extra_specs))
    listing = (await sizes.client.get(URL + "/flavors")).json()
    assert listing["current"] == {"id": "g.14", "name": "g.14", "vcpus": 14, "ram_mb": 64 * GIB}
    assert [(row["id"], row["selectable"]) for row in listing["flavors"]] == [("g.16", True)]
    body = {"flavor_id": "g.16", "confirmation": "lab-gpu", "affected_ids": []}
    accepted = await sizes.client.post(URL, json=body)
    assert accepted.status_code == 202, accepted.text
    row = await read(sizes.env)
    assert row.facts["target_flavor"] == "g.16" and "composed" not in row.facts
    assert sizes.managed.compute.rows == {} and sizes.authorizations == []
    assert (await drive(sizes.env)).result == "succeeded"


@pytest.mark.parametrize(
    "changes",
    [
        {"flavor_id": "g.16"},
        {"ram_mb": None},
        {"vcpus": None, "ram_mb": None},
        {"vcpus": 0},
        {"vcpus": "16"},
        {"vcpus": 16.5},
    ],
)
async def test_the_size_is_one_complete_choice(sizes, changes):
    assert (await ask(sizes, 16, 64 * GIB, changes)).status_code == 422
    await untouched(sizes)


async def test_the_confirmation_is_compared_exactly_before_anything_is_published(sizes):
    for typed in ("Lab-gpu", " lab-gpu", "lab-gpu\n"):
        refused = await ask(sizes, 18, 65 * GIB, confirmation=typed)
        assert (refused.status_code, refused.json()["detail"]) == (409, CODE + "confirmation")
    assert sizes.managed.compute.rows == {}
    await untouched(sizes)


async def test_an_interrupted_publication_is_completed_before_the_flavor_is_used(sizes, monkeypatch):
    """A flavor without a durable intent would be withdrawn by the next reconciliation."""
    save = managed_flavors._save
    calls = []

    async def fail_last(state, **kwargs):
        calls.append(1)
        if state["custom_intents"]:
            raise RuntimeError("database is away")
        await save(state, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(managed_flavors, "_save", fail_last)
        patch.setattr(resize, "PUBLISH_WAIT", 0)
        assert (await ask(sizes, 18, 65 * GIB)).json()["detail"] == CODE + "preparing"
    (fid,) = sizes.managed.compute.rows
    assert PROJECT in sizes.managed.compute.access[fid] and sizes.managed.state["custom_intents"] == {}
    assert (await ask(sizes, 18, 65 * GIB)).status_code == 202
    assert list(sizes.managed.state["custom_intents"]) == [fid]


@pytest.mark.parametrize(
    "status, detail, project, expected",
    [
        (403, "project_write_required", PROJECT, (403, CODE + "project_role")),
        # A manager of the domain without a role in the resident's project: Keystone refuses to scope the login there.
        (401, "flavor_composition_native_session_invalid", "manager-project", (403, CODE + "project_role")),
        # In the project of the login itself the same answer means that the login ended.
        (401, "flavor_composition_native_session_invalid", PROJECT, (401, "flavor_composition_native_session_invalid")),
        (401, "flavor_composition_session_changed", "manager-project", (401, "flavor_composition_session_changed")),
    ],
)
async def test_a_new_size_needs_a_role_in_the_project(sizes, monkeypatch, status, detail, project, expected):
    monkeypatch.setitem(MANAGER, "project_id", project)
    monkeypatch.setattr(flavor_composition, "_authorize", AsyncMock(side_effect=HTTPException(status, detail)))
    refused = await ask(sizes, 18, 65 * GIB)
    assert (refused.status_code, refused.json()["detail"]) == expected
    assert sizes.managed.compute.rows == {}
    await untouched(sizes)


@pytest.mark.parametrize("fails", [False, True])
async def test_a_resident_with_audio_gets_a_new_size_after_its_model_lost_the_audio_function(sizes, fails):
    """The server and its Placement allocation still have the audio function; the policy and new flavors do not."""
    sizes.managed.policy["gpu_profiles"] = [gpu_audio.detach(profile("h100"))]
    result = await options(sizes)
    assert offers(result, 20, 80 * GIB)
    response = await ask(sizes, 20, 80 * GIB)
    assert response.status_code == 202, response.text
    (published,) = sizes.env.cloud.published()
    assert (published.vcpus, published.ram) == (20, 80 * GIB)
    assert published.extra_specs[gpu_audio.ALIAS_SPEC] == "h100:1"
    if fails:
        sizes.env.cloud.outcomes = {published.id: "reject"}
    row = await drive(sizes.env)
    assert row.result == ("restored" if fails else "succeeded")
    expected = sizes.current.id if fails else published.id
    assert next(iter(sizes.env.cloud.live.values())).flavor_id == expected


@pytest.mark.parametrize("migrated", [False, True])
async def test_a_leftover_flavor_with_audio_is_the_last_choice_after_the_model_lost_it(sizes, migrated):
    specs = sizes.current.extra_specs
    plain = {**specs, gpu_audio.ALIAS_SPEC: "h100:1"}
    leftover, clean = flavor("a", 16, 64 * GIB, specs=specs), flavor("b", 16, 64 * GIB, specs=plain)
    found = resize._of_size([leftover, clean], sizes.current, 16, 64 * GIB, audio=not migrated)
    assert found.id == ("b" if migrated else "a")
