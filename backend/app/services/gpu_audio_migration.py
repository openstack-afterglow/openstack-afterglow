"""Remove the audio function from one GPU model's profile and flavors, or put it back.

Flavors are edited in place. Nova copies a flavor into each server, so running servers are not changed, and an
unshelve or a rebuild uses that copy as well. Only new servers and resizes to an edited flavor get the new
request. IDs, names, access lists and quotas stay as they are.

There is no progress record. The saved policy says what is wanted and Nova says what is done, so asking again
continues after a lost response or a crash. Only the earlier request of flavors that Afterglow does not manage has
to be written down, before it is changed, because nothing else knows it.
"""

from __future__ import annotations

import copy
import logging

from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError

from app.models.db import RuntimeSetting
from app.models.flavor_automation import alias_counts
from app.services import flavor_automation_policy as policies
from app.services import gpu_audio, gpu_inventory, gpu_quota, identity_roles, managed_flavors
from app.services.work_dispatcher import run_sync

_logger = logging.getLogger(__name__)
# {flavor ID: {"profile", "name", "with_audio", "without_audio"}} of edited flavors without the managed marker.
KEY = "compute.gpu_audio_flavors"


async def _saved_requests(session, *, lock=False):
    row = await session.get(RuntimeSetting, KEY, with_for_update=lock)
    value = row.value_json if row else {}
    fields = {"profile", "name", "with_audio", "without_audio"}
    if not isinstance(value, dict) or any(
        not isinstance(item, dict) or set(item) != fields or any(not isinstance(text, str) for text in item.values())
        for item in value.values()
    ):
        raise HTTPException(503, "gpu_audio_record_unavailable")
    return row, copy.deepcopy(value)


async def _load_record():
    try:
        async with policies._factory()() as session:
            return (await _saved_requests(session))[1]
    except SQLAlchemyError:
        raise HTTPException(503, "flavor_automation_storage_unavailable") from None


async def _add_record(user_id, items):
    try:
        async with policies._factory()() as session, session.begin():
            row, value = await _saved_requests(session, lock=True)
            if row is None:
                row = RuntimeSetting(setting_key=KEY)
                session.add(row)
            row.value_json, row.updated_by_user_id = value | items, user_id
    except SQLAlchemyError:
        raise HTTPException(503, "flavor_automation_storage_unavailable") from None


def _profile(policy, name):
    profile = next((item for item in policy["gpu_profiles"] if item["name"] == name), None)
    if profile is None:
        raise HTTPException(404, "gpu_audio_profile_not_found")
    return profile


def _wanted(profile, attach):
    return gpu_audio.with_audio(profile) if attach else gpu_audio.detach(profile)


def _counts(request):
    try:
        # Nova ignores spaces around an entry; a flavor made by hand may have them.
        return alias_counts({gpu_audio.ALIAS_SPEC: gpu_audio.without(request, ())}) if request else {}
    except ValueError:
        return None


def _is_model(alias, profile, approved):
    if alias in approved:
        return approved[alias] == profile["resource_class"]
    # A flavor made by hand may use another Nova alias for the same device.
    normalized = gpu_quota.normalize_gpu_alias(alias)
    return bool(normalized) and profile["resource_class"] in gpu_inventory.gpu_alias_resource_classes(normalized)


def _managed_row(row, request, profile, wanted, claim):
    """An owned flavor of this profile, found by its marker, its claim and its exact PCI request."""
    counts = _counts(request)
    gpu = next(name for name, rc in profile["alias_resource_classes"].items() if rc == profile["resource_class"])
    if not counts or gpu not in counts:
        return None
    # A profile requests its GPU once, so the count is the number of GPUs.
    after = gpu_audio.scaled(wanted["extra_specs"][gpu_audio.ALIAS_SPEC], counts[gpu])
    known = counts in [_counts(gpu_audio.scaled(item, counts[gpu])) for item in gpu_audio.alias_requests(profile)]
    owned = claim and row.get("description") == f"afterglow:{managed_flavors.OWNER}:{claim}"
    if not known or not owned or _counts(after) is None:
        return {"before": request, "after": request, "status": "conflict"}
    return {"before": request, "after": after, "status": "done" if counts == _counts(after) else "change"}


def _manual_row(fid, request, profile, record, attach, approved):
    saved = record.get(fid)
    if attach:
        if not saved or saved["profile"] != profile["name"]:
            return None
        status = {saved["without_audio"]: "change", saved["with_audio"]: "done"}.get(request, "conflict")
        return {"before": request or "", "after": saved["with_audio"], "status": status}
    counts = _counts(request)
    if counts is None:
        if not any(_is_model(entry.strip().rpartition(":")[0], profile, approved) for entry in request.split(",")):
            return None
        return {"before": request, "after": request, "status": "conflict"}
    if not any(_is_model(name, profile, approved) for name in counts):
        return None
    audio = {name for name in counts if gpu_audio.is_audio(name) or name in gpu_audio.known(profile)}
    if not audio:
        return {"before": request, "after": request, "status": "done"}
    # Two GPU models in one flavor: whose audio function each alias is cannot be told.
    others = [name for name in counts if name not in audio and not _is_model(name, profile, approved)]
    if any(gpu_inventory.is_gpu_flavor(extra_specs={gpu_audio.ALIAS_SPEC: f"{name}:1"}) for name in others):
        return {"before": request, "after": request, "status": "conflict"}
    return {"before": request, "after": gpu_audio.without(request, audio), "status": "change"}


