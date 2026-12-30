"""Traffic of instances by port, from the header counters of the compute nodes (scripts/traffic_agent).

A node sends whole windows that replace their earlier version, so a retry never counts twice. Everything is stored
under one key per instance port and expires by itself. Nothing here knows a network's other ports: a reader names the
ports it was allowed to see and gets the sum of those, which is what keeps a shared network from leaking.
"""

import asyncio
import base64
import hashlib
import hmac
import json
import time
import zlib
from collections import defaultdict
from dataclasses import dataclass

from fastapi import HTTPException

from app.config import get_settings
from app.models.network_traffic import NodeReport, TrafficFilters
from app.services.cache import _get_redis
from app.services.traffic_geo import country_lookup

FINE, COARSE = 300, 3600
LOCAL, FOLDED, GROUP, PRIVATE = 1, 2, 4, 8
SPANS = {"1h": 3600, "6h": 6 * 3600, "24h": 24 * 3600, "7d": 7 * 86400}
# A day of five-minute windows is read for up to this many ports; more ports are answered from the hourly windows.
FINE_DAY_PORTS = 12
MAX_PORTS = 500
SESSIONS_PER_WINDOW = 8  # Restarts and migrations of one port inside one window.
MAX_STORED_ROWS = 512 * 1024
NODE_STALE = 300
TOP = 20
SERVICES = {
    (6, 20): "FTP", (6, 21): "FTP", (6, 22): "SSH", (6, 23): "Telnet", (6, 25): "SMTP", (6, 53): "DNS",
    (17, 53): "DNS", (17, 67): "DHCP", (17, 68): "DHCP", (6, 80): "HTTP", (6, 88): "Kerberos", (6, 110): "POP3",
    (17, 123): "NTP", (6, 143): "IMAP", (17, 161): "SNMP", (6, 179): "BGP", (6, 389): "LDAP", (6, 443): "HTTPS",
    (17, 443): "QUIC", (6, 445): "SMB", (6, 465): "SMTPS", (17, 500): "IKE", (17, 514): "Syslog",
    (6, 587): "SMTP", (6, 636): "LDAPS", (6, 853): "DoT", (6, 993): "IMAPS", (6, 995): "POP3S", (6, 1433): "MSSQL",
    (17, 1194): "OpenVPN", (6, 2049): "NFS", (6, 2379): "etcd", (6, 2380): "etcd", (6, 3000): "HTTP (3000)",
    (6, 3300): "Ceph", (6, 3306): "MySQL", (6, 3389): "RDP", (17, 4500): "IPsec", (6, 5000): "HTTP (5000)",
    (17, 4789): "VXLAN", (17, 8472): "VXLAN", (6, 5432): "PostgreSQL", (6, 5672): "AMQP", (17, 5353): "mDNS",
    (6, 5900): "VNC", (6, 6379): "Redis", (6, 6443): "Kubernetes API", (6, 6789): "Ceph", (6, 8000): "HTTP (8000)",
    (6, 8080): "HTTP (8080)", (6, 8443): "HTTPS (8443)", (6, 8888): "Jupyter", (6, 9090): "Prometheus",
    (6, 9100): "Node exporter", (6, 9200): "OpenSearch", (6, 10250): "Kubelet", (6, 11211): "Memcached",
    (6, 27017): "MongoDB", (17, 51820): "WireGuard",
}  # fmt: skip
STORE_LUA = """
if redis.call('HEXISTS', KEYS[1], ARGV[1]) == 0 and redis.call('HLEN', KEYS[1]) >= tonumber(ARGV[3]) then return 0 end
redis.call('HSET', KEYS[1], ARGV[1], ARGV[2])
redis.call('EXPIREAT', KEYS[1], ARGV[4])
return 1
"""


@dataclass(frozen=True, order=True)
class Port:
    """An instance port that the caller may read. ``project_id`` is for the administrator's audit only."""

    id: str
    mac: str
    instance_id: str
    network_id: str
    project_id: str

    @property
    def store_id(self) -> str:
        # The kernel's tap name has 11 characters of the port ID; the address makes a match unambiguous.
        return self.id[:11] + "." + self.mac.lower().replace(":", "")[2:]


def unavailable(code: str) -> HTTPException:
    """A 503 whose fixed code reaches the page; the application hides every other 5xx detail."""
    error = HTTPException(503, code)
    error._afterglow_safe_public_detail = True
    return error


