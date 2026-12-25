"""Removing the audio function from one GPU model: policy, flavors, interruption and the way back."""

import copy
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.db import RuntimeSetting
from app.services import compute_pools, flavor_capacity, gpu_audio, gpu_quota_requests, gpu_reservations
from app.services import flavor_automation_policy as policies
from app.services import gpu_audio_migration as svc
from app.services import managed_flavors as managed
from tests.test_managed_flavor_policy import environment as policy_environment  # noqa: F401
from tests.test_managed_flavors import AUDIO, GPU, OTHER, host, profile
from tests.test_managed_flavors import environment as flavor_environment  # noqa: F401

ALIAS = "pci_passthrough:alias"
ADMIN = {"user_id": "admin"}
URL = "/api/v1/admin/flavor-automation"


@pytest.fixture
async def env(flavor_environment, monkeypatch, tmp_path):  # noqa: F811
    env = flavor_environment
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'record.sqlite'}")
    async with engine.begin() as connection:
        await connection.run_sync(RuntimeSetting.__table__.create)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(policies, "get_session_factory", lambda: factory)
    monkeypatch.setattr(policies, "is_db_available", lambda: True)
    monkeypatch.setattr(policies, "_authorize", AsyncMock())

    async def call(function, *args, **kwargs):
        return function(*args, **kwargs)

    monkeypatch.setattr(svc, "run_sync", call)
    hosts = [host(cpu=2, ram=8192)]
    hosts[0]["gpu"][OTHER] = 2
    env.inventory["hosts"] = copy.deepcopy(hosts)
    env.policy.update(hosts=hosts, gpu_profiles=[profile(), profile("4090", OTHER)])
    env.projects["p1"]["limits"][OTHER] = 8
    first = await managed.reconcile(object())
    assert first["status"] == "complete"
    env.compute.events.clear()
    yield env
    await engine.dispose()


def native(env):
    """Everything a user can see of the flavors, without the PCI request."""
    return {
        fid: (
            row.name,
            sorted(env.compute.access[fid]),
            {k: v for k, v in env.compute.specs[fid].items() if k != ALIAS},
        )
        for fid, row in env.compute.rows.items()
    }


def requests(env, gpu):
    return {
        fid: specs[ALIAS]
        for fid, specs in env.compute.specs.items()
        if ALIAS in specs and specs[ALIAS].startswith(f"{gpu}:")
    }


async def change(env, name="3060lhr", *, attach=False, manual=None):
    return await svc.apply(
        object(), name, revision=env.policy["revision"], attach=attach, manual=manual or {}, admin=ADMIN
    )


def writes(env):
    return [event for event in env.compute.events if event[0] in {"create", "spec_write", "grant", "revoke"}]


async def test_one_model_changes_in_place_and_the_others_stay(env):
    before, others = native(env), requests(env, "4090")
    plan = await svc.preview(object(), "3060lhr")
    assert plan["audio"] == "attached" and plan["policy_change"] and not writes(env)
    assert plan["request"] == {"before": "3060lhr:1,3060lhr-audio:1", "after": "3060lhr:1"}
    assert {(row["before"], row["after"], row["status"]) for row in plan["managed"]} == {
        ("3060lhr:1,3060lhr-audio:1", "3060lhr:1", "change"),
        ("3060lhr:2,3060lhr-audio:2", "3060lhr:2", "change"),
    }

    result = await change(env)
    assert result["audio"] == "detached" and not result["failed"] and not result["policy_change"]
    assert {row["status"] for row in result["managed"]} == {"done"}
    assert set(requests(env, "3060lhr").values()) == {"3060lhr:1", "3060lhr:2"}
    assert native(env) == before and requests(env, "4090") == others
    assert {event[0] for event in writes(env)} == {"spec_write"}

    env.compute.events.clear()
    assert not (await change(env))["failed"]
    after = await managed.reconcile(object())
    # The same IDs are still the approved standard sizes: nothing is retired, recreated or in conflict.
    assert after["status"] == "complete" and {row["status"] for row in after["items"]} == {"unchanged"}
    assert native(env) == before and not writes(env)


async def test_the_way_back_restores_policy_and_flavors_exactly(env):
    policy, specs = copy.deepcopy(env.policy["gpu_profiles"]), copy.deepcopy(env.compute.specs)
    await change(env)
    result = await change(env, attach=True)
    assert result["audio"] == "attached" and {row["status"] for row in result["managed"]} == {"done"}
    assert env.policy["gpu_profiles"] == policy and env.compute.specs == specs
    assert (await managed.reconcile(object()))["status"] == "complete"


