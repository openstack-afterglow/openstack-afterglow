"""A permission Nova refuses must reach the person as 403, not as an internal server error."""

import pytest
from openstack.exceptions import ConflictException, HttpException

from app.api.compute.instances import _action_failure


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (HttpException("Policy doesn't allow os_compute_api:servers:stop", http_status=403), 403),
        (HttpException("internal-host", http_status=503), 500),
        (RuntimeError("internal-host"), 500),
    ],
)
def test_action_failure_classification(error, status):
    failure = _action_failure(error)
    assert failure.status_code == status
    assert "os_compute_api" not in failure.detail and "internal-host" not in failure.detail


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "status"),
    [(HttpException("denied", http_status=403), 403), (ConflictException("busy", http_status=409), 409)],
)
async def test_stop_reports_the_native_refusal(client, mock_conn, monkeypatch, error, status):
    from types import SimpleNamespace

    from app.api.compute import instances

    def refuse(conn, instance_id):
        raise error

    monkeypatch.setattr(instances.nova, "get_server", lambda conn, instance_id: SimpleNamespace(id=instance_id))
    monkeypatch.setattr(instances, "assert_instance_owner", lambda *args, **kwargs: None)
    monkeypatch.setattr(instances.nova, "stop_server", refuse)
    resp = await client.post("/api/v1/instances/vm-1/stop")
    assert resp.status_code == status
    if status == 403:
        assert "권한" in resp.json()["detail"]