def _settings():
    settings = get_settings().network_traffic
    if not settings.enabled:
        raise HTTPException(404, "network_traffic_disabled")
    return settings


def _root() -> str:
    settings = get_settings()
    cloud = json.dumps([settings.os_auth_url, settings.os_region_name])
    return "afterglow:nettraffic:" + hashlib.sha256(cloud.encode()).hexdigest()[:12]


async def _call(method: str, *args, **kwargs):
    try:
        async with asyncio.timeout(3):
            return await getattr(await _get_redis(), method)(*args, **kwargs)
    except Exception:
        raise unavailable("network_traffic_store_unavailable") from None


def _text(value):
    return value.decode() if isinstance(value, bytes) else value


# --- Nodes -----------------------------------------------------------------------------------------------------


def verify_node(host_id: str, authorization: str | None) -> None:
    settings = _settings()
    supplied = authorization[7:263] if authorization and authorization.startswith("Bearer ") else ""
    matched = None
    for node in settings.nodes:  # Every key is compared, so the time does not tell which hosts exist.
        if hmac.compare_digest(node.key.get_secret_value().encode(), supplied.encode()):
            matched = node.host_id
    if matched != host_id:
        raise HTTPException(401, "network_traffic_node_unauthorized")


def _expiry(step: int, start: int, settings) -> int:
    keep = settings.fine_hours * 3600 if step == FINE else settings.coarse_days * 86400
    chunk = 3600 if step == FINE else 86400
    return start // chunk * chunk + chunk + keep


async def ingest(host_id: str, report: NodeReport) -> dict:
    settings = _settings()
    now = int(time.time())
    if abs(now - report.at) > 300:
        raise HTTPException(409, "network_traffic_clock_skew")
    root = _root()
    calls = []
    for record in report.records:
        if not now - 6 * record.step - 600 <= record.start <= now + 60:
            continue  # Too old to be a delayed window, or from the future.
        chunk, per_chunk = (3600, 12) if record.step == FINE else (86400, 24)
        key = f"{root}:{{{record.tap}.{record.mac}}}:{record.step}:{record.start // chunk}"
        field = f"{record.start}|{host_id}|{report.session}"
        # The shared client decodes replies as text, so the compressed rows are stored as text too.
        rows = base64.b64encode(zlib.compress(json.dumps(record.rows, separators=(",", ":")).encode(), 6)).decode()
        calls.append((key, field, rows, per_chunk * SESSIONS_PER_WINDOW, _expiry(record.step, record.start, settings)))
    try:
        async with asyncio.timeout(8):
            redis = await _get_redis()
            pipe = redis.pipeline(transaction=False)
            for key, *arguments in calls:
                pipe.eval(STORE_LUA, 1, key, *arguments)
            state = report.model_dump(exclude={"records", "version"})
            pipe.hset(f"{root}:nodes", host_id, json.dumps({**state, "received_at": now}))
            pipe.hexists(f"{root}:paused", host_id)
            results = await pipe.execute()
    except Exception:
        raise unavailable("network_traffic_store_unavailable") from None
    paused = bool(results[-1]) or host_id in settings.paused_nodes
    return {"stored": sum(int(value) for value in results[:-2]), "collect": not paused}


async def node_states() -> list[dict]:
    settings = _settings()
    root, now = _root(), time.time()
    stored, paused = await asyncio.gather(_call("hgetall", f"{root}:nodes"), _call("hkeys", f"{root}:paused"))
    reports = {_text(host): json.loads(raw) for host, raw in stored.items()}
    paused_hosts = {_text(host) for host in paused}
    rows = []
    for host_id in sorted(node.host_id for node in settings.nodes):
        report = reports.get(host_id)
        late = report is None or now - report["received_at"] > NODE_STALE
        rows.append(
            {
                "host_id": host_id,
                "state": "silent" if late else report["state"],
                "paused": host_id in paused_hosts or host_id in settings.paused_nodes,
                "paused_by_config": host_id in settings.paused_nodes,
                "last_report_at": report["received_at"] if report else None,
                **{key: report[key] if report else None for key in ("taps", "pps", "sample", "unstored")},
            }
        )
    return rows


