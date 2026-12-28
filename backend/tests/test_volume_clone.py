"""Cloning a project volume through the real endpoint; only provider I/O and side effects are faked."""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from openstack.block_storage.v3.volume import Volume
from openstack.exceptions import HttpException

from app.config import get_settings
from app.services import cinder

PROJECT = "test-project-123"
URL = "/api/v1/volumes/source/clone"


def _volume(**changes):
    fields = {"id": "source", "project_id": PROJECT, "name": "data", "size": 50, "status": "available"}
    return Volume(**{**fields, "attachments": [], "volume_type": "ceph", **changes})


@pytest.fixture(autouse=True)
def effects(mock_conn):
    quota = {"volumes": {"limit": 10, "in_use": 9}, "gigabytes": {"limit": 200, "in_use": 100}}
    mock_conn.block_storage.get_volume.return_value = _volume()
    mock_conn.block_storage.create_volume.return_value = _volume(id="copy", name="copy", status="creating")
    with (
        patch("app.api.storage.volumes.rec", new_callable=AsyncMock) as record,
        patch("app.api.storage.volumes.invalidate", new_callable=AsyncMock) as invalidate,
        patch("app.api.storage.volumes.assert_not_borrowed", new_callable=AsyncMock) as borrowed,
        patch("app.services.cinder.get_volume_quota", return_value=quota),
    ):
        yield {"record": record, "invalidate": invalidate, "borrowed": borrowed, "quota": quota}


@pytest.mark.asyncio
async def test_clone_returns_while_cinder_copies(client, mock_conn, effects):
    response = await client.post(URL, json={"name": " copy "})
    assert response.status_code == 202
    assert (response.json()["id"], response.json()["status"]) == ("copy", "creating")
    mock_conn.block_storage.create_volume.assert_called_once_with(name="copy", size=50, source_volid="source")
    mock_conn.block_storage.wait_for_status.assert_not_called()
    effects["invalidate"].assert_awaited_once()
    assert effects["record"].await_args.kwargs["status"] == "success"


@pytest.mark.asyncio
async def test_a_volume_in_use_needs_an_explicit_decision(client, mock_conn):
    mock_conn.block_storage.get_volume.return_value = _volume(status="in-use")
    refused = await client.post(URL, json={"name": "copy"})
    assert (refused.status_code, refused.json()["detail"]) == (409, "volume_clone_in_use")
    mock_conn.block_storage.create_volume.assert_not_called()
    assert (await client.post(URL, json={"name": "copy", "allow_in_use": True, "size_gb": 60})).status_code == 202


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["creating", "error", "deleting", "extending", "awaiting-transfer", "maintenance"])
async def test_other_states_are_refused(client, mock_conn, status):
    mock_conn.block_storage.get_volume.return_value = _volume(status=status)
    response = await client.post(URL, json={"name": "copy", "allow_in_use": True})
    assert (response.status_code, response.json()["detail"]) == (409, "volume_clone_state")
    mock_conn.block_storage.create_volume.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["volumes", "gigabytes"])
async def test_quota_is_checked_first_and_cinders_answer_counts(client, mock_conn, effects, key):
    before = effects["quota"][key]
    effects["quota"][key] = {"limit": 10, "in_use": 10}
    assert (await client.post(URL, json={"name": "copy"})).json()["detail"] == "volume_clone_quota"
    mock_conn.block_storage.create_volume.assert_not_called()
    effects["quota"][key] = before
    mock_conn.block_storage.create_volume.side_effect = HttpException("type quota", http_status=413)
    assert (await client.post(URL, json={"name": "copy"})).json()["detail"] == "volume_clone_quota"


@pytest.mark.asyncio
async def test_smaller_size_unknown_quota_and_unknown_result(client, mock_conn):
    small = await client.post(URL, json={"name": "copy", "size_gb": 49})
    assert (small.status_code, small.json()["detail"]) == (422, "volume_clone_size")
    with patch("app.services.cinder.get_volume_quota", side_effect=ValueError("private")):
        response = await client.post(URL, json={"name": "copy"})
        assert (response.status_code, response.json()["detail"]) == (503, "volume_clone_quota_unavailable")
    mock_conn.block_storage.create_volume.side_effect = HttpException("private", http_status=504)
    response = await client.post(URL, json={"name": "copy"})
    assert (response.status_code, response.json()["detail"]) == (502, "volume_clone_unconfirmed")


@pytest.mark.asyncio
async def test_foreign_and_borrowed_sources_are_refused(client, mock_conn, effects):
    effects["borrowed"].side_effect = HTTPException(409, "busy")
    assert (await client.post(URL, json={"name": "copy"})).status_code == 409
    effects["borrowed"].side_effect = None
    mock_conn.block_storage.get_volume.return_value = _volume(project_id="foreign")
    assert (await client.post(URL, json={"name": "copy"})).status_code in (403, 404)
    for bad in ({"name": " "}, {}, {"name": "copy", "size_gb": 0}):
        assert (await client.post(URL, json=bad)).status_code == 422
    mock_conn.block_storage.create_volume.assert_not_called()


@pytest.mark.asyncio
async def test_list_says_whether_several_instances_may_attach(client, mock_conn):
    mock_conn.block_storage.volumes.return_value = [
        _volume(id="many", multiattach=True),
        _volume(id="one", multiattach=False),
        _volume(id="unknown"),
    ]
    rows = {row["id"]: row["multiattach"] for row in (await client.get("/api/v1/volumes")).json()}
    assert rows == {"many": True, "one": False, "unknown": None}


@pytest.mark.asyncio
async def test_new_multiattach_volumes_are_refused_while_shared_volumes_are_off(client, mock_conn):
    response = await client.post("/api/v1/volumes", json={"name": "a", "size_gb": 1, "multiattach": True})
    assert (response.status_code, response.json()["detail"]) == (409, "volume_multiattach_disabled")
    mock_conn.block_storage.get_volume.return_value = _volume(multiattach=True)
    response = await client.post(URL, json={"name": "copy"})
    assert (response.status_code, response.json()["detail"]) == (409, "volume_clone_multiattach_disabled")
    mock_conn.block_storage.create_volume.assert_not_called()


@pytest.mark.asyncio
async def test_multiattach_create_uses_the_configured_type(client, mock_conn, monkeypatch):
    monkeypatch.setattr(get_settings(), "gpu_resident_shared_volumes_enabled", True)
    mock_conn.block_storage.wait_for_status.return_value = _volume(multiattach=True)
    assert (await client.post("/api/v1/volumes", json={"name": "a", "size_gb": 1})).status_code == 201
    assert "volume_type" not in mock_conn.block_storage.create_volume.call_args.kwargs
    body = {"name": "a", "size_gb": 1, "multiattach": True}
    assert (await client.post("/api/v1/volumes", json=body)).json()["multiattach"] is True
    assert mock_conn.block_storage.create_volume.call_args.kwargs["volume_type"] == "multiattach"
    mock_conn.block_storage.create_volume.side_effect = HttpException("no type", http_status=404)
    response = await client.post("/api/v1/volumes", json=body)
    assert (response.status_code, response.json()["detail"]) == (409, "volume_multiattach_type_unavailable")


def test_unlimited_quota_is_never_exceeded():
    free = {"limit": -1, "in_use": 99}
    assert not cinder.exceeds_quota({"volumes": free, "gigabytes": free}, 10_000)
