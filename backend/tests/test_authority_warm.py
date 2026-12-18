"""The authority prefetch only moves reads earlier within one request: same reads, same results, same errors."""

import threading
import time
from collections import Counter
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app.services import authority_warm, domain_scope, keystone
from app.services.native_operation import NativeOperation
from app.utils import request_phases
from tests.test_domain_projects import domain_native as domain_native
from tests.test_domain_projects import grant, row


def ordered_authority(operation):
    """What the ordered per-request authentication reads, in its own order (it does not prove the manager)."""
    context = domain_scope.domain_context("creator", "tenant-a", operation=operation, prove_manager=False)
    return context, keystone._is_system_admin("creator", operation=operation)


@pytest.fixture
def native(domain_native, monkeypatch):
    monkeypatch.setattr(keystone, "_get_admin_ks_client", Mock(return_value=domain_native))
    return domain_native


def test_warm_then_ordered_makes_exactly_the_reads_the_ordered_pass_alone_makes(native):
    with NativeOperation() as plain:
        expected = ordered_authority(plain)
    expected_reads = Counter(native.read_calls)
    native.read_calls.clear()

    with NativeOperation() as operation:
        authority_warm.warm_authority(operation, "creator", "tenant-a")
        warmed_reads = Counter(native.read_calls)
        native.read_calls.clear()
        result = ordered_authority(operation)

    assert result == expected
    assert warmed_reads, "the warm step read nothing"
    # Nothing is read twice, nothing the ordered pass would not read is read, and what the warm step
    # left over is exactly what the ordered pass still has to read.
    assert max(warmed_reads.values()) == 1
    assert not warmed_reads - expected_reads
    assert warmed_reads + Counter(native.read_calls) == expected_reads


def group_managed_default(native):
    """A plain member of tenant-a whose Default project is managed through a group of two users."""
    native.group_rows["external"] = row(id="external", name="external", domain_id="home", description="")
    native.members["external"] = {"creator", "second"}
    native.raw = [
        grant("manager", group="external", project="default-a"),
        grant("project_reader", user="ordinary", project="default-a"),
    ]


def ordered_member(operation):
    """What the manager proof (``principal_is_domain_manager``) reads: the full domain context."""
    context = domain_scope.domain_context("ordinary", "tenant-a", operation=operation)
    return context, keystone._is_system_admin("ordinary", operation=operation)


def test_warm_also_reads_the_groups_and_manager_users_behind_the_default_project(native):
    group_managed_default(native)
    with NativeOperation() as plain:
        expected = ordered_member(plain)
    expected_reads = Counter(native.read_calls)
    native.read_calls.clear()

    with NativeOperation() as operation:
        authority_warm.warm_authority(operation, "ordinary", "tenant-a", manager=True)
        warmed_reads = Counter(native.read_calls)
        native.read_calls.clear()
        result = ordered_member(operation)

    assert result == expected
    assert result[0]["is_domain_manager"] is False
    assert max(warmed_reads.values()) == 1
    # The group, its members and both manager users were read before the ordered pass, which finds all
    # of them and makes no native call of its own.
    assert native.read_calls == []
    assert warmed_reads == expected_reads
    assert {("group", "external"), ("user", "creator"), ("user", "second")} <= set(warmed_reads)


def test_the_group_read_and_the_manager_user_reads_overlap(native, monkeypatch):
    group_managed_default(native)
    spans, lock = {}, threading.Lock()

    def timed(kind, original):
        def read(object_id):
            started = time.monotonic()
            time.sleep(0.1)
            try:
                return original(object_id)
            finally:
                with lock:
                    spans[(kind, object_id)] = (started, time.monotonic())

        return read

    monkeypatch.setattr(native.groups, "get", timed("group", native.groups.get))
    monkeypatch.setattr(native.users, "get", timed("user", native.users.get))

    with NativeOperation() as operation:
        authority_warm.warm_authority(operation, "ordinary", "tenant-a", manager=True)

    # The manager users are read only by the manager proof's own stage: that read starts while the group
    # is still being read instead of after it.
    (group_start, group_end), (user_start, user_end) = spans[("group", "external")], spans[("user", "creator")]
    assert user_start < group_end and group_start < user_end


def test_warm_reads_overlap_instead_of_following_each_other(native, monkeypatch):
    lock, gauge, names = threading.Lock(), {"now": 0, "max": 0}, set()

    def slow(original):
        def read(*args, **kwargs):
            with lock:
                gauge["now"] += 1
                gauge["max"] = max(gauge["max"], gauge["now"])
                names.add(threading.current_thread().name)
            try:
                time.sleep(0.05)
                return original(*args, **kwargs)
            finally:
                with lock:
                    gauge["now"] -= 1

        return read

    # Reads only the first stage makes: the user, the groups lists and the domain's project list.
    monkeypatch.setattr(native.users, "get", slow(native.users.get))
    monkeypatch.setattr(native.groups, "list", slow(native.groups.list))
    monkeypatch.setattr(native.projects, "list", slow(native.projects.list))

    with NativeOperation() as operation:
        authority_warm.warm_authority(operation, "creator", "tenant-a")

    assert gauge["max"] >= 2
    assert all(name.startswith("afterglow-fanout") for name in names)


def test_a_failed_warm_read_is_not_stored_and_the_ordered_pass_reports_the_same_error(native, monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("keystone unavailable")

    monkeypatch.setattr(native.role_assignments, "list", broken)
    with NativeOperation() as plain, pytest.raises(HTTPException) as direct:
        ordered_authority(plain)

    with NativeOperation() as operation:
        authority_warm.warm_authority(operation, "creator", "tenant-a")  # swallows every failure
        with pytest.raises(HTTPException) as after_warm:
            ordered_authority(operation)

    assert (after_warm.value.status_code, after_warm.value.detail) == (direct.value.status_code, direct.value.detail)


def test_warm_never_shares_reads_across_operations(native):
    with NativeOperation() as first:
        authority_warm.warm_authority(first, "creator", "tenant-a")
    native.read_calls.clear()

    with NativeOperation() as second:
        ordered_authority(second)

    assert native.read_calls, "a new operation must read the directory itself"


def test_warm_ignores_blank_identifiers_and_a_saturated_process(native, monkeypatch):
    with NativeOperation() as operation:
        authority_warm.warm_authority(operation, "", "tenant-a")
        authority_warm.warm_authority(operation, "creator", "")
        monkeypatch.setattr(authority_warm, "_slots", threading.BoundedSemaphore(1))
        assert authority_warm._slots.acquire(blocking=False)  # every warm slot is taken
        authority_warm.warm_authority(operation, "creator", "tenant-a")
    assert native.read_calls == []


def test_a_busy_worker_skips_the_prefetch_and_the_count_always_unwinds():
    assert authority_warm.enabled()
    with authority_warm.in_flight():
        with authority_warm.in_flight():
            assert authority_warm.enabled()  # two in flight: still quiet enough
            with authority_warm.in_flight():
                assert not authority_warm.enabled()
    assert authority_warm.enabled()
    with pytest.raises(RuntimeError):
        with authority_warm.in_flight():
            raise RuntimeError("boom")
    assert authority_warm._in_flight == 0


@pytest.mark.asyncio
async def test_native_operation_splits_executor_wait_from_execution_in_the_request_phases():
    token = request_phases.begin()
    try:
        async with NativeOperation() as operation:
            await operation.run(lambda: None)
            await operation.run(threading.Event().wait, 0.05)
        phases = request_phases.snapshot()
    finally:
        request_phases.reset(token)

    assert phases["native_exec"] >= 45
    assert 0 <= phases["native_wait"] < 1000
