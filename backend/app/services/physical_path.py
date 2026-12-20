"""Evidence-ranked physical path: vNIC → host virtual switch → host NIC → cable → switch port.

Admin-only projection over data Afterglow already owns:

* Neutron ports/networks (one batched read per request kind, never per port),
* Neutron L2 agent ``configurations`` (bridge mappings, tunnel address; cached briefly),
* the stored host-observer/SNMP fabric snapshot (cached briefly; GET never starts a poll),
* operator-declared cables from ``infrastructure_declared_links``,
* stored switch VLAN evidence (SNMP Q-BRIDGE-MIB / LLDP-EXT-DOT1-MIB; GET never polls), the
  802.1 VLAN TLVs hosts received over LLDP, and operator-declared port VLANs from
  ``infrastructure_declared_port_vlans``.

A cable is emitted only when LLDP evidence or an operator declaration exists. Anything
else stays an explicit ``unknown`` peer; uplink membership that cannot be proven is
labelled ``unverified`` instead of being guessed. Port VLANs follow the same rule: every
value names its source (``snmp`` / ``lldp`` / ``declared``), a port without evidence has
``vlan: null``, and a declaration never overrides a fresh measurement (it is flagged
``conflict`` instead).
"""

import asyncio
import ipaddress
import time
import uuid
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select

from app.api.common.errors import public_service_error
from app.database import get_session_factory
from app.models.infrastructure_declared_link import InfrastructureDeclaredLink
from app.models.infrastructure_declared_port_vlan import InfrastructureDeclaredPortVlan
from app.models.infrastructure_fabric import canonical_chassis, compress_vlans, expand_vlans
from app.services import infrastructure_fabric, infrastructure_topology

SNAPSHOT_TTL_SECONDS = 5.0
AGENT_TTL_SECONDS = 60.0
MAX_VNICS = 200
MAX_NETWORK_IDS = 64
OVERLAY_TYPES = {"vxlan", "geneve", "gre"}
L2_AGENT_TYPES = {"Open vSwitch agent", "OVN Controller agent", "OVN Controller Gateway agent", "Linux bridge agent"}
NETWORK_FIELDS = (
    "id",
    "name",
    "provider:network_type",
    "provider:physical_network",
    "provider:segmentation_id",
    "segments",
    "mtu",
    "router:external",
    "shared",
)

# Declared VLAN ranges longer than this stay one range row instead of thousands of VLAN rows.
WIDE_VLAN_RANGE = 256
# Fresh measurements first, then declarations, then stale measurements (see _effective_vlan).
VLAN_BASIS_RANK = {"q_bridge": 0, "lldp_local": 1, "lldp_host": 2, "operator": 3, "declared_cable": 4}

_snapshot_cache: dict[str, Any] = {"at": 0.0, "value": None}
_agent_cache: dict[str, Any] = {"at": 0.0, "value": None}
_vlan_cache: dict[str, Any] = {"at": 0.0, "value": None}
_snapshot_lock = asyncio.Lock()


def reset_caches() -> None:
    _snapshot_cache.update(at=0.0, value=None)
    _agent_cache.update(at=0.0, value=None)
    _vlan_cache.update(at=0.0, value=None)


def _get(obj, *names, default=None):
    for name in names:
        value = obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)
        if value is not None:
            return value
    return default


def _short(host: str | None) -> str:
    return (host or "").split(".", 1)[0].lower()


# --------------------------------------------------------------------------- sources


async def _topology_snapshot() -> dict:
    """Stored observer + SNMP evidence, coalesced across concurrent detail pages."""
    now = time.monotonic()
    if _snapshot_cache["value"] is not None and now - _snapshot_cache["at"] < SNAPSHOT_TTL_SECONDS:
        return _snapshot_cache["value"]
    async with _snapshot_lock:
        now = time.monotonic()
        if _snapshot_cache["value"] is not None and now - _snapshot_cache["at"] < SNAPSHOT_TTL_SECONDS:
            return _snapshot_cache["value"]
        value = await infrastructure_topology.snapshot()
        _snapshot_cache.update(at=time.monotonic(), value=value)
        return value


async def _vlan_snapshot() -> dict:
    """Stored SNMP VLAN evidence; a store failure degrades to "no SNMP evidence", never an error page."""
    now = time.monotonic()
    if _vlan_cache["value"] is not None and now - _vlan_cache["at"] < SNAPSHOT_TTL_SECONDS:
        return _vlan_cache["value"]
    try:
        value = await infrastructure_fabric.vlan_snapshot()
    except Exception:
        value = {"state": "unavailable", "error": "snmp_store_unavailable", "devices": {}}
    _vlan_cache.update(at=time.monotonic(), value=value)
    return value


def _parse_mappings(value) -> dict[str, str]:
    if isinstance(value, dict):
        return {str(k): str(v) for k, v in value.items()}
    if isinstance(value, str):  # OVN: "physnet1:br-ex,physnet2:br-vlan"
        pairs = (item.split(":", 1) for item in value.split(",") if ":" in item)
        return {k.strip(): v.strip() for k, v in pairs if k.strip() and v.strip()}
    return {}


def _agents_sync(conn) -> dict[str, dict]:
    hosts: dict[str, dict] = {}
    for agent in conn.network.agents():
        kind = _get(agent, "agent_type") or ""
        if kind not in L2_AGENT_TYPES:
            continue
        config = _get(agent, "configuration", "configurations") or {}
        host = _short(_get(agent, "host"))
        if not host:
            continue
        entry = hosts.setdefault(host, {"agent_type": kind, "alive": False, "bridge_mappings": {}, "tunnel_ip": None})
        entry["alive"] = entry["alive"] or bool(_get(agent, "is_alive", "alive"))
        entry["bridge_mappings"].update(
            _parse_mappings(config.get("bridge_mappings") or config.get("ovn-bridge-mappings"))
        )
        tunnel = config.get("tunneling_ip") or config.get("ovn-encap-ip")
        if isinstance(tunnel, str) and tunnel:
            entry["tunnel_ip"] = tunnel
    return hosts


async def _agents(conn) -> tuple[dict[str, dict], str | None]:
    now = time.monotonic()
    if _agent_cache["value"] is not None and now - _agent_cache["at"] < AGENT_TTL_SECONDS:
        return _agent_cache["value"], None
    try:
        value = await asyncio.to_thread(_agents_sync, conn)
    except Exception:
        return {}, "agents_unavailable"
    _agent_cache.update(at=time.monotonic(), value=value)
    return value, None


