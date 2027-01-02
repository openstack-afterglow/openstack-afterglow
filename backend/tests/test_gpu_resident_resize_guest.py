"""What a resident resize asks of the guest and of the compute host before it deletes the server."""

import shlex
import subprocess
from collections import Counter
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services import gpu_resident_resize_guest as guest
from app.services import gpu_resident_resize_native as native
from app.services import gpu_resident_ssh
from tests.gpu_resident_resize_cloud import BIGGER, CURRENT, OLD, PROJECT

HOST, GPU_HOST = str(uuid4()), str(uuid4())
KEY = "ssh-ed25519 AAAA"


def _same_host(monkeypatch, *, vcpu_used=56, state="eligible", owner=PROJECT, moved=False, gpus=1):
    shape = SimpleNamespace(cpu_class="VCPU", expected=lambda: Counter({"CUSTOM_H100": 1}))
    demands = {
        item.id: SimpleNamespace(shape=shape, numa_unverified=False, cpu=item.vcpus, ram=item.ram)
        for item in (CURRENT, BIGGER)
    }
    allocation = {
        "project_id": owner,
        "allocations": {
            HOST: {"resources": {"VCPU": 8, "MEMORY_MB": 65536}},
            GPU_HOST: {"resources": {"CUSTOM_H100": 1}},
        },
    }

    def inventory(total):
        bounds = {"total": total, "reserved": 0, "min_unit": 1, "max_unit": total, "step_size": 1}
        return {**bounds, "allocation_ratio": 1.0}

    inventories = {
        HOST: {"VCPU": inventory(64), "MEMORY_MB": inventory(524288)},
        GPU_HOST: {"CUSTOM_H100": inventory(gpus)},
    }
    usages = {HOST: {"VCPU": vcpu_used, "MEMORY_MB": 65536}, GPU_HOST: {"CUSTOM_H100": 1}}
    reads = []

    def placement(path, params, deadline):
        reads.append(path)
        _, kind, identifier, *detail = path.split("/")
        if kind == "allocations":
            return {**allocation, "moved": True} if moved and len(reads) > 1 else allocation
        if detail == ["inventories"]:
            return {"resource_provider_generation": 1, "inventories": inventories[identifier]}
        if detail == ["usages"]:
            return {"resource_provider_generation": 1, "usages": usages[identifier]}
        return {"root_provider_uuid": HOST}

    capacity = native.capacity
    hosts = {HOST: SimpleNamespace(state=state)}
    facts = SimpleNamespace(classify=lambda **_: hosts)
    client = SimpleNamespace(placement=placement)
    monkeypatch.setattr(capacity, "_operator_session", lambda: SimpleNamespace(client=client))
    monkeypatch.setattr(capacity, "_parse_all", lambda flavors, profiles: (demands, False))
    monkeypatch.setattr(capacity._HostFacts, "fetch", classmethod(lambda *_: facts))
    monkeypatch.setattr(capacity, "_admits", lambda host, demand: host.state)
    resident = SimpleNamespace(project_id=PROJECT)
    return native.same_host_capacity(resident, OLD, CURRENT, BIGGER, {"gpu_profiles": []}, "nova")


@pytest.mark.parametrize(
    "changes,fits",
    [
        ({}, True),  # 56 used - 8 returned + 16 wanted = 64
        ({"vcpu_used": 57}, False),
        ({"state": "ineligible"}, False),
        ({"owner": "foreign"}, False),
        ({"moved": True}, False),
        ({"gpus": 0}, False),
    ],
)
def test_same_host_capacity_credits_only_what_the_old_server_returns(monkeypatch, changes, fits):
    assert _same_host(monkeypatch, **changes) is fits


@pytest.fixture
def root(tmp_path):
    for path in ("etc/ssh", "etc/cloud", "run/systemd/system", "proc", "usr/lib/systemd/system-generators"):
        (tmp_path / path).mkdir(parents=True)
    (tmp_path / "etc/ssh/ssh_host_ed25519_key").write_text("private")
    (tmp_path / "etc/ssh/ssh_host_ed25519_key.pub").write_text(f"{KEY} root@host\n")
    (tmp_path / "etc/fstab").write_text("# cloud-init wrote this\nUUID=1 / ext4 defaults 0 1\n")
    (tmp_path / "proc/cmdline").write_text("root=UUID=1 ro quiet\n")
    generator = tmp_path / "usr/lib/systemd/system-generators/cloud-init-generator"
    generator.write_text('DISABLE_FILE="/etc/cloud/cloud-init.disabled"\n')
    return tmp_path


