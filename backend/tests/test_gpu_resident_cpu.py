import json
from unittest.mock import AsyncMock

import pytest

from app.models.db import GpuResidentInstance
from app.services import gpu_resident_cpu as cpu
from tests.test_gpu_resident import NOW, _seed_resident, store  # noqa: F401


def payload(**facts):
    return json.dumps({"lscpu": [{"field": key + ":", "data": value} for key, value in facts.items()]}).encode()


@pytest.mark.parametrize("model", [None, "QEMU Virtual CPU version 2.5+", "Common KVM processor"])
def test_generic_cpu_label_is_unknown(model):
    assert cpu.parse(payload(**{"Model name": model, "CPU(s)": "16"})) == {"model": None, "cores": None}


@pytest.mark.parametrize("management", ["managed", "external"])
async def test_cpu_probe_reads_guest_topology_and_preserves_registration(store, monkeypatch, management):  # noqa: F811
    row = await _seed_resident(store, management=management, ssh_host_key="pinned")
    output = payload(**{"Model name": "AMD EPYC 9654", "Socket(s)": "2", "Core(s) per socket": "8", "CPU(s)": "32"})
    run = AsyncMock(return_value=(0, output))
    monkeypatch.setattr(cpu.gpu_resident_ssh, "run_output", run)
    await cpu.observe(row, NOW)
    async with store() as session:
        latest = await session.get(GpuResidentInstance, row.resident_id)
        assert cpu.dto(latest) == {"model": "AMD EPYC 9654", "cores": 16}
        assert latest.instance_request["name"] == row.instance_request["name"]
    await cpu.observe(latest, NOW)
    run.assert_awaited_once_with(row, row.floating_ip, "LC_ALL=C lscpu -J", stdin="", limit=16384)
