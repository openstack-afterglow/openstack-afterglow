from types import SimpleNamespace
from unittest.mock import Mock

import pytest


def _port(port_id: str, network_id: str, project_id: str):
    return SimpleNamespace(
        id=port_id,
        name=port_id,
        status="ACTIVE",
        mac_address="fa:16:3e:11:22:33",
        fixed_ips=[],
        network_id=network_id,
        device_owner="compute:nova",
        device_id="server",
        project_id=project_id,
    )


@pytest.mark.asyncio
async def test_project_port_filter_preserves_neutron_project_scope():
    from app.api.network.networks import list_ports

    conn = SimpleNamespace(
        _afterglow_project_id="caller",
        network=SimpleNamespace(ports=Mock(return_value=[_port("wanted", "net", "caller")])),
    )

    assert [row["id"] for row in await list_ports(network_id="net", conn=conn)] == ["wanted"]
    conn.network.ports.assert_called_once_with(network_id="net", project_id="caller")


@pytest.mark.asyncio
async def test_admin_filter_keeps_domain_filter_and_paginates_only_matching_ports():
    from app.api.identity.admin import list_all_ports

    conn = SimpleNamespace(
        network=SimpleNamespace(
            ports=Mock(
                return_value=[
                    _port("out", "net", "unrelated"),
                    _port("wrong-net", "other", "p"),
                    _port("in", "net", "p"),
                ]
            )
        )
    )
    scope = SimpleNamespace(includes=lambda port: port.project_id == "p")

    response = await list_all_ports(
        conn=conn, limit=1, marker=None, project_id=None, domain_id="d", network_id="net", scope=scope
    )

    assert [row["id"] for row in response["items"]] == ["in"]
    conn.network.ports.assert_called_once_with(network_id="net")
