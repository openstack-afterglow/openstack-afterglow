"""The decisions of the fence, the guard and the Ceph calls, without a cluster."""

import json
import struct
from subprocess import CompletedProcess

import pytest

from app.config import Settings
from app.services import gpu_shared_volume_fence as fence
from app.services import gpu_shared_volume_guard as guard
from app.services.ceph_rbd import RbdClient

GEN = "00000000000000aa"
VOLUME = "3f0c7a51-9d5e-4b0a-8c67-5a1d2e3f4a5b"
ONE, TWO = "172.30.2.5:0/4156852890", "172.30.2.5:0/180917237"


def report(age, own=1.0, read=1.0, held=False):
    return fence.Report(True, True, held, read, {1: ("01" * 8, own), 2: (GEN, age)})


def test_only_a_member_that_reads_the_disk_can_prove_that_another_one_stopped():
    assert fence.stalled(2, GEN, None, [report(720)])
    assert not fence.stalled(2, GEN, None, [report(719)])
    assert not fence.stalled(2, GEN, None, [report(5000, read=61)])  # Its own storage is away.
    assert not fence.stalled(2, "00000000000000bb", None, [report(5000)])  # An older heartbeat of the same number.
    assert not fence.stalled(2, GEN, None, [])
    well = fence.Report(True, True, False, 1.0, {2: (GEN, 5.0)})
    assert not fence.stalled(2, GEN, well, [report(5000)])
    waiting = fence.Report(True, True, True, 1.0, {2: (GEN, 5000.0)})  # Its own guard holds it.
    assert not fence.stalled(2, GEN, waiting, [report(5000)])
    assert not fence.stalled(2, GEN, fence.Report(False), [report(5000)])


def test_a_client_is_identified_only_when_it_is_the_single_unknown_one():
    assert fence.identify({ONE, TWO}, {ONE}) == TWO
    assert fence.identify({ONE}, {ONE}) is None
    assert fence.identify({ONE, TWO}, set()) is None


@pytest.mark.parametrize(
    "text",
    [
        b"",
        b"[]",
        b'{"mounted": true}',
        b'{"mounted": true, "now": 1, "guard": {"read": 5, "held": false, "slots": {}}}',
        b'{"mounted": true, "now": 9, "guard": {"read": 5, "held": 0, "slots": {}}}',
        b'{"mounted": true, "now": 9, "guard": {"read": 5, "held": false, "slots": {"0": ["00000000000000aa", 1]}}}',
        b'{"mounted": true, "now": 9, "guard": {"read": 5, "held": false, "slots": {"1": ["zz", 1]}}}',
        b'{"mounted": true, "now": 9, "guard": {"read": 5, "held": false, "slots": {"1": ["00000000000000aa", NaN]}}}',
    ],
)
def test_a_strange_report_is_a_member_without_a_guard(text):
    assert fence.parse_report(text) == fence.Report(mounted=True)


def test_the_report_of_the_guard_is_understood():
    watch = guard.Watch(1, 1500)
    watch.read({1: (5, "01" * 8), 2: (9, GEN)}, 100.0)
    watch.read({1: (6, "01" * 8), 2: (9, GEN)}, 105.0)
    text = json.dumps({"mounted": True, "now": 107.0, "guard": watch.state(False)}).encode()
    result = fence.parse_report(text)
    assert result.sees and result.well(1) and result.slot(2) == (GEN, 5.0) and result.read_age == 2.0
    assert fence.parse_report(b'{"mounted": false}') == fence.Report(mounted=False)


def test_the_guard_holds_until_the_silent_heartbeat_is_confirmed_or_moves():
    watch, now = guard.Watch(1, 1500), 0.0
    watch.read({2: (9, GEN)}, now)
    for _ in range(299):
        watch.read({2: (9, GEN)}, now := now + 5)
    assert not watch.threatened(set())
    watch.read({2: (9, GEN)}, now := now + 5)
    assert watch.threatened(set()) and watch.threatened({f"2:{'0' * 16}", f"3:{GEN}"})
    assert not watch.threatened({f"2:{GEN}"}) and not watch.threatened({"2:*"}) and watch.threatened({"1:*"})
    watch.read({2: (10, GEN)}, now + 5)
    assert not watch.threatened(set())


