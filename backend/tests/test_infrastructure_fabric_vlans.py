"""Switch port VLAN evidence: Q-BRIDGE-MIB / LLDP-EXT-DOT1-MIB decoding, a real local SNMPv3
walk, and the isolated VLAN collection cycle. No value is ever inferred."""

import asyncio
import hashlib
import json
import time
from unittest.mock import AsyncMock

import fakeredis.aioredis
import pytest
from pydantic import ValidationError

from app.models.infrastructure_fabric import (
    FabricSettings,
    PortVlans,
    VlanSample,
    canonical_vlans,
    compress_vlans,
    expand_vlans,
)
from app.services import infrastructure_fabric as fabric
from tests import test_infrastructure_fabric as base
from tests.test_infrastructure_fabric import CHASSIS, acquire, native_agent, sample, settings, target


def portlist(*ports, octets=2):
    data = bytearray(octets)
    for port in ports:
        data[(port - 1) // 8] |= 0x80 >> ((port - 1) % 8)
    return bytes(data)


def vlan_values():
    """A 4-port bridge: 1 access VLAN 10, 2 access VLAN 20, 3 trunk (native 1, tagged 10,20,30),
    4 hybrid (untagged 10 and 20). Bridge port N is ifIndex 100+N; port 5 has no ifIndex row."""
    data = {
        fabric.LLDP + (3, 1, 0): 4,
        fabric.LLDP + (3, 2, 0): bytes.fromhex("001122334455"),
    }
    for port in (1, 2, 3, 4):
        data[fabric.BRIDGE_PORT_IFINDEX + (port,)] = 100 + port
    for port, pvid in ((1, 10), (2, 20), (3, 1), (4, 10), (5, 30)):
        data[fabric.Q_PVID + (port,)] = pvid
    current = {1: ((3,), (3,)), 10: ((1, 3, 4), (1, 4)), 20: ((2, 3, 4), (2, 4)), 30: ((3, 5), ())}
    for vlan, (egress, untagged) in current.items():
        data[fabric.Q_CURRENT_EGRESS + (0, vlan)] = portlist(*egress)
        data[fabric.Q_CURRENT_UNTAGGED + (0, vlan)] = portlist(*untagged)
        data[fabric.Q_STATIC_EGRESS + (vlan,)] = portlist(*egress)
        data[fabric.Q_STATIC_UNTAGGED + (vlan,)] = portlist(*untagged)
    data[fabric.Q_STATIC_NAME + (10,)] = b"servers"
    data[fabric.Q_STATIC_NAME + (20,)] = b"storage"
    data[fabric.LLDP_LOCAL_PVID + (99,)] = 10
    data[fabric.LLDP_LOCAL_PVID + (98,)] = 0  # LLDP "no port VLAN id".
    return data


def test_vlan_range_helpers_are_canonical_and_bounded():
    assert expand_vlans("100, 200-202") == [100, 200, 201, 202]
    assert compress_vlans([3, 1, 2, 10, 12, 13, 13]) == "1-3,10,12-13"
    assert canonical_vlans("5,1-3,2") == "1-3,5" and canonical_vlans(None) == ""
    for bad in ("0", "4095", "20-10"):
        with pytest.raises(ValueError):
            expand_vlans(bad)
    assert PortVlans(ifindex=1, tagged="30,10-20").tagged == "10-20,30"
    with pytest.raises(ValidationError):
        PortVlans(ifindex=1, tagged="ten")
    with pytest.raises(ValidationError):
        PortVlans(ifindex=1, pvid=4095)


def test_q_bridge_pvid_egress_and_untagged_ports_decode_per_ifindex():
    result = fabric.parse_vlan_sample(vlan_values(), FabricSettings(), 1000)
    ports = {port.ifindex: port for port in result.ports}
    assert result.membership == "current" and result.chassis_id == CHASSIS
    assert (ports[101].pvid, ports[101].untagged, ports[101].tagged) == (10, "10", "")
    assert (ports[102].pvid, ports[102].untagged, ports[102].tagged) == (20, "20", "")
    assert (ports[103].pvid, ports[103].untagged, ports[103].tagged) == (1, "1", "10,20,30")
    assert (ports[104].pvid, ports[104].untagged, ports[104].tagged) == (10, "10,20", "")
    assert result.names == {"10": "servers", "20": "storage"}
    # Bridge port 5 has no dot1dBasePortIfIndex row: it is reported, never mapped to "ifIndex 5".
    assert set(ports) == {101, 102, 103, 104} and result.errors == ["snmp_vlan_unmapped_ports"]
    # LLDP local port numbers stay LLDP numbers; PVID 0 means "none advertised".
    assert [(row.number, row.pvid) for row in result.lldp_ports] == [(99, 10)]


def test_current_membership_never_borrows_static_tagging():
    data = vlan_values()
    del data[fabric.Q_CURRENT_UNTAGGED + (0, 10)]
    ports = {port.ifindex: port for port in fabric.parse_vlan_sample(data, FabricSettings(), 1000).ports}
    assert ports[103].member == "10"
    assert ports[103].tagged == "20,30"


def test_static_tables_are_used_only_without_current_and_unknown_tagging_stays_unknown():
    data = {
        key: value
        for key, value in vlan_values().items()
        if key[: len(fabric.Q_CURRENT_EGRESS)] != fabric.Q_CURRENT_EGRESS
    }
    data = {
        key: value for key, value in data.items() if key[: len(fabric.Q_CURRENT_UNTAGGED)] != fabric.Q_CURRENT_UNTAGGED
    }
    static = fabric.parse_vlan_sample(data, FabricSettings(), 1000)
    assert static.membership == "static"
    assert {port.ifindex: port.tagged for port in static.ports}[103] == "10,20,30"
    # Without any untagged column the agent did not say tagged or untagged: neither is claimed.
    data = {
        key: value for key, value in data.items() if key[: len(fabric.Q_STATIC_UNTAGGED)] != fabric.Q_STATIC_UNTAGGED
    }
    unknown = {port.ifindex: port for port in fabric.parse_vlan_sample(data, FabricSettings(), 1000).ports}
    assert (unknown[103].untagged, unknown[103].tagged, unknown[103].member) == ("", "", "1,10,20,30")


def test_missing_mibs_vendor_vlan_indexes_and_cardinality_are_never_invented():
    empty = fabric.parse_vlan_sample({}, FabricSettings(), 1000)
    assert empty.ports == [] and empty.lldp_ports == [] and empty.errors == ["snmp_vlan_unsupported"]
    assert empty.membership is None and empty.chassis_id is None
    data = vlan_values()
    data[fabric.Q_CURRENT_EGRESS + (0, 4097)] = portlist(1)  # Vendor-internal dot1qVlanIndex.
    data[fabric.Q_PVID + (2,)] = 0
    ports = {port.ifindex: port for port in fabric.parse_vlan_sample(data, FabricSettings(), 1000).ports}
    assert ports[101].untagged == "10" and ports[102].pvid is None
    data[fabric.Q_CURRENT_EGRESS + (0, 40)] = 7  # Not a PortList.
    assert "snmp_vlan_invalid_response" in fabric.parse_vlan_sample(data, FabricSettings(), 1000).errors
    with pytest.raises(fabric.PollError, match="snmp_cardinality_exceeded"):
        fabric.parse_vlan_sample(vlan_values(), FabricSettings(max_vlans=3), 1000)
    with pytest.raises(fabric.PollError, match="snmp_cardinality_exceeded"):
        fabric.parse_vlan_sample(vlan_values(), FabricSettings(max_ports=3), 1000)
    # PVID-only agents (no membership tables) report PVIDs and no membership source.
    pvid_only = {
        key: value
        for key, value in vlan_values().items()
        if key[: len(fabric.QBRIDGE_VLAN) + 1] not in (fabric.QBRIDGE_VLAN + (2,), fabric.QBRIDGE_VLAN + (3,))
    }
    result = fabric.parse_vlan_sample(pvid_only, FabricSettings(), 1000)
    assert result.membership is None and {port.ifindex: port.pvid for port in result.ports}[103] == 1
    assert all(port.untagged == port.tagged == port.member == "" for port in result.ports)


def test_lldp_vlan_names_are_membership_without_tagging_and_dropped_when_truncated():
    data = {fabric.LLDP_LOCAL_PVID + (99,): 10}
    for vlan, name in ((10, b"servers"), (20, b"storage")):
        data[fabric.LLDP_LOCAL_VLAN_NAME + (99, vlan)] = name
    result = fabric.parse_vlan_sample(data, FabricSettings(), 1000)
    assert [(row.number, row.pvid, row.member) for row in result.lldp_ports] == [(99, 10, "10,20")]
    assert result.names == {"10": "servers", "20": "storage"} and result.errors == []
    truncated = fabric.parse_vlan_sample(data, FabricSettings(), 1000, names_truncated=True)
    assert [(row.pvid, row.member) for row in truncated.lldp_ports] == [(10, "")]
    assert truncated.errors == ["snmp_vlan_names_truncated"]


def test_default_vlan_options_keep_the_active_generation_of_an_unchanged_configuration():
    config = settings()
    payload = config.monitoring_infrastructure_fabric.model_dump(mode="json")
    for key in fabric.VLAN_SETTINGS:
        payload.pop(key)
    for row, item in zip(payload["targets"], config.monitoring_infrastructure_fabric.targets, strict=True):
        for key in ("auth_key", "priv_key"):
            row[key] = hashlib.sha256(getattr(item, key).get_secret_value().encode()).hexdigest()
    before_upgrade = "1:" + hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    assert fabric.generation(config) == before_upgrade
    assert fabric.generation(settings(collect_vlans=False)) != before_upgrade
    assert fabric.generation(settings(max_vlans=64)) != before_upgrade
    with pytest.raises(ValidationError):
        FabricSettings(vlan_poll_interval_seconds=600, vlan_freshness_seconds=300)


@pytest.mark.asyncio
async def test_native_snmpv3_vlan_walk_reads_only_vlan_columns(monkeypatch):
    counters = base.values
    monkeypatch.setattr(base, "values", lambda counter=100: {**counters(counter), **vlan_values()})
    async with native_agent() as (port, calls):
        local = target().model_copy(update={"management_ip": "127.0.0.1", "port": port})
        config = FabricSettings(timeout_seconds=0.2, retries=0, vlan_poll_budget_seconds=5)
        result = await fabric.read_snmp_vlans(local, config)
        assert abs(result.captured_at - time.time()) < 5
        ports = {row.ifindex: row for row in result.ports}
        assert ports[103].tagged == "10,20,30" and ports[103].pvid == 1 and ports[104].untagged == "10,20"
        assert result.membership == "current" and result.names["10"] == "servers"
        assert [(row.number, row.pvid) for row in result.lldp_ports] == [(99, 10)]
        assert result.chassis_id == CHASSIS and "next" in calls
        with pytest.raises(fabric.PollError, match="snmp_cardinality_exceeded"):
            await fabric.read_snmp_vlans(local, config.model_copy(update={"max_vlans": 2}))
        other = local.model_copy(update={"chassis_id": "00:11:22:33:44:99"})
        with pytest.raises(fabric.PollError, match="snmp_identity_mismatch"):
            await fabric.read_snmp_vlans(other, config)


@pytest.mark.asyncio
async def test_native_vlan_walk_bad_auth_fails_closed_without_secrets():
    async with native_agent() as (port, _):
        local = target().model_copy(
            update={"management_ip": "127.0.0.1", "port": port, "username": "unregistered-user"}
        )
        with pytest.raises(fabric.PollError) as exc:
            await fabric.read_snmp_vlans(
                local, FabricSettings(timeout_seconds=0.1, retries=0, vlan_poll_budget_seconds=2)
            )
        assert exc.value.code in {"snmp_authentication", "snmp_timeout"}
        assert "only-test" not in str(exc.value)


def vlan_sample(ts=1000):
    return fabric.parse_vlan_sample(vlan_values(), FabricSettings(), ts)


@pytest.mark.asyncio
async def test_vlan_cycle_is_separate_slow_and_isolated_per_switch():
    targets = [
        target(),
        target(id="sw-2", name="Switch Two", chassis_id="00:11:22:33:44:66", management_ip="192.0.2.11"),
    ]
    config = settings(targets=targets)
    async with fakeredis.aioredis.FakeRedis() as redis:
        keys, _ = await acquire(redis, config)
        counters = AsyncMock(return_value=sample())
        await fabric.collect_once(config, redis, "owner-a", reader=counters, now=1000)
        counter_state = await redis.get(keys[2])

        async def reader(item, _):
            if item.id == "sw-2":
                raise RuntimeError("secret=only-test-auth-key")
            return vlan_sample()

        first = await fabric.collect_vlans_once(config, redis, "owner-a", reader=reader, now=1000)
        assert first["sw-1"]["error"] is None and first["sw-1"]["sample"]["membership"] == "current"
        assert first["sw-2"] == {"sample": None, "error": "snmp_collector_error", "attempted_at": 1000}
        raw = await redis.get(fabric._vlan_key(config))
        assert b"only-test-auth-key" not in raw and b"secret=" not in raw
        assert 0 < await redis.ttl(fabric._vlan_key(config)) <= 3600
        # The counter state is another key and is byte-for-byte untouched by the VLAN cycle.
        assert await redis.get(keys[2]) == counter_state
        # Nothing is due again until the VLAN interval elapsed: no SNMP request at all.
        idle = AsyncMock(side_effect=AssertionError("VLAN tables polled before the interval"))
        assert await fabric.collect_vlans_once(config, redis, "owner-a", reader=idle, now=1200) == first
        # A later failure keeps the last real observation with its own (now old) timestamp.
        failing = AsyncMock(side_effect=fabric.PollError("snmp_timeout"))
        later = await fabric.collect_vlans_once(config, redis, "owner-a", reader=failing, now=1400)
        assert later["sw-1"]["error"] == "snmp_timeout" and later["sw-1"]["sample"]["captured_at"] == 1000
        view = await fabric.vlan_snapshot(settings=config, redis=redis, now=1400)
        assert (
            view["devices"]["switch:sw-1"]["state"] == "fresh"
            and view["devices"]["switch:sw-1"]["error"] == "snmp_timeout"
        )
        assert view["devices"]["switch:sw-2"]["state"] == "error" and view["devices"]["switch:sw-2"]["ports"] == []
        stale = await fabric.vlan_snapshot(settings=config, redis=redis, now=1000 + 901)
        assert stale["devices"]["switch:sw-1"]["state"] == "stale"


@pytest.mark.asyncio
async def test_vlan_cycle_rejects_wrong_device_stalled_reader_and_lost_lease():
    config = settings(vlan_poll_budget_seconds=1)
    async with fakeredis.aioredis.FakeRedis() as redis:
        await acquire(redis, config)
        wrong = vlan_sample().model_copy(update={"chassis_id": "00:11:22:33:44:99"})
        result = await fabric.collect_vlans_once(
            config, redis, "owner-a", reader=AsyncMock(return_value=wrong), now=1000
        )
        assert result["sw-1"] == {"sample": None, "error": "snmp_identity_mismatch", "attempted_at": 1000}

        async def stalled(*_):
            await asyncio.Event().wait()

        result = await fabric.collect_vlans_once(config, redis, "owner-a", reader=stalled, now=2000)
        assert result["sw-1"]["error"] == "snmp_timeout"
        with pytest.raises(fabric.LeaseLost):
            await fabric.collect_vlans_once(config, redis, "owner-b", reader=AsyncMock(), now=3000)
        disabled = settings(collect_vlans=False, revision=2)
        reader = AsyncMock()
        assert await fabric.collect_vlans_once(disabled, redis, "owner-a", reader=reader, now=3000) == {}
        reader.assert_not_awaited()


@pytest.mark.asyncio
async def test_vlan_snapshot_states_and_lldp_local_port_resolution():
    assert (await fabric.vlan_snapshot(settings=settings(targets=[]), redis=None, now=1000))["state"] == "unconfigured"
    assert (await fabric.vlan_snapshot(settings=settings(collect_vlans=False), redis=None, now=1000))[
        "state"
    ] == "disabled"
    config = settings()
    async with fakeredis.aioredis.FakeRedis() as redis:
        pending = await fabric.vlan_snapshot(settings=config, redis=redis, now=1000)
        assert pending["state"] == "unavailable" and pending["error"] == "snmp_configuration_pending"
        await acquire(redis, config)
        unmeasured = await fabric.vlan_snapshot(settings=config, redis=redis, now=1000)
        assert unmeasured["devices"]["switch:sw-1"]["state"] == "unmeasured"
        # Counter sample: ifIndex 7 is "Ethernet7", LLDP local port 99 names the same port.
        await fabric.collect_once(config, redis, "owner-a", reader=AsyncMock(return_value=sample()), now=1000)
        values = vlan_values() | {fabric.BRIDGE_PORT_IFINDEX + (1,): 7}
        reader = AsyncMock(return_value=fabric.parse_vlan_sample(values, FabricSettings(), 1000))
        await fabric.collect_vlans_once(config, redis, "owner-a", reader=reader, now=1000)
        view = await fabric.vlan_snapshot(settings=config, redis=redis, now=1000)
        device = view["devices"]["switch:sw-1"]
        assert view["state"] == "available" and device["state"] == "fresh" and device["membership"] == "current"
        assert device["warnings"] == ["snmp_vlan_unmapped_ports"] and device["names"]["10"] == "servers"
        rows = [row for row in device["ports"] if row["ifindex"] == 7]
        assert [(row["basis"], row["pvid"], row["untagged"], row["complete"]) for row in rows] == [
            ("q_bridge", 10, "10", True),
            ("lldp_local", 10, "", False),
        ]
        # A corrupt VLAN key is a store error, not an empty "no VLANs" answer.
        await redis.set(fabric._vlan_key(config), b"{not json")
        broken = await fabric.vlan_snapshot(settings=config, redis=redis, now=1000)
        assert broken["state"] == "unavailable" and broken["error"] == "snmp_store_unavailable"

    class Down:
        async def mget(self, *_):
            raise ConnectionError("redis://user:password@cache")

    down = await fabric.vlan_snapshot(settings=config, redis=Down(), now=1000)
    assert down["error"] == "snmp_store_unavailable" and "password" not in json.dumps(down)


@pytest.mark.asyncio
async def test_vlan_failures_never_stop_counter_cycles_and_test_readers_start_no_native_walk(caplog):
    config = settings(poll_interval_seconds=5, freshness_seconds=10, retention_seconds=20)
    polled = asyncio.Event()
    count = 0

    async def reader(*_):
        nonlocal count
        count += 1
        polled.set()
        return sample(time.time(), count)

    async def broken(*_):
        raise RuntimeError("secret=only-test-auth-key")

    async with fakeredis.aioredis.FakeRedis() as redis:
        task = asyncio.create_task(
            fabric.monitoring_loop(settings=config, redis=redis, reader=reader, vlan_reader=broken)
        )
        await asyncio.wait_for(polled.wait(), 2)
        for _ in range(50):
            if await redis.get(fabric._vlan_key(config)):
                break
            await asyncio.sleep(0.02)
        state = json.loads(await redis.get(fabric._vlan_key(config)))
        assert state["devices"]["sw-1"]["error"] == "snmp_collector_error"
        assert json.loads(await redis.get(fabric._keys(config)[2]))["devices"]["sw-1"]["error"] is None
        assert not task.done()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert "only-test-auth-key" not in caplog.text

        # An injected counter reader without a VLAN reader must not open a native SNMP session.
        polled.clear()
        await redis.flushall()
        task = asyncio.create_task(fabric.monitoring_loop(settings=config, redis=redis, reader=reader))
        await asyncio.wait_for(polled.wait(), 2)
        await asyncio.sleep(0.05)
        assert await redis.get(fabric._vlan_key(config)) is None
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


def test_vlan_sample_model_rejects_duplicates_and_bad_names():
    with pytest.raises(ValidationError):
        VlanSample(captured_at=1, ports=[PortVlans(ifindex=1), PortVlans(ifindex=1)])
    with pytest.raises(ValidationError):
        VlanSample(captured_at=1, names={"5000": "x"})
