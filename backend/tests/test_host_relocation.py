from app.services.host_relocation import plan_relocation


def _host(name="compute-a", *, cpu=8, ram=8192, disk=100, gpu=None):
    return {
        "host": name,
        "healthy": True,
        "enabled": True,
        "vcpu_free": cpu,
        "memory_free_mb": ram,
        "disk_free_gb": disk,
        "gpu_free": gpu or {},
    }


def _instance(server_id, *, status="ACTIVE", cpu=1, ram=1024, disk=0, gpu=None, unsupported=None):
    return {
        "id": server_id,
        "status": status,
        "vcpus": cpu,
        "memory_mb": ram,
        "disk_gb": disk,
        "gpus": gpu or {},
        "unsupported": unsupported,
    }


def test_host_without_disk_inventory_is_unconstrained_by_disk():
    result = plan_relocation([_instance("a", disk=500)], [_host(disk=None)], mode="evacuate")
    assert result[0]["outcome"] == "planned"
    assert result[0]["target_host"] == "compute-a"


def test_reserves_capacity_and_skips_when_total_demand_exceeds_capacity():
    result = plan_relocation(
        [_instance("a", cpu=3), _instance("b", cpu=3), _instance("c", cpu=3)],
        [_host(cpu=6)],
        mode="evacuate",
    )
    assert [(row["id"], row["outcome"], row["reason"]) for row in result] == [
        ("a", "planned", None),
        ("b", "planned", None),
        ("c", "skipped", "insufficient_capacity"),
    ]


def test_gpu_instances_require_matching_free_gpu_and_reserve_each_device():
    result = plan_relocation(
        [_instance("a", gpu={"RTX4090": 1}), _instance("b", gpu={"RTX4090": 1})],
        [_host(gpu={"RTX4090": 1})],
        mode="evacuate",
    )
    assert result[0]["target_host"] == "compute-a"
    assert result[1]["reason"] == "gpu_unavailable"


def test_maintenance_drain_uses_live_when_possible_and_cold_for_gpu():
    result = plan_relocation(
        [_instance("gpu", gpu={"RTX4090": 1}), _instance("cpu")],
        [{**_host(gpu={"RTX4090": 1}), "cpu_model": "Broadwell-IBRS"}],
        mode="migrate",
        source_cpu_model="Broadwell-IBRS",
    )
    by_id = {row["id"]: row for row in result}
    assert by_id["cpu"]["action"] == "live-migrate"
    assert by_id["gpu"]["action"] == "cold-migrate"


def test_ineligible_and_unhealthy_hosts_never_receive_assignments():
    result = plan_relocation(
        [_instance("a")],
        [{**_host("down"), "healthy": False}, {**_host("disabled"), "enabled": False}],
        mode="evacuate",
    )
    assert result[0]["outcome"] == "skipped"
    assert result[0]["reason"] == "insufficient_capacity"


def test_live_migration_prefers_same_cpu_model_target():
    same = {**_host("broadwell-host", cpu=4), "cpu_model": "Broadwell-IBRS"}
    other = {**_host("alderlake-host", cpu=64), "cpu_model": "Skylake-Client-noTSX-IBRS"}
    result = plan_relocation([_instance("vm")], [other, same], mode="migrate", source_cpu_model="Broadwell-IBRS")
    assert (result[0]["target_host"], result[0]["action"], result[0]["reason"]) == (
        "broadwell-host",
        "live-migrate",
        None,
    )


def test_different_or_unknown_cpu_model_falls_back_to_cold_migration():
    other = {**_host("alderlake-host"), "cpu_model": "Skylake-Client-noTSX-IBRS"}
    mismatch = plan_relocation([_instance("vm")], [other], mode="migrate", source_cpu_model="Broadwell-IBRS")
    unknown = plan_relocation([_instance("vm")], [other], mode="migrate", source_cpu_model=None)
    for result in (mismatch, unknown):
        assert (result[0]["action"], result[0]["reason"]) == ("cold-migrate", "cpu_model_mismatch")


def test_cpu_model_does_not_change_evacuation_or_stopped_guests():
    other = {**_host("alderlake-host"), "cpu_model": "Skylake-Client-noTSX-IBRS"}
    evacuated = plan_relocation([_instance("vm")], [other], mode="evacuate", source_cpu_model="Broadwell-IBRS")
    stopped = plan_relocation(
        [_instance("vm", status="SHUTOFF")], [other], mode="migrate", source_cpu_model="Broadwell-IBRS"
    )
    assert (evacuated[0]["action"], evacuated[0]["reason"]) == ("evacuate", None)
    assert (stopped[0]["action"], stopped[0]["reason"]) == ("cold-migrate", None)
