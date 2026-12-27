import pytest
from sqlalchemy import Integer, MetaData, select

from app.models.activity import ActivityLog
from app.models.db import GpuResidentInstance
from tests.test_gpu_resident import _api, _call, _seed_resident, store  # noqa: F401


@pytest.mark.parametrize("management", ["managed", "linked", "external"])
async def test_rename_manager_in_domain_only(store, monkeypatch, management):  # noqa: F811
    own = await _seed_resident(store, management=management)
    foreign = await _seed_resident(store, domain_id="other")
    taken = await _seed_resident(store, name="taken")
    async with store() as session, session.begin():
        table = ActivityLog.__table__.to_metadata(MetaData())
        table.c.id.type = Integer()
        await session.run_sync(lambda sync: table.create(sync.connection()))

    def url(row):
        return f"/api/v1/gpu-reservations/resident-instances/{row.resident_id}/display-name"

    body = {"name": "new-label"}
    assert (await _call(_api(monkeypatch, manager=False), "PUT", url(own), json=body)).status_code == 403
    manager = _api(monkeypatch, manager=True)
    assert (await _call(manager, "PUT", url(foreign), json=body)).status_code == 404
    assert (await _call(manager, "PUT", url(own), json={"name": "x" * 64})).status_code == 422
    assert (await _call(manager, "PUT", url(own), json={"name": taken.name})).status_code == 409
    response = await _call(manager, "PUT", url(own), json=body)
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "new-label"
    assert (await _call(manager, "PUT", url(own), json=body)).status_code == 200
    async with store() as session:
        row = await session.get(GpuResidentInstance, own.resident_id)
        assert row.name == "new-label" and row.instance_request == own.instance_request
        event = (await session.scalars(select(ActivityLog))).one()
        assert event.action == "gpu.resident_rename" and event.extra == {"previous_name": own.name}