def test_time_without_its_own_storage_counts_for_nobody_and_a_crash_loses_no_time():
    watch = guard.Watch(1, 1500)
    watch.read({2: (9, GEN)}, 0.0)
    watch.read({2: (9, GEN)}, 4000.0)  # One read that took more than an hour; the kernel counts it once as well.
    assert watch.known[2][2] == 15
    again = guard.Watch(1, 1500)
    again.restore({"read": 4000.0, "slots": {"2": [GEN, 1400.0]}}, 4110.0)
    again.read({2: (9, GEN)}, 4111.0)
    assert again.threatened(set())


def test_the_guard_reads_the_blocks_of_the_kernel():
    size, raw = 4096, bytearray(4096 * 255)
    struct.pack_into("<QB3xIQ", raw, 2 * size, 0x61A2, 2, 0xDEAD, 0xAA)
    struct.pack_into("<QB3xIQ", raw, 3 * size, 0x61A2, 3, 0xDEAD, 0)  # Left in an orderly way.
    assert guard.slots(raw, size) == {2: (0x61A2, GEN)}


class Ceph:
    def __init__(self, **answers):
        self.answers, self.commands = answers, []

    def __call__(self, argv, timeout):
        command = " ".join(argv[7:])
        self.commands.append(command)
        for key, answer in self.answers.items():
            if key in command.replace(" ", "_"):
                return CompletedProcess(argv, *answer)
        return CompletedProcess(argv, 0, b"", b"")


def fencing(**answers):
    ceph = Ceph(info=(0, b'{"id": "10226b8b4567", "size": 1, "order": 22}', b""), **answers)
    client = RbdClient(conf_path="/c", keyring_path="/k", client_name="client.f", timeout_seconds=5, runner=ceph)
    return fence.Fence(client, "volumes"), ceph


def watchers(*addresses):
    return (0, "".join(f"watcher={item} client.4146 cookie=1280\n" for item in addresses).encode(), b"")


def test_the_clients_of_a_volume_come_from_the_watchers_of_its_image():
    found, ceph = fencing(listwatchers=watchers(ONE, TWO, "[fd00::5]:0/7"))
    assert found.clients(VOLUME) == {ONE, TWO, "[fd00::5]:0/7"}
    assert ceph.commands == [
        f"info volumes/volume-{VOLUME} --format json",
        "-p volumes listwatchers rbd_header.10226b8b4567",
    ]


@pytest.mark.parametrize("answer", [(1, b"", b"denied"), (0, b"something else\n", b"")])
def test_an_unclear_answer_is_not_an_empty_list(answer):
    with pytest.raises(fence.FenceError):
        fencing(listwatchers=answer)[0].clients(VOLUME)


def test_a_client_counts_as_blocked_only_when_ceph_lists_it_and_it_is_gone():
    listed = (0, f"{ONE} 2027-12-30T00:25:01.811040+0000\n".encode(), b"listed 1 entries")
    assert fencing(blocklist_ls=listed, listwatchers=watchers(TWO))[0].blocked(VOLUME, ONE)
    assert not fencing(blocklist_ls=listed, listwatchers=watchers(ONE))[0].blocked(VOLUME, ONE)
    assert not fencing(blocklist_ls=listed, listwatchers=watchers(ONE))[0].blocked(VOLUME, TWO)
    with pytest.raises(fence.FenceError):
        fencing(blocklist_ls=(1, b"", b"timeout"))[0].blocked(VOLUME, ONE)


@pytest.mark.parametrize("address", ["172.30.2.5:0/0", "172.30.2.5", "172.30.2.0/24", "172.30.2.5:0/1 --x", ""])
def test_a_whole_host_is_never_blocked(address):
    found, ceph = fencing()
    with pytest.raises(fence.FenceError):
        found.block(address)
    assert not ceph.commands


def test_the_account_needs_both_settings():
    values = dict(ceph_fence_keyring_path="/etc/ceph/f", ceph_fence_pool="volumes")
    assert fence.available(Settings(**values))
    assert not fence.available(Settings(ceph_fence_keyring_path="", ceph_fence_pool=""))
    with pytest.raises(ValueError, match="fence_pool"):
        Settings(ceph_fence_keyring_path="/etc/ceph/f", ceph_fence_pool="")


def test_the_guard_reads_only_well_formed_confirmations(tmp_path):
    text = fence.confirmed_text([(2, GEN)], [7, 3])
    assert text == f"2:{GEN},3:*,7:*" and fence.confirmed_text([]) == "-"
    path = tmp_path / "confirmed"
    assert guard.confirmations(path) == set()
    path.write_text(text + ",*:*,9:zz")
    assert guard.confirmations(path) == {f"2:{GEN}", "3:*", "7:*"}