async def pause_node(host_id: str, paused: bool) -> None:
    if host_id not in {node.host_id for node in _settings().nodes}:
        raise HTTPException(404, "network_traffic_node_not_found")
    key = f"{_root()}:paused"
    if paused:
        await _call("hset", key, host_id, int(time.time()))
    else:
        await _call("hdel", key, host_id)


# --- Reading ---------------------------------------------------------------------------------------------------


def _protocol(number: int) -> str:
    return {6: "tcp", 17: "udp", 1: "icmp", 58: "icmp"}.get(number, "other")


def _named(rows: dict, name: str, limit: int, extra=lambda key: {}) -> dict:
    """The largest entries and the exact sum of the rest."""
    ranked = sorted(rows.items(), key=lambda item: (-(item[1][0] + item[1][1]), str(item[0])))
    items = [{name: key, **_numbers(numbers), **extra(key)} for key, numbers in ranked[:limit]]
    rest = [0] * 7
    for _, numbers in ranked[limit:]:
        _sum(rest, numbers)
    return {"items": items, "count": len(ranked), "rest": _numbers(rest)}


def _sum(target: list[int], numbers) -> None:
    for index, number in enumerate(numbers):
        target[index] += number


def _numbers(row) -> dict:
    names = ("in_bytes", "out_bytes", "in_packets", "out_packets", "flows", "unanswered", "resets")
    return dict(zip(names, row, strict=True))


class _Zero(defaultdict):
    def __init__(self):
        super().__init__(lambda: [0] * 7)


def aggregate(chunks, filters: TrafficFilters, countries, step: int) -> dict:
    """One pass over the stored rows. ``chunks`` yields (port, window start, rows)."""
    total = [0] * 7
    series, by_family, by_protocol, by_scope = defaultdict(_Zero), _Zero(), _Zero(), _Zero()
    peers, services, by_country, instances, networks = _Zero(), _Zero(), _Zero(), _Zero(), _Zero()
    peer_scope, known, unlisted = {}, {}, [0] * 7
    peer = filters.peer

    def country_of(address: str) -> str:
        if address not in known:
            known[address] = countries.lookup(address)[0]
        return known[address]

    for port, start, rows in chunks:
        bucket = start // step * step
        for family, number, service, flags, address, *numbers in rows:
            protocol = _protocol(number) if family else "other"
            scope = "internal" if flags & (PRIVATE | GROUP) or not family else "external"
            if (
                (filters.family and family != filters.family)
                or (filters.protocol and protocol != filters.protocol)
                or (filters.scope and scope != filters.scope)
                or (filters.port and service != filters.port)
                or (peer and address != peer)
            ):
                continue
            country = country_of(address) if address and scope == "external" else None
            if filters.country and country != filters.country:
                continue
            if filters.direction == "in":
                numbers[1] = numbers[3] = 0
                if not flags & LOCAL:
                    numbers[4] = numbers[5] = 0
            elif filters.direction == "out":
                numbers[0] = numbers[2] = 0
                if flags & LOCAL:
                    numbers[4] = numbers[5] = 0
            _sum(total, numbers)
            here = series[bucket]
            label = {4: "ipv4", 6: "ipv6"}.get(family, "other")
            for group, key in ((by_family, label), (by_protocol, protocol), (by_scope, scope)):
                _sum(group[key], numbers)
            _sum(here["total"], numbers)
            _sum(here["family:" + label], numbers)
            _sum(here["protocol:" + protocol], numbers)
            _sum(here["scope:" + scope], numbers)
            _sum(
                services[(protocol, number, service, bool(flags & LOCAL)) if service else (protocol, number, 0, False)],
                numbers,
            )
            _sum(instances[port.instance_id], numbers)
            _sum(networks[port.network_id], numbers)
            if address:
                _sum(peers[address], numbers)
                peer_scope[address] = scope
                if country:
                    _sum(by_country[country], numbers)
            else:
                _sum(unlisted, numbers)

    def bytes_of(here, key):
        return here[key][0] + here[key][1] if key in here else 0

    points = {
        bucket: {
            **_numbers(here["total"]),
            **{name: bytes_of(here, "family:" + name) for name in ("ipv4", "ipv6")},
            **{name: bytes_of(here, "protocol:" + name) for name in ("tcp", "udp", "icmp", "other")},
            **{name: bytes_of(here, "scope:" + name) for name in ("internal", "external")},
        }
        for bucket, here in series.items()
    }

    def describe_peer(address):
        scope = peer_scope[address]
        return {"scope": scope, "country": country_of(address) if scope == "external" else None}

    def describe_service(key):
        protocol, number, service, local = key
        return {
            "service": f"{protocol}:{number}:{service}:{int(local)}",
            "protocol": protocol,
            "protocol_number": number,
            "port": service or None,
            "name": SERVICES.get((number, service)),
            "side": ("instance" if local else "peer") if service else None,
        }

    return {
        "overview": {"totals": {**_numbers(total), "peers": len(peers)}, "points": points},
        "peers": {**_named(peers, "address", TOP, describe_peer), "unlisted": _numbers(unlisted)},
        "services": _named(services, "service", TOP, describe_service),
        "distribution": {
            "families": _named(by_family, "name", 3),
            "protocols": _named(by_protocol, "name", 4),
            "scopes": _named(by_scope, "name", 2),
            "countries": _named(by_country, "country", TOP),
        },
        "instances": {
            "instances": _named(instances, "instance_id", 50),
            "networks": _named(networks, "network_id", 50),
        },
    }