@pytest.mark.parametrize("attach", [False, True])
async def test_an_interrupted_change_is_continued_by_asking_again(env, monkeypatch, attach):
    if attach:
        await change(env)
    edit, done = svc._edit, []

    async def crash(*args):
        if len(done) == 2:
            raise RuntimeError("process ended")
        done.append(args)
        return await edit(*args)

    monkeypatch.setattr(svc, "_edit", crash)
    with pytest.raises(HTTPException, match="gpu_audio_incomplete"):
        await change(env, attach=attach)
    monkeypatch.setattr(svc, "_edit", edit)
    plan = await svc.preview(object(), "3060lhr", attach=attach)
    assert not plan["policy_change"] and {row["status"] for row in plan["managed"]} == {"done", "change"}
    result = await change(env, attach=attach)
    assert {row["status"] for row in result["managed"]} == {"done"}
    assert (await managed.reconcile(object()))["status"] == "complete"


async def test_the_background_pass_finishes_a_removal_that_was_interrupted(env, monkeypatch):
    before = native(env)
    monkeypatch.setattr(svc, "_edit", AsyncMock(side_effect=RuntimeError("process ended")))
    with pytest.raises(HTTPException):
        await change(env)
    assert all("audio" in request for request in requests(env, "3060lhr").values())
    result = await managed.reconcile(object())
    assert result["status"] == "complete"
    assert {row["status"] for row in result["items"] if row["gpu_resource_class"] == GPU} == {"updated"}
    assert not any("audio" in request for request in requests(env, "3060lhr").values())
    assert all("audio" in request for request in requests(env, "4090").values()) and native(env) == before


async def test_a_lost_response_is_decided_by_what_nova_has(env, monkeypatch):
    write, calls = env.compute.create_flavor_extra_specs, []

    def lose(fid, specs):
        calls.append(fid)
        if len(calls) > 1:  # The first request never arrives; the answers of the others are lost.
            write(fid, specs)
        raise TimeoutError

    monkeypatch.setattr(env.compute, "create_flavor_extra_specs", lose)
    result = await change(env)
    assert result["failed"] == calls[:1] and len(calls) == len(result["managed"])
    assert [row["id"] for row in result["managed"] if row["status"] == "change"] == calls[:1]
    monkeypatch.setattr(env.compute, "create_flavor_extra_specs", write)
    assert not (await change(env))["failed"]


async def test_a_profile_without_a_record_is_never_given_audio_by_the_background_pass(env):
    fid = next(iter(requests(env, "4090")))
    env.compute.specs[fid][ALIAS] = gpu_audio.without(env.compute.specs[fid][ALIAS], {"4090-audio"})
    result = await managed.reconcile(object())
    assert result["status"] == "unavailable" and "audio" not in env.compute.specs[fid][ALIAS]


async def test_policy_refusals_leave_nova_alone(env):
    with pytest.raises(HTTPException, match="revision_conflict"):
        await svc.apply(object(), "3060lhr", revision=99, attach=False, manual={}, admin=ADMIN)
    with pytest.raises(HTTPException, match="gpu_audio_profile_not_found"):
        await change(env, "missing")
    env.compute.rows["foreign"] = SimpleNamespace(
        **{**vars(next(iter(env.compute.rows.values()))), "id": "foreign", "name": "x", "description": "other owner"}
    )
    env.compute.specs["foreign"] = dict(next(s for s in env.compute.specs.values() if "3060lhr:1" in s.get(ALIAS, "")))
    env.compute.access["foreign"] = set()
    result = await change(env)
    assert next(row for row in result["managed"] if row["id"] == "foreign")["status"] == "conflict"
    assert "audio" in env.compute.specs["foreign"][ALIAS]


def add_manual(env, fid, alias, **specs):
    env.compute.rows[fid] = SimpleNamespace(
        id=fid,
        name=fid,
        vcpus=4,
        ram=8192,
        disk=40,
        ephemeral=0,
        swap=0,
        rxtx_factor=1.0,
        is_public=True,
        description=None,
    )
    env.compute.specs[fid], env.compute.access[fid] = {ALIAS: alias, **specs}, set()


