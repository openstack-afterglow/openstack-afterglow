from pathlib import Path

import pytest

from app.services import gpu_external_guest as guest
from app.services import gpu_external_usage

FIXTURES = Path(__file__).parent / "fixtures" / "gb10-assumed"


def test_gb10_inventory_has_one_pool_and_a_normalized_architecture():
    facts = guest.parse_inspection(
        b"external 1\narchitecture aarch64\nmemory_kib 125829120\nsource nvidia-smi\ngpu_spec "
        + (FIXTURES / "inventory.csv").read_bytes()
    )
    assert facts["gpus"] == [{"model": "NVIDIA GB10", "count": 1}]
    assert facts["architecture"] == "arm64"
    assert facts["cpu_model"] == "NVIDIA Grace (GB10)"
    assert facts["memory_kind"] == "unified"
    assert facts["system_memory_bytes"] == 120 * 1024**3
    assert facts["dedicated_vram_bytes"] is None


@pytest.mark.parametrize(
    ("rows", "total"),
    [
        (b"gpu_spec A, 1024\ngpu_spec B, 2048\n", 3 * 1024**3),
        (b"gpu_spec A, [N/A]\n", None),
        (b"gpu_spec A, 1024\ngpu_spec A, 0\n", None),
        (b"gpu A\n", None),
    ],
)
def test_only_complete_dedicated_capacity_is_published(rows, total):
    facts = guest.parse_inspection(b"external 1\narchitecture x86_64\ncpu_model Example Xeon\n" + rows)
    assert facts["architecture"] == "amd64"
    assert facts["cpu_model"] == "Example Xeon"
    assert facts["memory_kind"] == ("dedicated" if total else None)
    assert facts["dedicated_vram_bytes"] == total
    assert facts["system_memory_bytes"] is None


def test_gb10_telemetry_keeps_readings_and_does_not_publish_per_gpu_memory():
    raw = (FIXTURES / "usage.csv").read_bytes()
    for sample in (raw, raw.replace(b"42, [N/A], [N/A]", b"42, 42, 128000")):
        usage = guest.parse_usage(b"memory 125829120 94371840\ngpu " + sample)
        # No process line: the pool is known, how the GPU and the CPU share it is not.
        assert usage["gauges"] == {"memory": 25, "memory_total": 125829120 * 1024}
        gpu = usage["gpus"][0]
        assert {name: value for name, value in gpu.items() if value is not None} == {
            "gpu_util": 42,
            "gpu_power": 36.25,
            "gpu_temp": 59,
            "gpu_clock": 1485,
        }
        assert all(gpu[name] is None for name in guest.GPU_MEMORY_METRICS)
        assert gpu_external_usage._mean([[5, [0, 25], [[0, 42, None]]]], 0)[2][0][:3] == [0, 42, None]
