"""A resource that cannot be read is not a resource that is gone.

The operation cards take a 404 as the end of a deletion. An outage of the provider must therefore
answer 503 on the reads that the cards use.
"""

from unittest.mock import patch

import pytest
from openstack.exceptions import HttpException, NotFoundException

READS = [
    ("/api/v1/volume-snapshots/x", "app.api.storage.volume_snapshots.cinder.get_snapshot"),
    ("/api/v1/volumes/backups/x", "app.api.storage.volume_backups.cinder.get_backup"),
    ("/api/v1/share-snapshots/x", "app.api.storage.share_snapshots.manila.get_share_snapshot"),
    ("/api/v1/clusters/x", "app.api.container.clusters.magnum.get_cluster"),
    ("/api/v1/secret-orders/x", "app.api.secrets.orders.bsvc.get_order"),
]
OWNED = [
    ("/api/v1/volume-snapshots/x", "block_storage", "get_snapshot"),
    ("/api/v1/volumes/backups/x", "block_storage", "get_backup"),
    ("/api/v1/loadbalancers/x", "load_balancer", "get_load_balancer"),
]


def _outage() -> HttpException:
    return HttpException("https://provider.internal:8776 is down", http_status=503)


@pytest.mark.asyncio
@pytest.mark.parametrize(("path", "read"), READS)
async def test_an_outage_is_not_an_absence(client, path, read):
    with patch(read, side_effect=_outage()):
        response = await client.get(path, params={"refresh": "true"})
    assert response.status_code == 503
    assert "provider.internal" not in response.text


@pytest.mark.asyncio
@pytest.mark.parametrize(("path", "read"), READS)
async def test_an_absence_is_still_a_404(client, path, read):
    with patch(read, side_effect=NotFoundException("gone", http_status=404)):
        response = await client.get(path, params={"refresh": "true"})
    assert response.status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize(("path", "service", "read"), OWNED)
async def test_the_owner_check_keeps_the_difference(client, mock_conn, path, service, read):
    getattr(getattr(mock_conn, service), read).side_effect = _outage()
    assert (await client.get(path)).status_code == 503
    getattr(getattr(mock_conn, service), read).side_effect = NotFoundException("gone", http_status=404)
    assert (await client.get(path)).status_code == 404