async def test_flavors_made_by_hand_change_only_when_chosen(env):
    add_manual(env, "chosen", "3060lhr-audio:2, 3060lhr:2,nic:1", **{"hw:numa_nodes": "1"})
    add_manual(env, "left", "3060lhr:1,3060lhr-audio:1")
    add_manual(env, "clean", "3060lhr:1")
    add_manual(env, "two-models", "3060lhr:1,4090:1,3060lhr-audio:2")
    add_manual(env, "other-model", "4090:1,4090-audio:1")
    specs = copy.deepcopy(env.compute.specs)
    plan = await svc.preview(object(), "3060lhr")
    assert {row["id"]: row["status"] for row in plan["manual"]} == {
        "chosen": "change",
        "left": "change",
        "clean": "done",
        "two-models": "conflict",
    }
    for refused in ({"chosen": "3060lhr:1"}, {"two-models": specs["two-models"][ALIAS]}, {"other-model": "4090:1"}):
        with pytest.raises(HTTPException, match="gpu_audio_flavors_changed"):
            await change(env, manual=refused)
    assert env.compute.specs == specs and gpu_audio.attached(env.policy["gpu_profiles"][0])

    await change(env, manual={"chosen": specs["chosen"][ALIAS]})
    assert env.compute.specs["chosen"] == {ALIAS: "3060lhr:2,nic:1", "hw:numa_nodes": "1"}
    assert all(env.compute.specs[fid] == specs[fid] for fid in ("left", "clean", "two-models", "other-model"))

    # The way back knows the exact earlier request, and only of the flavors changed here.
    plan = await svc.preview(object(), "3060lhr", attach=True)
    assert [(row["id"], row["after"]) for row in plan["manual"]] == [("chosen", specs["chosen"][ALIAS])]
    await change(env, attach=True, manual={"chosen": plan["manual"][0]["before"]})
    assert env.compute.specs == specs


async def test_the_earlier_request_is_recorded_before_a_manual_flavor_changes(env, monkeypatch):
    add_manual(env, "chosen", "3060lhr:1,3060lhr-audio:1")

    async def failed(*args):
        raise HTTPException(503, "flavor_automation_storage_unavailable")

    monkeypatch.setattr(svc, "_add_record", failed)
    with pytest.raises(HTTPException, match="storage"):
        await change(env, manual={"chosen": "3060lhr:1,3060lhr-audio:1"})
    assert env.compute.specs["chosen"][ALIAS] == "3060lhr:1,3060lhr-audio:1" and not writes(env)


# --- consumers ------------------------------------------------------------------


