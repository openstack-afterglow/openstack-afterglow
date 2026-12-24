"""Administrator subnet editing: PATCH /api/v1/admin/subnets/{subnet_id}."""

from unittest.mock import AsyncMock

import pytest
from openstack.exceptions import HttpException

URL = "/api/v1/admin/subnets/sub-1"


@pytest.fixture(autouse=True)
def recorded(monkeypatch):
    from app.api.identity import admin

    record = AsyncMock()
    monkeypatch.setattr(admin, "rec", record)
    monkeypatch.setattr(admin.vpn_reserved_ranges, "platform_reserved_networks", AsyncMock(return_value=[]))
    return record


@pytest.mark.asyncio
async def test_sends_only_requested_fields_with_the_expected_revision(admin_client, mock_conn, recorded):
    body = {
        "gateway_ip": None,
        "enable_dhcp": False,
        "allocation_pools": [{"start": "10.0.0.20", "end": "10.0.0.90"}],
        "dns_nameservers": [],
        "expected_revision": 7,
    }
    resp = await admin_client.patch(URL, json=body)
    assert resp.status_code == 204
    mock_conn.network.update_subnet.assert_called_once_with(
        "sub-1",
        if_revision=7,
        gateway_ip=None,
        is_dhcp_enabled=False,
        allocation_pools=[{"start": "10.0.0.20", "end": "10.0.0.90"}],
        dns_nameservers=[],
    )
    assert recorded.await_args.kwargs["extra"] == {
        "fields": ["allocation_pools", "dns_nameservers", "enable_dhcp", "gateway_ip"]
    }


@pytest.mark.asyncio
async def test_non_admin_cannot_update(non_admin_client, mock_conn):
    assert (await non_admin_client.patch(URL, json={"name": "x"})).status_code == 403
    mock_conn.network.update_subnet.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        {},
        {"expected_revision": 1},
        {"name": None},
        {"cidr": "10.0.0.0/24"},
        {"gateway_ip": "not-an-ip"},
        {"allocation_pools": [{"start": "10.0.0.2"}]},
        {"dns_nameservers": ["dns.example"]},
    ],
)
async def test_invalid_requests_never_reach_neutron(admin_client, mock_conn, body):
    assert (await admin_client.patch(URL, json=body)).status_code == 422
    mock_conn.network.update_subnet.assert_not_called()


@pytest.mark.asyncio
async def test_reserved_vpn_gateway_is_refused(admin_client, mock_conn, monkeypatch):
    import ipaddress

    from app.api.identity import admin

    reserved = AsyncMock(return_value=[ipaddress.ip_network("10.8.0.0/24")])
    monkeypatch.setattr(admin.vpn_reserved_ranges, "platform_reserved_networks", reserved)
    resp = await admin_client.patch(URL, json={"gateway_ip": "10.8.0.1"})
    assert resp.status_code == 422
    assert "vpn_reserved_cidr" in resp.text
    mock_conn.network.update_subnet.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "status", "text"),
    [
        (HttpException("x", http_status=409, details="Gateway ip in use by port p-1"), 409, "in use by port p-1"),
        (HttpException("x", http_status=400, details="Pool spans beyond the subnet"), 400, "spans beyond"),
        (HttpException("x", http_status=412), 409, "subnet_revision_conflict"),
        (HttpException("x", http_status=404), 404, ""),
        (HttpException("internal-host", http_status=503), 502, "subnet_update_outcome_unknown"),
        (RuntimeError("internal-host"), 502, "subnet_update_outcome_unknown"),
    ],
)
async def test_provider_errors(admin_client, mock_conn, recorded, error, status, text):
    mock_conn.network.update_subnet.side_effect = error
    resp = await admin_client.patch(URL, json={"name": "renamed"})
    assert resp.status_code == status
    assert text in resp.text
    assert "internal-host" not in resp.text
    assert recorded.await_args.kwargs["status"] == "failed"