async def _read(ports: list[Port], step: int, since: int, until: int) -> list[tuple]:
    chunk = 3600 if step == FINE else 86400
    root = _root()
    wanted = [(port, number) for port in ports for number in range(since // chunk, until // chunk + 1)]
    found = []
    try:
        async with asyncio.timeout(10):
            redis = await _get_redis()
            for position in range(0, len(wanted), 500):
                part = wanted[position : position + 500]
                pipe = redis.pipeline(transaction=False)
                for port, number in part:
                    pipe.hgetall(f"{root}:{{{port.store_id}}}:{step}:{number}")
                for (port, _), fields in zip(part, await pipe.execute(), strict=True):
                    found.extend((port, field, raw) for field, raw in fields.items())
    except Exception:
        raise unavailable("network_traffic_store_unavailable") from None
    return found


def _decode(found, since: int):
    for port, field, raw in found:
        start = int(_text(field).split("|", 1)[0])
        if start >= since:
            stream = zlib.decompressobj()
            yield port, start, json.loads(stream.decompress(base64.b64decode(raw), MAX_STORED_ROWS))


_reports: dict[tuple, tuple[float, asyncio.Future]] = {}


async def report(ports: list[Port], period: str, filters: TrafficFilters) -> dict:
    """Every section for these ports. The panels of a page ask separately and share this one computation."""
    _settings()
    now = time.time()
    chosen = tuple(sorted(set(ports)))
    key = (chosen, period, filters.model_dump_json())
    for old, (made, task) in list(_reports.items()):
        if now - made > 20 and task.done():
            del _reports[old]
    entry = _reports.get(key)
    if entry is None or now - entry[0] > 20:
        if len(_reports) >= 64:
            _reports.pop(next(iter(_reports)))
        entry = _reports[key] = (now, asyncio.ensure_future(_compute(list(chosen), period, filters)))
    try:
        return await asyncio.shield(entry[1])
    except Exception:
        _reports.pop(key, None)
        raise


async def _compute(ports: list[Port], period: str, filters: TrafficFilters) -> dict:
    now, span = int(time.time()), SPANS[period]
    truncated, ports = len(ports) > MAX_PORTS, ports[:MAX_PORTS]
    stored = COARSE if period == "7d" or (period == "24h" and len(ports) > FINE_DAY_PORTS) else FINE
    step = {"1h": 300, "6h": 300, "24h": 900 if stored == FINE else 3600, "7d": 3600}[period]
    first = (now - span) // step * step + step
    found = await _read(ports, stored, first, now)
    geo = country_lookup(get_settings().traffic_analytics.geoip_mmdb)
    result = await asyncio.to_thread(lambda: aggregate(_decode(found, first), filters, geo, step))
    points = result["overview"].pop("points")
    empty = {name: 0 for name in next(iter(points.values()), {})}
    result["overview"]["series"] = [
        {"at": at, **points.get(at, empty)} for at in range(first, now // step * step + 1, step) if points
    ]
    meta = {
        "range": period,
        "step_seconds": step,
        "since": first,
        "until": now,
        "ports": len(ports),
        "ports_truncated": truncated,
        "first_observed_at": min(points, default=None),
        "geo_source": geo.state,
        "geo_attribution": geo.attribution,
    }
    return {section: {**meta, **values} for section, values in result.items()}