def _declared_row(row: InfrastructureDeclaredLink) -> dict:
    return {
        "id": row.id,
        "host_id": row.host_id,
        "host_interface": row.host_interface,
        "switch_id": row.switch_id,
        "switch_name": row.switch_name,
        "switch_port": row.switch_port,
        "physical_network": row.physical_network,
        "vlans": row.vlans,
        "note": row.note,
        "created_by_user_id": row.created_by_user_id,
        "updated_by_user_id": row.updated_by_user_id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


async def declared_links() -> tuple[list[dict], str | None]:
    factory = get_session_factory()
    if factory is None:
        return [], "declared_store_unavailable"
    try:
        async with factory() as db:
            rows = (await db.execute(select(InfrastructureDeclaredLink))).scalars().all()
    except Exception:
        return [], "declared_store_unavailable"
    return sorted((_declared_row(row) for row in rows), key=lambda r: (r["host_id"], r["host_interface"])), None


def _declared_vlan_row(row: InfrastructureDeclaredPortVlan) -> dict:
    return {
        "id": row.id,
        "switch_id": row.switch_id,
        "switch_port": row.switch_port,
        "mode": row.mode,
        "access_vlan": row.access_vlan,
        "native_vlan": row.native_vlan,
        "tagged_vlans": row.tagged_vlans,
        "note": row.note,
        "created_by_user_id": row.created_by_user_id,
        "updated_by_user_id": row.updated_by_user_id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


async def declared_port_vlans() -> tuple[list[dict], str | None]:
    # Its own code: before migration 121 is applied cables still load while VLAN declarations do not.
    factory = get_session_factory()
    if factory is None:
        return [], "declared_vlan_store_unavailable"
    try:
        async with factory() as db:
            rows = (await db.execute(select(InfrastructureDeclaredPortVlan))).scalars().all()
    except Exception:
        return [], "declared_vlan_store_unavailable"
    return sorted((_declared_vlan_row(row) for row in rows), key=lambda r: (r["switch_id"], r["switch_port"])), None


def _networks_sync(conn, ids: list[str]) -> dict[str, dict]:
    if not ids:
        return {}
    # One Neutron request for every distinct network (the SDK has no id filter).
    response = conn.network.get("/networks", params={"id": ids[:MAX_NETWORK_IDS], "fields": list(NETWORK_FIELDS)})
    body = response.json() if hasattr(response, "json") else response
    return {row["id"]: row for row in (body or {}).get("networks", []) if isinstance(row, dict) and row.get("id")}


# --------------------------------------------------------------------------- projection


def _segments(network: dict | None) -> list[dict]:
    if not network:
        return []
    rows = network.get("segments") or [network]
    result = []
    for row in rows:
        kind = row.get("provider:network_type")
        if not kind:
            continue
        result.append(
            {
                "network_type": kind,
                "physical_network": row.get("provider:physical_network"),
                "segmentation_id": row.get("provider:segmentation_id"),
            }
        )
    return result


def _network_view(network_id: str, network: dict | None) -> dict:
    return {
        "id": network_id,
        "name": (network or {}).get("name"),
        "mtu": (network or {}).get("mtu"),
        "external": bool((network or {}).get("router:external")),
        "shared": bool((network or {}).get("shared")),
        "segments": _segments(network),
    }


def _nic(interface: dict) -> dict:
    rates = interface.get("rates") or {}
    return {
        "name": interface["name"],
        "mac": interface.get("mac"),
        "operstate": (interface.get("operstate") or "UNKNOWN").lower(),
        "speed_mbps": interface.get("speed_mbps"),
        "mtu": interface.get("mtu"),
        "master": interface.get("master"),
        "physical": interface.get("physical"),
        "addresses": interface.get("addresses") or [],
        "rx_bytes_per_second": rates.get("rx_bytes"),
        "tx_bytes_per_second": rates.get("tx_bytes"),
    }


def _switch_port(port: dict) -> dict:
    return {
        "id": port["id"],
        "device_id": port["device_id"],
        "name": port["name"],
        "alias": port.get("alias"),
        "ifindex": port.get("ifindex"),
        "speed_mbps": port.get("speed_mbps"),
        "operstate": port.get("operstate", "unknown"),
        "state": port.get("state"),
        "physical": port.get("physical"),
        "rx_bytes_per_second": port.get("rx_bytes_per_second"),
        "tx_bytes_per_second": port.get("tx_bytes_per_second"),
    }


def _vlan_set(value) -> set[int]:
    try:
        return set(expand_vlans(value))
    except (ValueError, TypeError):
        return set()  # A malformed stored list is no evidence, not a guessed one.


def _vlan_evidence(
    source: str,
    basis: str,
    state: str,
    *,
    pvid: int | None = None,
    untagged=(),
    tagged=(),
    member=(),
    complete: bool = False,
    mode: str | None = None,
    captured_at: float | None = None,
    **extra,
) -> dict:
    """One source's claim about one port. `complete` means the whole membership is known."""
    untagged, tagged, member = set(untagged), set(tagged), set(member)
    if complete and mode is None:
        # Measured Q-BRIDGE membership: the mode is read off the tables, not assumed.
        mode = (
            "trunk" if tagged else "hybrid" if len(untagged) > 1 else "access" if untagged or pvid is not None else None
        )
    access = native = None
    if mode == "access":
        access = pvid if pvid is not None else next(iter(untagged), None)
    elif mode in {"trunk", "hybrid"} and pvid is not None and pvid in untagged:
        native = pvid
    return {
        "source": source,
        "basis": basis,
        "state": state,
        "captured_at": captured_at,
        "mode": mode,
        "pvid": pvid,
        "access_vlan": access,
        "native_vlan": native,
        "untagged_vlans": compress_vlans(untagged) or None,
        "tagged_vlans": compress_vlans(tagged) or None,
        "member_vlans": compress_vlans(member) or None,
        "complete": complete,
        "conflict": False,
        **extra,
    }


def _vlan_current(evidence: dict) -> bool:
    return evidence["state"] in {"fresh", "declared"}


def _effective_vlan(evidence: list[dict]) -> dict | None:
    """Merge a port's evidence without inventing anything.

    Order: fresh SNMP Q-BRIDGE, fresh LLDP, operator declaration, stale measurements. The PVID
    comes from the first source that reports one; mode and membership from the first source that
    knows the mode, else from the first that lists any member VLAN. A declaration that disagrees
    with a fresh measurement is kept, shown and flagged, never applied over the measurement.
    """
    if not evidence:
        return None
    ordered = sorted(evidence, key=lambda row: (not _vlan_current(row), VLAN_BASIS_RANK[row["basis"]]))
    measured = [row for row in ordered if row["source"] != "declared" and row["state"] == "fresh"]
    for declared in (row for row in ordered if row["basis"] == "operator"):
        for row in measured:
            declared_pvid = declared["access_vlan"] or declared["native_vlan"]
            if row["pvid"] is not None and declared_pvid is not None and row["pvid"] != declared_pvid:
                declared["conflict"] = True
            if row["complete"] and any(row[key] != declared[key] for key in ("mode", "untagged_vlans", "tagged_vlans")):
                declared["conflict"] = True
    membership = next((row for row in ordered if row["mode"] is not None), None) or next(
        (row for row in ordered if row["untagged_vlans"] or row["tagged_vlans"] or row["member_vlans"]), None
    )
    pvid = next((row for row in ordered if row["pvid"] is not None), None)
    primary = membership or pvid or ordered[0]
    return {
        "mode": membership["mode"] if membership else None,
        "access_vlan": membership["access_vlan"] if membership else None,
        "native_vlan": membership["native_vlan"] if membership else None,
        "pvid": pvid["pvid"] if pvid else None,
        "pvid_source": pvid["source"] if pvid else None,
        "untagged_vlans": membership["untagged_vlans"] if membership else None,
        "tagged_vlans": membership["tagged_vlans"] if membership else None,
        "member_vlans": membership["member_vlans"] if membership else None,
        "source": primary["source"],
        "basis": primary["basis"],
        "state": primary["state"],
        "captured_at": primary["captured_at"],
        "sources": sorted({row["source"] for row in evidence}),
        "conflict": any(row["conflict"] for row in evidence),
    }


def _vlan_table(ports: list[dict], names: dict[str, str]) -> tuple[list[dict], list[dict]]:
    """Which ports carry each VLAN, from every port's effective view (so it matches the labels)."""
    rows: dict[int, dict[tuple[str, str], list[str]]] = {}
    wide: dict[tuple[int, str, str, str], list[str]] = {}
    for port in ports:
        vlan = port.get("vlan")
        if not vlan:
            continue
        buckets = {key: _vlan_set(vlan[f"{key}_vlans"]) for key in ("untagged", "tagged", "member")}
        listed = set().union(*buckets.values())
        if vlan["pvid"] is not None and vlan["pvid"] not in listed:
            # A PVID alone proves the ingress VLAN, not egress membership: keep it a separate kind.
            rows.setdefault(vlan["pvid"], {}).setdefault(("pvid", vlan["pvid_source"]), []).append(port["name"])
        for tagging, ids in buckets.items():
            ordered = sorted(ids)
            start = 0
            for index in range(1, len(ordered) + 1):
                if index < len(ordered) and ordered[index] == ordered[index - 1] + 1:
                    continue
                run = ordered[start:index]
                start = index
                if vlan["source"] == "declared" and len(run) > WIDE_VLAN_RANGE:
                    key = (run[0], f"{run[0]}-{run[-1]}", tagging, vlan["source"])
                    wide.setdefault(key, []).append(port["name"])
                    continue
                for vlan_id in run:
                    rows.setdefault(vlan_id, {}).setdefault((tagging, vlan["source"]), []).append(port["name"])
    table = [
        {
            "vlan_id": vlan_id,
            "name": names.get(str(vlan_id)),
            "members": [
                {"tagging": tagging, "source": source, "ports": carriers}
                for (tagging, source), carriers in sorted(members.items())
            ],
        }
        for vlan_id, members in sorted(rows.items())
    ]
    ranges = [
        {"range": value, "tagging": tagging, "source": source, "ports": carriers}
        for (_, value, tagging, source), carriers in sorted(wide.items())
    ]
    return table, ranges


class Fabric:
    """Indexes one snapshot + declarations; every lookup below is in-memory."""

    def __init__(
        self,
        snapshot: dict,
        declared: list[dict],
        agents: dict[str, dict],
        errors: list[str],
        vlans: dict | None = None,
        declared_vlans: list[dict] | None = None,
    ):
        self.snapshot = snapshot
        fabric = snapshot.get("fabric") or {}
        self.errors = [e for e in errors if e]
        self.hosts = {host["id"]: host for host in snapshot.get("hosts", [])}
        self.hosts_by_short: dict[str, list[dict]] = {}
        for host in self.hosts.values():
            self.hosts_by_short.setdefault(_short(host["name"]), []).append(host)
        self.devices = {device["id"]: device for device in fabric.get("devices", [])}
        self.ports = {port["id"]: port for port in fabric.get("ports", [])}
        self.ports_by_device: dict[str, list[dict]] = {}
        for port in fabric.get("ports", []):
            self.ports_by_device.setdefault(port["device_id"], []).append(port)
        self.agents = agents
        self.fabric_state = fabric.get("state", "unconfigured")
        self.cables: dict[tuple[str, str], list[dict]] = {}
        for link in fabric.get("links", []):
            source, target = link["source"], link["target"]
            if {source["kind"], target["kind"]} != {"host", "switch"}:
                continue
            host_ep, switch_ep, switch_port_id = (
                (source, target, link.get("target_port_id"))
                if source["kind"] == "host"
                else (target, source, link.get("source_port_id"))
            )
            self._add(
                {
                    "id": link["id"],
                    "evidence": "lldp",
                    "state": link["state"],
                    "host_id": host_ep["id"],
                    "host_interface": host_ep["port"],
                    "switch_id": switch_ep["id"],
                    "switch_port": switch_ep["port"],
                    "switch_port_id": switch_port_id or self._port_id(switch_ep["id"], switch_ep["port"]),
                    "physical_network": None,
                    "vlans": None,
                    "declared_link_id": None,
                    "conflict": False,
                }
            )
        self.switch_links = [
            link for link in fabric.get("links", []) if link["source"]["kind"] == link["target"]["kind"] == "switch"
        ]
        for row in declared:
            switch_id = row["switch_id"] or "declared:" + (row["switch_name"] or "unknown")
            existing = self.cables.get((row["host_id"], row["host_interface"]), [])
            lldp = next((cable for cable in existing if cable["evidence"] == "lldp"), None)
            if lldp and lldp["switch_id"] == switch_id and lldp["switch_port"] == row["switch_port"]:
                # LLDP agrees with the operator: one verified cable, declaration kept as provenance.
                lldp.update(declared_link_id=row["id"], physical_network=row["physical_network"], vlans=row["vlans"])
                continue
            if lldp:
                lldp["conflict"] = True
            self._add(
                {
                    "id": "declared:" + row["id"],
                    "evidence": "operator_declared",
                    "state": "declared",
                    "host_id": row["host_id"],
                    "host_interface": row["host_interface"],
                    "switch_id": switch_id,
                    "switch_port": row["switch_port"],
                    "switch_port_id": self._port_id(switch_id, row["switch_port"]),
                    "physical_network": row["physical_network"],
                    "vlans": row["vlans"],
                    "declared_link_id": row["id"],
                    "conflict": bool(lldp),
                    "note": row["note"],
                }
            )
            if switch_id not in self.devices:
                self.devices[switch_id] = {
                    "id": switch_id,
                    "name": row["switch_name"] or switch_id,
                    "chassis_id": None,
                    "state": "declared",
                }
        self.vlans = vlans or {"state": "unconfigured", "error": None, "devices": {}}
        self.vlan_names: dict[str, dict[str, str]] = {}
        self.vlan_evidence: dict[tuple[str, str], list[dict]] = {}
        self._index_vlans(declared_vlans or [])

    def _add(self, cable: dict) -> None:
        self.cables.setdefault((cable["host_id"], cable["host_interface"]), []).append(cable)

    @staticmethod
    def _vlan_key(switch_id: str, port_id: str | None, name: str) -> tuple[str, str]:
        return switch_id, port_id or "name:" + name

    def _index_vlans(self, declared_vlans: list[dict]) -> None:
        def add(switch_id: str, port_id: str | None, name: str, evidence: dict) -> None:
            self.vlan_evidence.setdefault(self._vlan_key(switch_id, port_id, name), []).append(evidence)

        # 1. SNMP: Q-BRIDGE-MIB membership/PVID and the switch's own LLDP-EXT-DOT1 local data.
        for switch_id, device in sorted((self.vlans.get("devices") or {}).items()):
            self.vlan_names.setdefault(switch_id, {}).update(device.get("names") or {})
            for row in device.get("ports", []):
                port = self.ports.get(f"{switch_id}:if:{row['ifindex']}")
                if port is None:
                    continue  # No ifName for this ifIndex: nothing to attach the VLANs to.
                add(
                    switch_id,
                    port["id"],
                    port["name"],
                    _vlan_evidence(
                        "snmp",
                        row["basis"],
                        "fresh" if device["state"] == "fresh" else "stale",
                        pvid=row["pvid"],
                        untagged=_vlan_set(row["untagged"]),
                        tagged=_vlan_set(row["tagged"]),
                        member=_vlan_set(row["member"]),
                        complete=bool(row["complete"]),
                        captured_at=device.get("captured_at"),
                    ),
                )
        # 2. LLDP: 802.1 TLVs a host received from the switch port at the far end of its cable.
        for cables in self.cables.values():
            for cable in cables:
                if cable["evidence"] != "lldp":
                    continue
                host = self.hosts.get(cable["host_id"]) or {}
                observation = host.get("observation") or {}
                chassis = (self.devices.get(cable["switch_id"]) or {}).get("chassis_id")
                for row in observation.get("lldp") or []:
                    if row.get("interface") != cable["host_interface"] or row.get("port_id") != cable["switch_port"]:
                        continue
                    if chassis and canonical_chassis(row.get("chassis_id") or "") != chassis:
                        continue
                    advertised = [item for item in row.get("vlans") or [] if isinstance(item, dict)]
                    if row.get("pvid") is None and not advertised:
                        continue
                    names = self.vlan_names.setdefault(cable["switch_id"], {})
                    for item in advertised:
                        if item.get("name"):
                            names.setdefault(str(item["id"]), item["name"])
                    add(
                        cable["switch_id"],
                        cable["switch_port_id"],
                        cable["switch_port"],
                        _vlan_evidence(
                            "lldp",
                            "lldp_host",
                            "fresh" if cable["state"] == "fresh" else "stale",
                            pvid=row.get("pvid"),
                            member={item["id"] for item in advertised},
                            captured_at=observation.get("captured_at"),
                            host_id=cable["host_id"],
                            host_interface=cable["host_interface"],
                            truncated=bool(row.get("vlans_truncated")),
                        ),
                    )
        # 3. Operator-declared port VLANs.
        for row in declared_vlans:
            switch_id = row["switch_id"]
            if switch_id not in self.devices:
                self.devices[switch_id] = {
                    "id": switch_id,
                    "name": switch_id.split(":", 1)[1] if switch_id.startswith("declared:") else switch_id,
                    "chassis_id": None,
                    "state": "declared",
                }
            trunk = row["mode"] == "trunk"
            untagged = row["native_vlan"] if trunk else row["access_vlan"]
            add(
                switch_id,
                self._port_id(switch_id, row["switch_port"]),
                row["switch_port"],
                _vlan_evidence(
                    "declared",
                    "operator",
                    "declared",
                    pvid=untagged,
                    untagged=() if untagged is None else {untagged},
                    tagged=_vlan_set(row["tagged_vlans"]) - {untagged} if trunk else (),
                    complete=True,
                    mode="trunk" if trunk else "access",
                    declared_id=row["id"],
                    note=row["note"],
                ),
            )
        # 4. VLANs noted on an operator-declared cable: membership only, tagging unknown.
        for cables in self.cables.values():
            for cable in cables:
                if cable.get("vlans") and cable.get("declared_link_id"):
                    add(
                        cable["switch_id"],
                        cable["switch_port_id"],
                        cable["switch_port"],
                        _vlan_evidence(
                            "declared",
                            "declared_cable",
                            "declared",
                            member=_vlan_set(cable["vlans"]),
                            declared_link_id=cable["declared_link_id"],
                        ),
                    )

    def port_vlan_evidence(self, switch_id: str, port_id: str | None, name: str) -> list[dict]:
        rows = list(self.vlan_evidence.get(self._vlan_key(switch_id, port_id, name), []))
        if port_id is not None:
            # A row keyed by name (declared before the port was polled) still belongs to the port.
            rows += self.vlan_evidence.get(self._vlan_key(switch_id, None, name), [])
        rows = [dict(row) for row in rows]
        rows.sort(key=lambda row: (not _vlan_current(row), VLAN_BASIS_RANK[row["basis"]]))
        return rows

    def port_vlan(self, switch_id: str, port_id: str | None, name: str) -> dict | None:
        return _effective_vlan(self.port_vlan_evidence(switch_id, port_id, name))

    def _port_id(self, device_id: str, name: str) -> str | None:
        matches = [
            port["id"] for port in self.ports_by_device.get(device_id, []) if name in (port["name"], port.get("alias"))
        ]
        return matches[0] if len(matches) == 1 else None

    def host_for(self, binding_host: str | None) -> dict | None:
        candidates = self.hosts_by_short.get(_short(binding_host), [])
        if len(candidates) > 1:  # Prefer the compute identity when roles share a name.
            candidates = [host for host in candidates if host["role"] == "compute"] or candidates
        return candidates[0] if candidates else None

    def interfaces(self, host: dict | None) -> dict[str, dict]:
        observation = (host or {}).get("observation") or {}
        return {row["name"]: row for row in observation.get("interfaces", [])}

    def uplinks(self, host: dict | None, segments: list[dict]) -> list[dict]:
        """Physical NICs carrying these segments, each with the strength of the proof."""
        interfaces = self.interfaces(host)
        physical = [row for row in interfaces.values() if row.get("physical") is True]
        if not physical:
            return []
        agent = self.agents.get(_short((host or {}).get("name")), {})

        def chain(nic: dict) -> list[str]:
            names, current = [], nic.get("master")
            while current and current not in names and len(names) < 4:
                names.append(current)
                current = (interfaces.get(current) or {}).get("master")
            return names

        result: dict[str, str] = {}
        rank = {"declared": 0, "tunnel_address": 1, "bridge_member": 1, "bridge_mac": 2, "ovs_member": 3}
        cables = {nic["name"]: self.cables.get((host["id"], nic["name"]), []) for nic in physical}

        def offer(name: str, basis: str) -> None:
            if name not in result or rank.get(basis, 9) < rank.get(result[name], 9):
                result[name] = basis

        for segment in segments:
            kind, physnet = segment["network_type"], segment.get("physical_network")
            if kind in OVERLAY_TYPES:
                tunnel = agent.get("tunnel_ip")
                carrier = next(
                    (
                        row
                        for row in interfaces.values()
                        if tunnel and any(address.split("/")[0] == tunnel for address in row.get("addresses", []))
                    ),
                    None,
                )
                if carrier:
                    for nic in physical:
                        if nic["name"] == carrier["name"] or carrier["name"] in chain(nic):
                            offer(nic["name"], "tunnel_address")
                continue
            if kind not in {"vlan", "flat"} or not physnet:
                continue
            declared = [
                name for name, rows in cables.items() if any(row.get("physical_network") == physnet for row in rows)
            ]
            for name in declared:
                offer(name, "declared")
            bridge = agent.get("bridge_mappings", {}).get(physnet)
            # OVS ports report master=ovs-system, not the bridge. An OVS bridge inherits the MAC
            # of its (lowest) port, so a provider bridge MAC equal to one NIC/bond MAC names it.
            bridge_mac = ((interfaces.get(bridge) or {}).get("mac") or "").lower() if bridge else ""

            def macs(nic: dict) -> set[str]:
                rows = [nic, *(interfaces.get(name) or {} for name in chain(nic) if name != "ovs-system")]
                return {(row.get("mac") or "").lower() for row in rows} - {""}

            mac_owners = {nic["name"] for nic in physical if bridge_mac and bridge_mac in macs(nic)}
            for nic in physical:
                links = chain(nic)
                if bridge and bridge in links:
                    offer(nic["name"], "bridge_member")
                elif nic["name"] in mac_owners and "ovs-system" in links:
                    offer(nic["name"], "bridge_mac")
                elif "ovs-system" in links and not declared and not mac_owners:
                    offer(nic["name"], "ovs_member")
        if not result and any(segment["network_type"] in {"vlan", "flat", *OVERLAY_TYPES} for segment in segments):
            for nic in physical:
                result[nic["name"]] = "unverified"
        return [{"interface": name, "basis": basis} for name, basis in sorted(result.items())]

    def host_view(self, host: dict, names: set[str] | None = None) -> dict:
        agent = self.agents.get(_short(host["name"]), {})
        interfaces = self.interfaces(host)
        nics = [
            _nic(row)
            for row in interfaces.values()
            if row.get("physical") is True or (names is not None and row["name"] in names)
        ]
        # Bond/bridge masters of the shown NICs explain the chain on the host card.
        masters = {nic["master"] for nic in nics if nic.get("master")}
        virtual = [_nic(row) for name, row in interfaces.items() if name in masters and row.get("physical") is not True]
        return {
            "id": host["id"],
            "name": host["name"],
            "role": host["role"],
            "observation_state": host.get("observation_state", "unmeasured"),
            "agent": {
                "type": agent.get("agent_type"),
                "alive": agent.get("alive"),
                "bridge_mappings": agent.get("bridge_mappings", {}),
                "tunnel_ip": agent.get("tunnel_ip"),
            }
            if agent
            else None,
            "nics": sorted(nics, key=lambda row: row["name"]),
            "virtual_interfaces": sorted(virtual, key=lambda row: row["name"]),
        }

    def bundle(self, hosts: list[dict]) -> dict:
        """Cables and the exact switch ports at their far ends for the given hosts."""
        cables, switches = [], {}
        for host in hosts:
            for nic in self.interfaces(host).values():
                for cable in self.cables.get((host["id"], nic["name"]), []):
                    cables.append(cable)
                    device = self.devices.get(cable["switch_id"])
                    view = switches.setdefault(
                        cable["switch_id"],
                        {
                            "id": cable["switch_id"],
                            "name": (device or {}).get("name") or cable["switch_id"],
                            "state": (device or {}).get("state", "unknown"),
                            "ports": {},
                        },
                    )
                    port = self.ports.get(cable["switch_port_id"] or "")
                    view["ports"][cable["switch_port"]] = {
                        **(
                            _switch_port(port)
                            if port
                            else {"id": None, "device_id": cable["switch_id"], "name": cable["switch_port"]}
                        ),
                        "vlan": self.port_vlan(cable["switch_id"], cable["switch_port_id"], cable["switch_port"]),
                    }
        for view in switches.values():
            view["ports"] = sorted(view["ports"].values(), key=lambda row: row["name"])
        return {
            "cables": sorted(cables, key=lambda row: row["id"]),
            "switches": sorted(switches.values(), key=lambda row: row["id"]),
        }

    def meta(self) -> dict:
        return {
            "generated_at": time.time(),
            "fabric_state": self.fabric_state,
            "observer_enabled": bool(self.snapshot.get("enabled")),
            "errors": sorted(set(self.errors + [e for e in (self.snapshot.get("error"),) if e])),
        }


async def _fabric(conn, *, include_vlans: bool = True) -> Fabric:
    if not include_vlans:
        snapshot, (agents, agent_error), (declared, declared_error) = await asyncio.gather(
            _topology_snapshot(), _agents(conn), declared_links()
        )
        return Fabric(snapshot, declared, agents, [agent_error, declared_error])
    (
        snapshot,
        (agents, agent_error),
        (declared, declared_error),
        vlans,
        (declared_vlans, vlan_error),
    ) = await asyncio.gather(
        _topology_snapshot(), _agents(conn), declared_links(), _vlan_snapshot(), declared_port_vlans()
    )
    return Fabric(snapshot, declared, agents, [agent_error, declared_error, vlan_error], vlans, declared_vlans)


def _vnic(port, networks: dict[str, dict], fabric: Fabric) -> tuple[dict, dict | None]:
    network_id = _get(port, "network_id")
    network = networks.get(network_id)
    binding = _get(port, "binding_host_id", "binding:host_id")
    host = fabric.host_for(binding)
    segments = _segments(network)
    port_id = _get(port, "id")
    vif_type = _get(port, "binding_vif_type", "binding:vif_type")
    details = _get(port, "binding_vif_details", "binding:vif_details") or {}
    profile = _get(port, "binding_profile", "binding:profile") or {}
    agent = fabric.agents.get(_short(binding), {})
    bridge = None
    if segments and segments[0]["network_type"] in {"vlan", "flat"}:
        bridge = agent.get("bridge_mappings", {}).get(segments[0].get("physical_network") or "")
    elif segments and segments[0]["network_type"] in OVERLAY_TYPES:
        bridge = "br-tun" if agent.get("agent_type") == "Open vSwitch agent" else None
    ips = []
    for row in _get(port, "fixed_ips") or []:
        address = row.get("ip_address") if isinstance(row, dict) else None
        if address:
            try:
                ips.append(str(ipaddress.ip_address(address)))
            except ValueError:
                continue
    return (
        {
            "port_id": port_id,
            "name": _get(port, "name") or None,
            "mac": _get(port, "mac_address"),
            "ips": ips,
            "status": _get(port, "status"),
            "device_owner": _get(port, "device_owner"),
            "device_id": _get(port, "device_id"),
            "network": _network_view(network_id, network),
            "binding_host": binding or None,
            "host_id": host["id"] if host else None,
            "vif_type": vif_type,
            "vnic_type": _get(port, "binding_vnic_type", "binding:vnic_type"),
            # Linux/OVS hybrid plug derives tap/qvo names from the port id; vhostuser/SR-IOV do not.
            "tap": ("tap" + port_id[:11]) if port_id and vif_type in {"ovs", "bridge"} else None,
            "integration_bridge": details.get("bridge_name") or ("br-int" if vif_type == "ovs" else None),
            "provider_bridge": bridge,
            "pci_slot": profile.get("pci_slot") if isinstance(profile, dict) else None,
            "uplinks": fabric.uplinks(host, segments) if host else [],
        },
        host,
    )


async def _vnic_path(conn, subject: dict, ports: list, fabric: Fabric, networks: dict, truncated: bool) -> dict:
    vnics, hosts = [], {}
    for port in ports:
        view, host = _vnic(port, networks, fabric)
        vnics.append(view)
        if host:
            hosts[host["id"]] = host
    bundle = fabric.bundle(list(hosts.values()))
    return {
        **fabric.meta(),
        "subject": subject,
        "vnics": vnics,
        "vnics_truncated": truncated,
        "hosts": [fabric.host_view(host) for host in sorted(hosts.values(), key=lambda row: row["id"])],
        **bundle,
    }


def _not_found(kind: str) -> HTTPException:
    return public_service_error(404, f"{kind}_not_found")


async def instance_path(conn, server_id: str) -> dict:
    ports = await asyncio.to_thread(lambda: list(conn.network.ports(device_id=server_id)))
    network_ids = sorted({_get(port, "network_id") for port in ports if _get(port, "network_id")})
    networks, fabric = await asyncio.gather(asyncio.to_thread(_networks_sync, conn, network_ids), _fabric(conn))
    return await _vnic_path(conn, {"kind": "instance", "id": server_id, "name": None}, ports, fabric, networks, False)


async def router_path(conn, router_id: str) -> dict:
    def fetch():
        router = conn.network.find_router(router_id, ignore_missing=True)
        if router is None:
            return None, []
        return router, list(conn.network.ports(device_id=router_id))

    router, ports = await asyncio.to_thread(fetch)
    if router is None:
        raise _not_found("router")
    gateway = _get(router, "external_gateway_info") or {}
    network_ids = sorted(
        {_get(p, "network_id") for p in ports if _get(p, "network_id")}
        | ({gateway["network_id"]} if gateway.get("network_id") else set())
    )
    networks, fabric = await asyncio.gather(asyncio.to_thread(_networks_sync, conn, network_ids), _fabric(conn))
    subject = {
        "kind": "router",
        "id": router_id,
        "name": _get(router, "name"),
        "external_network_id": gateway.get("network_id"),
        "ha": _get(router, "is_ha", "ha"),
        "distributed": _get(router, "is_distributed", "distributed"),
    }
    return await _vnic_path(conn, subject, ports, fabric, networks, False)


async def network_path(conn, network_id: str) -> dict:
    def fetch():
        networks = _networks_sync(conn, [network_id])
        if network_id not in networks:
            return networks, []
        ports = []
        for port in conn.network.ports(network_id=network_id):
            ports.append(port)
            if len(ports) > MAX_VNICS:
                break
        return networks, ports

    (networks, ports), fabric = await asyncio.gather(asyncio.to_thread(fetch), _fabric(conn))
    if network_id not in networks:
        raise _not_found("network")
    truncated = len(ports) > MAX_VNICS
    network = networks[network_id]
    result = await _vnic_path(
        conn,
        {
            "kind": "network",
            "id": network_id,
            "name": network.get("name"),
            "network": _network_view(network_id, network),
        },
        ports[:MAX_VNICS],
        fabric,
        networks,
        truncated,
    )
    # Per-host carriage summary: which NICs and switch ports carry this network.
    carriage: dict[str, dict] = {}
    for vnic in result["vnics"]:
        key = vnic["host_id"] or "unobserved:" + (vnic["binding_host"] or "unbound")
        row = carriage.setdefault(
            key,
            {
                "host_id": vnic["host_id"],
                "binding_host": vnic["binding_host"],
                "port_count": 0,
                "uplinks": vnic["uplinks"],
            },
        )
        row["port_count"] += 1
    result["carriage"] = sorted(carriage.values(), key=lambda row: (row["host_id"] is None, row["binding_host"] or ""))
    return result


def _switch_index(fabric: Fabric) -> list[dict]:
    rows = []
    attached: dict[str, set] = {}
    for cables in fabric.cables.values():
        for cable in cables:
            attached.setdefault(cable["switch_id"], set()).add(cable["host_id"])
    for device in fabric.devices.values():
        ports = fabric.ports_by_device.get(device["id"], [])
        rows.append(
            {
                "id": device["id"],
                "name": device["name"],
                "chassis_id": device.get("chassis_id"),
                "state": device["state"],
                "port_count": len(ports),
                "ports_up": sum(1 for port in ports if port.get("operstate") == "up"),
                "host_count": len(attached.get(device["id"], set())),
                "source": "declared" if device["state"] == "declared" else "snmp" if ports else "lldp",
            }
        )
    return sorted(rows, key=lambda row: (row["name"], row["id"]))


async def switches(conn) -> dict:
    fabric = await _fabric(conn)
    return {**fabric.meta(), "switches": _switch_index(fabric)}


async def cables(conn) -> dict:
    """Every evidenced host↔switch cable for the infrastructure map; never a Neutron port read."""
    fabric = await _fabric(conn, include_vlans=False)
    rows = [cable for group in fabric.cables.values() for cable in group]
    return {
        **fabric.meta(),
        "cables": sorted(rows, key=lambda row: row["id"]),
        "switches": _switch_index(fabric),
    }


async def switch_detail(conn, switch_id: str) -> dict:
    fabric = await _fabric(conn)
    device = fabric.devices.get(switch_id)
    if device is None:
        raise _not_found("switch")
    cables = [cable for rows in fabric.cables.values() for cable in rows if cable["switch_id"] == switch_id]
    host_ids = sorted({cable["host_id"] for cable in cables})
    hosts = [fabric.hosts[host_id] for host_id in host_ids if host_id in fabric.hosts]
    binding_names = sorted({host["name"] for host in hosts})
    instances: dict[str, list[dict]] = {}
    neutron_error = None
    if binding_names:

        def fetch():
            # One Neutron request for every attached host's bound ports.
            return list(conn.network.ports(**{"binding:host_id": binding_names}))

        try:
            for port in await asyncio.to_thread(fetch):
                owner = _get(port, "device_owner") or ""
                host = fabric.host_for(_get(port, "binding_host_id", "binding:host_id"))
                if host is None:
                    continue
                if owner.startswith("compute:") or owner.startswith("network:router") or owner == "network:dhcp":
                    instances.setdefault(host["id"], []).append(
                        {
                            "device_id": _get(port, "device_id"),
                            "device_owner": owner,
                            "port_id": _get(port, "id"),
                            "network_id": _get(port, "network_id"),
                            "status": _get(port, "status"),
                        }
                    )
        except Exception:
            neutron_error = "neutron_ports_unavailable"
    ports = {port["name"]: _switch_port(port) for port in fabric.ports_by_device.get(switch_id, [])}
    for cable in cables:  # Declared-only switches have no SNMP ports: keep the declared port visible.
        if cable["switch_port_id"] is None and cable["switch_port"] not in ports:
            ports[cable["switch_port"]] = {
                "id": None,
                "device_id": switch_id,
                "name": cable["switch_port"],
                "alias": None,
                "ifindex": None,
                "speed_mbps": None,
                "operstate": "unknown",
                "state": "declared",
                "physical": True,
                "rx_bytes_per_second": None,
                "tx_bytes_per_second": None,
            }
    for (owner, key), evidence in fabric.vlan_evidence.items():
        # A port known only from a VLAN declaration stays visible, like a declared-only cable port.
        name = key[5:] if key.startswith("name:") else None
        if owner == switch_id and name and name not in ports and any(row["basis"] == "operator" for row in evidence):
            ports[name] = {
                "id": None,
                "device_id": switch_id,
                "name": name,
                "alias": None,
                "ifindex": None,
                "speed_mbps": None,
                "operstate": "unknown",
                "state": "declared",
                "physical": True,
                "rx_bytes_per_second": None,
                "tx_bytes_per_second": None,
            }
    by_port: dict[str, list[dict]] = {}
    for cable in cables:
        key = cable["switch_port_id"] or cable["switch_port"]
        by_port.setdefault(key, []).append(cable)
    uplinks = []
    for link in fabric.switch_links:
        for near, far, near_port, far_port in (
            (link["source"], link["target"], link.get("source_port_id"), link.get("target_port_id")),
            (link["target"], link["source"], link.get("target_port_id"), link.get("source_port_id")),
        ):
            if near["id"] == switch_id:
                uplinks.append(
                    {
                        "id": link["id"],
                        "evidence": "lldp",
                        "state": link["state"],
                        "port": near["port"],
                        "port_id": near_port,
                        "peer_switch_id": far["id"],
                        "peer_switch_name": (fabric.devices.get(far["id"]) or {}).get("name") or far["id"],
                        "peer_port": far["port"],
                        "peer_port_id": far_port,
                    }
                )
    rows = []
    for port in ports.values():
        port_cables = by_port.get(port["id"] or "", []) + (by_port.get(port["name"], []) if port["id"] is None else [])
        port_cables = port_cables or [
            cable for cable in cables if cable["switch_port_id"] is None and cable["switch_port"] == port["name"]
        ]
        evidence = fabric.port_vlan_evidence(switch_id, port["id"], port["name"])
        rows.append(
            {
                **port,
                "cables": port_cables,
                "uplinks": [
                    row
                    for row in uplinks
                    if row["port_id"] == port["id"] or (row["port_id"] is None and row["port"] == port["name"])
                ],
                # null means "not collected": no SNMP, LLDP or declared evidence for this port.
                "vlan": _effective_vlan(evidence),
                "vlan_evidence": evidence,
            }
        )
    rows.sort(key=lambda row: (row["ifindex"] is None, row["ifindex"] or 0, row["name"]))
    meta = fabric.meta()
    if neutron_error:
        meta["errors"] = sorted(set(meta["errors"] + [neutron_error]))
    vlan_table, vlan_ranges = _vlan_table(rows, fabric.vlan_names.get(switch_id, {}))
    sources = {source for row in rows for source in (row["vlan"] or {}).get("sources", [])}
    polled = (fabric.vlans.get("devices") or {}).get(switch_id)
    if polled:
        snmp_vlans = {key: polled.get(key) for key in ("state", "error", "captured_at", "membership", "warnings")}
    else:
        # Not an SNMP target (LLDP-discovered or declared switch), or VLAN polling is off.
        state = fabric.vlans.get("state")
        snmp_vlans = {
            "state": state if state in {"unconfigured", "disabled", "unavailable"} else "not_target",
            "error": fabric.vlans.get("error"),
            "captured_at": None,
            "membership": None,
            "warnings": [],
        }
    return {
        **meta,
        "switch": {
            **device,
            "source": "declared"
            if device["state"] == "declared"
            else "snmp"
            if fabric.ports_by_device.get(switch_id)
            else "lldp",
        },
        "ports": rows,
        "uplinks": uplinks,
        "hosts": [fabric.host_view(host) for host in hosts],
        "attachments": instances,
        "vlans": vlan_table,
        "vlan_ranges": vlan_ranges,
        "vlan_collection": {
            "snmp": snmp_vlans,
            "ports_total": len(rows),
            "ports_with_evidence": sum(1 for row in rows if row["vlan"]),
            "ports_by_source": {
                source: sum(1 for row in rows if source in (row["vlan"] or {}).get("sources", []))
                for source in ("snmp", "lldp", "declared")
            },
        },
        # Best evidence class present on this switch; "none" means nothing was collected or declared.
        "vlan_source": "snmp"
        if "snmp" in sources
        else "lldp"
        if "lldp" in sources
        else "declared_only"
        if "declared" in sources
        else "none",
    }


# --------------------------------------------------------------------------- declarations


async def _session():
    factory = get_session_factory()
    if factory is None:
        raise public_service_error(503, "declared_store_unavailable")
    return factory


async def create_declared_link(body, actor_id: str) -> dict:
    factory = await _session()
    row = InfrastructureDeclaredLink(
        id=str(uuid.uuid4()),
        created_by_user_id=actor_id,
        updated_by_user_id=actor_id,
        **body.model_dump(),
    )
    try:
        async with factory() as db:
            existing = (
                await db.execute(
                    select(InfrastructureDeclaredLink).where(
                        InfrastructureDeclaredLink.host_id == body.host_id,
                        InfrastructureDeclaredLink.host_interface == body.host_interface,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                raise public_service_error(409, "declared_link_exists")
            db.add(row)
            await db.commit()
    except HTTPException:
        raise
    except Exception as exc:
        raise public_service_error(503, "declared_store_unavailable") from exc
    _snapshot_cache.update(at=0.0)
    return _declared_row(row)


async def update_declared_link(link_id: str, body, actor_id: str) -> tuple[dict, dict]:
    factory = await _session()
    try:
        async with factory() as db:
            row = (
                await db.execute(
                    select(InfrastructureDeclaredLink).where(InfrastructureDeclaredLink.id == link_id).with_for_update()
                )
            ).scalar_one_or_none()
            if row is None:
                raise public_service_error(404, "declared_link_not_found")
            before = _declared_row(row)
            for key, value in body.model_dump().items():
                setattr(row, key, value)
            row.updated_by_user_id = actor_id
            await db.commit()
            return before, _declared_row(row)
    except HTTPException:
        raise
    except Exception as exc:
        raise public_service_error(503, "declared_store_unavailable") from exc


async def delete_declared_link(link_id: str) -> dict:
    factory = await _session()
    try:
        async with factory() as db:
            row = (
                await db.execute(select(InfrastructureDeclaredLink).where(InfrastructureDeclaredLink.id == link_id))
            ).scalar_one_or_none()
            if row is None:
                raise public_service_error(404, "declared_link_not_found")
            before = _declared_row(row)
            await db.delete(row)
            await db.commit()
            return before
    except HTTPException:
        raise
    except Exception as exc:
        raise public_service_error(503, "declared_store_unavailable") from exc


async def create_declared_port_vlan(body, actor_id: str) -> dict:
    factory = get_session_factory()
    if factory is None:
        raise public_service_error(503, "declared_vlan_store_unavailable")
    row = InfrastructureDeclaredPortVlan(
        id=str(uuid.uuid4()),
        created_by_user_id=actor_id,
        updated_by_user_id=actor_id,
        **body.model_dump(),
    )
    try:
        async with factory() as db:
            existing = (
                await db.execute(
                    select(InfrastructureDeclaredPortVlan).where(
                        InfrastructureDeclaredPortVlan.switch_id == body.switch_id,
                        InfrastructureDeclaredPortVlan.switch_port == body.switch_port,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                raise public_service_error(409, "declared_port_vlan_exists")
            db.add(row)
            await db.commit()
    except HTTPException:
        raise
    except Exception as exc:
        raise public_service_error(503, "declared_vlan_store_unavailable") from exc
    return _declared_vlan_row(row)


async def update_declared_port_vlan(vlan_id: str, body, actor_id: str) -> tuple[dict, dict]:
    factory = get_session_factory()
    if factory is None:
        raise public_service_error(503, "declared_vlan_store_unavailable")
    try:
        async with factory() as db:
            row = (
                await db.execute(
                    select(InfrastructureDeclaredPortVlan)
                    .where(InfrastructureDeclaredPortVlan.id == vlan_id)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if row is None:
                raise public_service_error(404, "declared_port_vlan_not_found")
            before = _declared_vlan_row(row)
            for key, value in body.model_dump().items():
                setattr(row, key, value)
            row.updated_by_user_id = actor_id
            await db.commit()
            return before, _declared_vlan_row(row)
    except HTTPException:
        raise
    except Exception as exc:
        raise public_service_error(503, "declared_vlan_store_unavailable") from exc


async def delete_declared_port_vlan(vlan_id: str) -> dict:
    factory = get_session_factory()
    if factory is None:
        raise public_service_error(503, "declared_vlan_store_unavailable")
    try:
        async with factory() as db:
            row = (
                await db.execute(
                    select(InfrastructureDeclaredPortVlan).where(InfrastructureDeclaredPortVlan.id == vlan_id)
                )
            ).scalar_one_or_none()
            if row is None:
                raise public_service_error(404, "declared_port_vlan_not_found")
            before = _declared_vlan_row(row)
            await db.delete(row)
            await db.commit()
            return before
    except HTTPException:
        raise
    except Exception as exc:
        raise public_service_error(503, "declared_vlan_store_unavailable") from exc