async def _plan(conn, policy, name, attach):
    profile = _profile(policy, name)
    wanted = _wanted(profile, attach)
    approved = {alias: rc for item in policy["gpu_profiles"] for alias, rc in item["alias_resource_classes"].items()}
    record = await _load_record()
    state = await managed_flavors._load()
    compute = managed_flavors._compute(conn)
    managed, manual = [], []
    for row in await run_sync(managed_flavors._native_flavors, compute):
        specs = row.get("extra_specs")
        if not isinstance(specs, dict):
            specs = await run_sync(managed_flavors._specs, compute, row)
        request = specs.get(gpu_audio.ALIAS_SPEC)
        if specs.get(managed_flavors.MARKER) == managed_flavors.OWNER:
            item = _managed_row(row, request, profile, wanted, managed_flavors._claim_token(state, row["id"]))
            target = managed
        elif request or row["id"] in record:
            item, target = _manual_row(row["id"], request, profile, record, attach, approved), manual
        else:
            continue
        if item is not None:
            target.append({"id": row["id"], "name": row["name"], "vcpus": row["vcpus"], "ram": row["ram"], **item})
    for rows in (managed, manual):
        rows.sort(key=lambda item: (item["name"], item["id"]))
    return {
        "profile": name,
        "display_name": profile["display_name"],
        "revision": policy["revision"],
        "attach": attach,
        "audio": "attached" if gpu_audio.attached(profile) else "detached" if profile.get("detached_audio") else "none",
        "request": {
            "before": profile["extra_specs"].get(gpu_audio.ALIAS_SPEC, ""),
            "after": wanted["extra_specs"].get(gpu_audio.ALIAS_SPEC, ""),
        },
        "policy_change": wanted != profile,
        "managed": managed,
        "manual": manual,
    }


async def preview(conn, name, *, attach=False):
    """What ``apply`` would change. Reads only."""
    return await _plan(conn, await policies.load_policy(), name, attach)


async def _edit(compute, lease, item):
    """One flavor, one key: Nova replaces the value in one step. True when Nova has the wanted value afterwards."""
    fid, after = item["id"], item["after"]

    async def current():
        return (await run_sync(managed_flavors._specs, compute, {"id": fid})).get(gpu_audio.ALIAS_SPEC)

    await lease.assert_owned()
    found = await current()
    if found != item["before"]:
        return found == after
    try:
        await run_sync(compute.create_flavor_extra_specs, fid, {gpu_audio.ALIAS_SPEC: after})
    except HTTPException:
        raise
    except Exception:
        # The response may be lost although the change was made. What Nova has now decides.
        _logger.warning("GPU audio flavor edit has no confirmed response (flavor=%s)", fid, exc_info=True)
    return await current() == after


@identity_roles._complete_mutation
async def apply(conn, name, *, revision, attach, manual, admin):
    """Save the policy, then edit its managed flavors and the selected others (``{flavor ID: request shown}``)."""
    async with identity_roles._graph_lock(conn) as lease:
        await policies._authorize(admin)
        policy = await policies.load_policy()
        policies._revision(policy, revision)
        plan = await _plan(conn, policy, name, attach)
        rows = {item["id"]: item for item in plan["manual"]}
        if any(
            fid not in rows
            or rows[fid]["status"] == "conflict"
            or shown not in (rows[fid]["before"], rows[fid]["after"])
            for fid, shown in manual.items()
        ):
            raise HTTPException(409, "gpu_audio_flavors_changed")
        chosen = [rows[fid] for fid in manual if rows[fid]["status"] == "change"]
        if plan["policy_change"]:
            # The policy first: from here on both requests count as this GPU model, and a crash is continued.
            changed = copy.deepcopy(policy)
            changed["gpu_profiles"] = [
                _wanted(item, attach) if item["name"] == name else item for item in changed["gpu_profiles"]
            ]
            changed["revision"] = revision + 1
            await lease.assert_owned()
            await policies._save(changed, expected_revision=revision, user_id=admin["user_id"])
        if chosen and not attach:
            await _add_record(
                admin["user_id"],
                {
                    item["id"]: {
                        "profile": name,
                        "name": item["name"],
                        "with_audio": item["before"],
                        "without_audio": item["after"],
                    }
                    for item in chosen
                },
            )
        await policies._authorize(admin)
        compute = managed_flavors._compute(conn)
        failed = []
        try:
            for item in [*(row for row in plan["managed"] if row["status"] == "change"), *chosen]:
                if not await _edit(compute, lease, item):
                    failed.append(item["id"])
        except HTTPException:
            raise
        except Exception:
            _logger.warning("GPU audio flavor edits stopped (profile=%s)", name, exc_info=True)
            raise HTTPException(503, "gpu_audio_incomplete") from None
        finally:
            from app.services.cache import invalidate

            await invalidate("afterglow:nova:*:flavors")
        result = await _plan(conn, await policies.load_policy(), name, attach)
        return {**result, "failed": failed}
