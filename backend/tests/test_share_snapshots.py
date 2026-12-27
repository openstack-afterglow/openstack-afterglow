"""storage/share_snapshots.py 엔드포인트 단위 테스트."""

from unittest.mock import AsyncMock, patch

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app

_SNAPSHOT = {
    "id": "snap-1",
    "name": "snap1",
    "status": "available",
    "share_id": "s-1",
    "size": 10,
    "description": None,
    "created_at": None,
}


def _manila_error(status: int) -> httpx.HTTPStatusError:
    """What the Manila client raises for an error answer."""
    request = httpx.Request("GET", "http://manila.test/v2/snapshots/x")
    return httpx.HTTPStatusError("manila", request=request, response=httpx.Response(status, request=request))


@pytest.mark.asyncio
async def test_list_share_snapshots_unauthenticated():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.get("/api/v1/share-snapshots")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_list_share_snapshots_success(client):
    with patch("app.api.storage.share_snapshots.cached_call", new=AsyncMock(return_value=[])):
        resp = await client.get("/api/v1/share-snapshots")
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_create_share_snapshot_unauthenticated():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.post("/api/v1/share-snapshots", json={"share_id": "s-1", "name": "snap1"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_create_share_snapshot_success(client):
    with (
        patch("app.api.storage.share_snapshots.asyncio") as mock_asyncio,
        patch("app.api.storage.share_snapshots.invalidate", new=AsyncMock()),
    ):
        mock_asyncio.to_thread = AsyncMock(return_value=_SNAPSHOT)
        resp = await client.post("/api/v1/share-snapshots", json={"share_id": "s-1", "name": "snap1"})
    assert resp.status_code == 201
    assert resp.json()["id"] == "snap-1"


@pytest.mark.asyncio
async def test_get_share_snapshot_unauthenticated():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.get("/api/v1/share-snapshots/snap-1")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_get_share_snapshot_success(client):
    with patch("app.api.storage.share_snapshots.asyncio") as mock_asyncio:
        mock_asyncio.to_thread = AsyncMock(return_value=_SNAPSHOT)
        resp = await client.get("/api/v1/share-snapshots/snap-1")
    assert resp.status_code == 200
    assert resp.json()["id"] == "snap-1"


@pytest.mark.asyncio
async def test_get_share_snapshot_not_found(client):
    with patch("app.api.storage.share_snapshots.asyncio") as mock_asyncio:
        mock_asyncio.to_thread = AsyncMock(side_effect=_manila_error(404))
        resp = await client.get("/api/v1/share-snapshots/nonexistent")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_get_share_snapshot_outage_is_not_an_absence(client):
    with patch("app.api.storage.share_snapshots.asyncio") as mock_asyncio:
        mock_asyncio.to_thread = AsyncMock(side_effect=_manila_error(502))
        resp = await client.get("/api/v1/share-snapshots/snap-1")
    assert resp.status_code == 503


@pytest.mark.asyncio
async def test_revert_to_snapshot_unauthenticated():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.post("/api/v1/share-snapshots/snap-1/revert", json={"share_id": "s-1"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_revert_to_snapshot_success(client):
    with (
        patch("app.api.storage.share_snapshots.asyncio") as mock_asyncio,
        patch("app.api.storage.share_snapshots.invalidate", new=AsyncMock()),
    ):
        mock_asyncio.to_thread = AsyncMock(return_value=None)
        resp = await client.post("/api/v1/share-snapshots/snap-1/revert", json={"share_id": "s-1"})
    assert resp.status_code == 204


@pytest.mark.asyncio
async def test_revert_to_snapshot_failure(client):
    with (
        patch("app.api.storage.share_snapshots.asyncio") as mock_asyncio,
        patch("app.api.storage.share_snapshots.invalidate", new=AsyncMock()),
    ):
        mock_asyncio.to_thread = AsyncMock(side_effect=Exception("share not available"))
        resp = await client.post("/api/v1/share-snapshots/snap-1/revert", json={"share_id": "s-1"})
    assert resp.status_code == 500


@pytest.mark.asyncio
async def test_delete_share_snapshot_unauthenticated():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.delete("/api/v1/share-snapshots/snap-1")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_delete_share_snapshot_success(client):
    with (
        patch("app.api.storage.share_snapshots.asyncio") as mock_asyncio,
        patch("app.api.storage.share_snapshots.invalidate", new=AsyncMock()),
    ):
        mock_asyncio.to_thread = AsyncMock(return_value=None)
        resp = await client.delete("/api/v1/share-snapshots/snap-1")
    assert resp.status_code == 204