def _prepare(root, key=KEY):
    """Run the real script; only GNU options that macOS lacks are replaced."""
    tools = root / "tools"
    tools.mkdir(exist_ok=True)
    for name, body in {
        "stat": 'exec python3 -c "import os, sys; print(os.stat(sys.argv[1]).st_dev)" "$3"',
        "mv": 'exec /bin/mv -f "$3" "$4"',
        "sync": "exit 0",
    }.items():
        (tools / name).write_text(f"#!/bin/sh\n{body}\n")
        (tools / name).chmod(0o755)
    script = guest.PREPARE.replace("export PATH=", f"export PATH={shlex.quote(str(tools))}:/usr/local/bin:", 1)
    return subprocess.run(
        ["bash", "-c", script, "bash", key],
        env={"AFTERGLOW_TEST_ROOT": str(root), "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )


def test_guest_keeps_its_identity_by_not_running_cloud_init_again(root):
    for _ in range(2):  # Repeating the step after a crash is safe.
        result = _prepare(root)
        assert result.returncode == 0, result.stderr
    assert (root / "etc/cloud/cloud-init.disabled").exists()
    assert "ssh_deletekeys: false" in (root / "etc/cloud/cloud.cfg.d/99-afterglow-resident-resize.cfg").read_text()


@pytest.mark.parametrize(
    "fault,code", [("key", 71), ("private", 71), ("enabled", 73), ("cmdline", 73), ("old", 73), ("fstab", 74)]
)
def test_guest_that_would_lose_its_identity_is_refused_unchanged(root, fault, code):
    if fault == "private":
        (root / "etc/ssh/ssh_host_ed25519_key").write_text("")
    elif fault == "enabled":
        (root / "etc/cloud/cloud-init.enabled").touch()
    elif fault == "cmdline":
        (root / "proc/cmdline").write_text("root=1 cloud-init=enabled\n")
    elif fault == "old":
        (root / "usr/lib/systemd/system-generators/cloud-init-generator").write_text("exit 0\n")
    elif fault == "fstab":
        (root / "etc/fstab").write_text("/dev/vdb /mnt auto x-systemd.requires=cloud-init.service 0 2\n")
    result = _prepare(root, "ssh-ed25519 OTHER" if fault == "key" else KEY)
    assert result.returncode == code, result.stderr
    assert not (root / "etc/cloud/cloud-init.disabled").exists()


async def test_guest_commands_use_the_pinned_management_connection(monkeypatch):
    calls = []

    async def run(resident, address, command):
        calls.append((address, command))
        return 0

    monkeypatch.setattr(gpu_resident_ssh, "run_status", run)
    resident = SimpleNamespace(floating_ip="203.0.113.7", ssh_host_key=KEY)
    assert await guest.prepare(resident) == await guest.verify(resident, ["/mnt/a b"]) == 0
    assert all(address == "203.0.113.7" and command.startswith("sudo -n /bin/bash -c") for address, command in calls)
    assert calls[1][1].endswith("bash '/mnt/a b'")


def _gpu(alias, **specs):
    return CURRENT.model_copy(update={"extra_specs": {"pci_passthrough:alias": alias, **specs}})


@pytest.mark.parametrize(
    "left,right,same",
    [
        ("h100:1,h100-audio:1", "h100:1", True),
        ("h100:1,h100-audio:1", "h100-audio:1,h100:1", True),
        ("h100:1", "h100:1,h100-audio:1", False),  # The change never adds an audio function.
        ("h100:2,h100-audio:2", "h100:2,h100-audio:1", False),
        ("h100:1,h100-audio:1", "h100:2", False),
        ("h100:1,h100-audio:1", "a100:1", False),
        ("h100:1,h100-audio:1,nic:1", "h100:1", False),
        ("h100:1,h100-audio:1", "h100:1,nic:1", False),
    ],
)
def test_only_the_audio_function_may_be_missing_in_the_new_size(left, right, same):
    assert native.same_gpu(_gpu(left), _gpu(right)) is same
    assert not native.same_gpu(_gpu(left), _gpu(right, **{"trait:CUSTOM_X": "required"}))


@pytest.mark.parametrize("target,same", [("RTX-3090ti:1", True), ("RTX-3090ti:2", False), ("RTX-4090:1", False)])
def test_own_host_capacity_accepts_a_target_without_audio(target, same):
    old = _gpu("RTX-3090ti:1,GA102-audio:1")
    new = _gpu(target).model_copy(update={"id": "new"})
    demands, _ = native.capacity._parse_all([old, new])
    assert native._same_devices(old, new, demands[old.id].shape, demands["new"].shape) is same


def test_the_current_flavor_may_have_lost_only_its_audio_function():
    def current(embedded, catalog):
        snapshot = {"vcpus": 8, "ram": 65536, "disk": 40, "extra_specs": embedded.extra_specs}
        info = SimpleNamespace(flavor_id="", flavor_name=CURRENT.name, _flavor_snapshot=snapshot)
        return native.current_flavor(info, [catalog])

    held = _gpu("h100:1,h100-audio:1")
    found = current(held, _gpu("h100:1"))
    # The ID leads back to the edited flavor; the request is what the server holds in Placement.
    assert (found.id, found.extra_specs) == (CURRENT.id, held.extra_specs)
    for changed in (_gpu("h100:2"), _gpu("a100:1"), _gpu("h100:1", **{"hw:cpu_policy": "dedicated"})):
        with pytest.raises(native.Unsafe, match="old_flavor_changed"):
            current(held, changed)