def digest(value):
    evidence = {
        key: value[key]
        for key in ("name", "resource_class", "resource_requirements", "extra_specs", "alias_resource_classes")
    }
    return hashlib.sha256(json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


async def test_reservations_and_quota_requests_keep_their_profile(env):
    stored = digest(profile())  # What releases before this change saved with a reservation.
    await change(env)
    current = env.policy["gpu_profiles"][0]
    assert gpu_reservations._profile_fingerprint(current) == stored
    capabilities = await policies.capabilities()
    assert gpu_quota_requests._profile(capabilities, GPU, name="3060lhr", fingerprint=stored)[1] == stored
    dedicated = copy.deepcopy(current)
    dedicated["extra_specs"]["hw:cpu_policy"] = "dedicated"
    assert gpu_reservations._profile_fingerprint(dedicated) != stored


@pytest.mark.parametrize("migrated", [False, True])
@pytest.mark.parametrize("request_", ["3060lhr:2,3060lhr-audio:2", "3060lhr:2"])
async def test_both_requests_count_as_the_same_gpus_in_a_mixed_policy(env, migrated, request_):
    if migrated:
        await change(env)
    capabilities = await policies.capabilities()
    specs = {**env.compute.specs[next(iter(requests(env, "3060lhr")))], ALIAS: request_}
    projection = await compute_pools.approved_gpu_projection(specs, capabilities)
    assert projection["gpu_count"] == 2 and [row["name"] for row in projection["gpu_primary_aliases"]] == ["3060lhr"]
    # Servers that keep the audio function hold this class in Placement; an unknown class makes pool usage unreadable.
    assert compute_pools._resource_kinds(capabilities)[AUDIO] == "companion"
    catalog = flavor_capacity._ApprovedAliasCatalog(env.policy["gpu_profiles"])
    assert sorted(flavor_capacity._parse_pci_aliases(request_, catalog)) == sorted(
        [GPU] * 2 + [AUDIO] * 2 * ("audio" in request_)
    )
    with pytest.raises(compute_pools.ComputePoolUnavailable):
        await compute_pools.approved_gpu_projection({**specs, ALIAS: "3060lhr:2,3060lhr-audio:1"}, capabilities)


@pytest.mark.parametrize("migrated", ["3060lhr", "4090"])
async def test_two_models_that_share_one_audio_alias_are_changed_separately(env, migrated):
    """Two models can have the same audio function ID, so Nova has a single alias for both."""
    env.policy["gpu_profiles"] = [
        json.loads(json.dumps(item).replace(f"{item['name']}-audio", "shared-audio"))
        for item in env.policy["gpu_profiles"]
    ]
    for fid, specs in env.compute.specs.items():
        if "audio" in specs.get(ALIAS, ""):
            env.compute.specs[fid][ALIAS] = (
                specs[ALIAS].replace("3060lhr-audio", "shared-audio").replace("4090-audio", "shared-audio")
            )
    other = ({"3060lhr", "4090"} - {migrated}).pop()
    untouched = requests(env, other)
    result = await change(env, migrated)
    assert {row["status"] for row in result["managed"]} == {"done"}
    assert not any("audio" in request for request in requests(env, migrated).values())
    assert requests(env, other) == untouched and all("shared-audio" in request for request in untouched.values())
    capabilities = await policies.capabilities()
    assert compute_pools._resource_kinds(capabilities)[AUDIO] == "companion"
    for alias in (f"{migrated}:1", f"{migrated}:1,shared-audio:1", f"{other}:1,shared-audio:1"):
        specs = {**env.compute.specs[next(iter(requests(env, alias.partition(":")[0])))], ALIAS: alias}
        assert (await compute_pools.approved_gpu_projection(specs, capabilities))["gpu_count"] == 1


# --- saving the policy ------------------------------------------------------------


def second():
    value = profile("4090", OTHER)
    return value


async def put(client, revision, *profiles):
    return await client.put(f"{URL}/policy", json={"revision": revision, "gpu_profiles": list(profiles)})


def plain(value):
    result = gpu_audio.detach(value)
    return {key: item for key, item in result.items() if key != "detached_audio"}


async def test_a_partly_migrated_policy_can_be_saved(admin_client, policy_environment):  # noqa: F811
    await policies._save({"revision": 1, "hosts": [], "gpu_profiles": [profile(), second()]}, expected_revision=0)
    renamed = {**second(), "display_name": "Renamed"}
    response = await put(admin_client, 1, plain(profile()), renamed)
    assert response.status_code == 200, response.text
    saved = response.json()["gpu_profiles"]
    assert saved == [gpu_audio.detach(profile()), renamed]
    assert gpu_audio.with_audio(saved[0]) == profile()

    # An editor that does not know the record cannot lose it, and cannot forge one.
    forged = {
        **plain(profile()),
        "enabled": False,
        "detached_audio": {"alias": "3060lhr:1,x:1", "alias_resource_classes": {"x": AUDIO}},
    }
    response = await put(admin_client, 2, forged, renamed)
    assert response.status_code == 200
    assert response.json()["gpu_profiles"][0] == {**gpu_audio.detach(profile()), "enabled": False}


async def test_new_audio_functions_are_still_refused(admin_client, policy_environment):  # noqa: F811
    saved = [gpu_audio.detach(profile()), second()]
    await policies._save({"revision": 1, "hosts": [], "gpu_profiles": saved}, expected_revision=0)
    more = second()
    more["extra_specs"][ALIAS] = "4090:1,4090-audio:2"
    more["resource_requirements"][AUDIO] = 2
    renamed = {**second(), "name": "4090-new"}
    for profiles in ([profile(), second()], [plain(profile()), more], [plain(profile()), renamed]):
        response = await put(admin_client, 1, *profiles)
        assert response.status_code == 422, response.text
        assert response.json()["detail"] == "flavor_automation_audio_companion_rejected"
    assert (await policies.load_policy())["gpu_profiles"] == saved


async def test_a_record_that_does_not_belong_to_the_profile_is_malformed(policy_environment):  # noqa: F811
    broken = gpu_audio.detach(profile())
    broken["detached_audio"]["alias"] = "another:1,3060lhr-audio:1"
    with pytest.raises(HTTPException, match="policy_unavailable"):
        await policies._save({"revision": 1, "hosts": [], "gpu_profiles": [broken]}, expected_revision=0)


@pytest.mark.parametrize("method", ["get", "post"])
async def test_routes_need_a_system_administrator(non_admin_client, method):
    body = {"json": {"revision": 0}} if method == "post" else {}
    response = await getattr(non_admin_client, method)(f"{URL}/profiles/3060lhr/audio", **body)
    assert response.status_code == 403


async def test_routes_pass_the_request_on(admin_client, monkeypatch):
    preview, apply = AsyncMock(return_value={}), AsyncMock(return_value={})
    monkeypatch.setattr(svc, "preview", preview)
    monkeypatch.setattr(svc, "apply", apply)
    assert (await admin_client.get(f"{URL}/profiles/rtx-3060/audio?attach=true")).status_code == 200
    assert preview.await_args.args[1:] == ("rtx-3060",) and preview.await_args.kwargs == {"attach": True}
    body = {"revision": 328, "flavors": {"f": "a:1,a-audio:1"}}
    assert (await admin_client.post(f"{URL}/profiles/rtx-3060/audio", json=body)).status_code == 200
    sent = apply.await_args.kwargs
    assert (sent["revision"], sent["attach"], sent["manual"]) == (328, False, body["flavors"])
    assert (await admin_client.post(f"{URL}/profiles/rtx-3060/audio", json={"flavors": {}})).status_code == 422
