"""Host temperatures and guest-reported GPU readings for the administrator hypervisor page.

Everything measured comes from Prometheus in a fixed number of queries, whatever the number of hosts:

* ``node_hwmon_temp_celsius`` of host node exporters. The headline is the hottest CPU package; every other
  chip is only listed.
* DCGM series of GPU guests. Passthrough devices are bound to vfio-pci, so a host cannot read them: the
  exporter inside the guest is the only source, and Nova says on which hypervisor that guest runs.

A reading that does not exist stays absent and carries a reason. Nothing is estimated or filled in.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable, Collection
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel

from app.services import prom_query
from app.services.flavor_eligibility import parse_gpu_demand

_logger = logging.getLogger(__name__)

CACHE_KEY = "afterglow:admin:host_sensors"
HISTORY_SECONDS = 3600
STEP_SECONDS = 60
# Guests carry the Nova `instance_id` target label; a host's node exporter does not.
_HOSTS = '{instance_id=""}'
_GUESTS = 'instance_id!=""'
# Unconnected board inputs report constants such as -128, 0 or 127.5: those are not temperatures.
_MIN_CELSIUS, _MAX_CELSIUS = 0.0, 125.0
_SAFE_SENSOR = re.compile(r"[A-Za-z0-9_:.\-]{1,128}\Z")
_PORT = re.compile(r":\d{1,5}\Z")

NoDataReason = Literal["stopped", "no_collector", "collector_down", "no_samples", "unknown"]
Sample = tuple[dict[str, str], float]


class SeriesPoint(BaseModel):
    ts: int
    value: float | None


class SensorReading(BaseModel):
    chip: str
    chip_id: str
    sensor: str
    label: str | None
    # None: the sensor exists but reports a constant that is not a temperature.
    value: float | None
    # One of the CPU package sensors the headline is taken from.
    cpu_package: bool


class CpuTemperature(BaseModel):
    value: float | None
    packages: int
    series: list[SeriesPoint]


class SensorHost(BaseModel):
    # Address (or name) Prometheus scrapes, and the node name the exporter itself reports.
    address: str
    name: str | None
    # None: the exporter answers but the host has no CPU package sensor.
    cpu: CpuTemperature | None
    sensors: list[SensorReading]


class GpuReading(BaseModel):
    index: str
    model: str | None
    temperature: float | None
    utilization: float | None
    temperature_series: list[SeriesPoint]
    utilization_series: list[SeriesPoint]


class GpuGuest(BaseModel):
    id: str
    name: str
    # Nova hypervisor_hostname, the same name /admin/hypervisors and /admin/gpu-hosts use.
    host: str
    status: str
    gpu_count: int
    gpus: list[GpuReading]
    # Why fewer GPUs are measured than the guest owns. None when all of them are measured.
    reason: NoDataReason | None


class SensorSources(BaseModel):
    temperature: bool
    gpu: bool
    instances: bool


class HostSensorsResponse(BaseModel):
    collected_at: str
    range_seconds: int
    step_seconds: int
    sources: SensorSources
    hosts: list[SensorHost]
    guests: list[GpuGuest]


class SensorsUnavailable(Exception):
    """Prometheus answered none of the measurement queries."""


def read_instances(conn: Any) -> list[dict]:
    """Every server Nova has placed on a host, with the number of GPUs its flavor requests."""
    found = []
    for server in conn.compute.servers(details=True, all_projects=True, limit=100):
        host = getattr(server, "hypervisor_hostname", None)
        if not host:
            continue
        found.append(
            {
                "id": server.id,
                "name": server.name or server.id,
                "host": host,
                "status": server.status or "",
                "gpu_count": sum(parse_gpu_demand(server.flavor or None).values()),
            }
        )
    return found


def _celsius(value: float) -> float | None:
    return round(value, 1) if math.isfinite(value) and _MIN_CELSIUS < value < _MAX_CELSIUS else None


def _percent(value: float) -> float | None:
    return round(value, 1) if math.isfinite(value) and 0 <= value <= 100 else None


def _address(instance: str) -> str:
    return _PORT.sub("", instance).strip("[]") if instance.count(":") == 1 or "]" in instance else instance


def _sensor_key(labels: dict[str, str]) -> tuple[str, str, str]:
    return labels.get("instance", ""), labels.get("chip", ""), labels.get("sensor", "")


def _package_sensors(sensors: list[SensorReading]) -> set[tuple[str, str]]:
    """(chip_id, sensor) of the CPU package sensor of each socket."""
    chips: dict[str, list[SensorReading]] = defaultdict(list)
    for item in sensors:
        chips[item.chip_id].append(item)
    found: set[tuple[str, str]] = set()
    for chip_id, items in chips.items():
        kind = items[0].chip
        by_label = {item.label: item for item in items if item.label}
        unlabelled = [item for item in items if item.sensor == "temp1" and not item.label]
        if kind == "coretemp" or "coretemp" in chip_id:
            # The kernel gives a package sensor number 1; cores start at 2.
            picked = [item for item in items if (item.label or "").startswith("Package id")] or unlabelled
        elif kind in {"k10temp", "zenpower"}:
            # Tctl can carry a fan-control offset on some models; Tdie is the real temperature when present.
            picked = [by_label[name] for name in ("Tdie", "Tctl") if name in by_label][:1] or unlabelled
        elif kind == "cpu_thermal":
            picked = [item for item in items if item.sensor == "temp1"]
        else:
            picked = []
        found.update((chip_id, item.sensor) for item in picked)
    return found


def build_hosts(
    temperatures: list[Sample], chip_names: list[Sample], sensor_labels: list[Sample], nodes: list[Sample]
) -> dict[str, SensorHost]:
    """Group the instant samples by scraped instance. A host without any sensor keeps an empty list."""
    chips = {(labels.get("instance"), labels.get("chip")): labels.get("chip_name") for labels, _ in chip_names}
    names = {_sensor_key(labels): labels.get("label") for labels, _ in sensor_labels}
    nodenames = {labels["instance"]: labels.get("nodename") for labels, _ in nodes if labels.get("instance")}
    readings: dict[str, list[SensorReading]] = {instance: [] for instance in nodenames}
    for labels, value in temperatures:
        instance, chip, sensor = key = _sensor_key(labels)
        if not instance or not chip or not sensor:
            continue
        readings.setdefault(instance, []).append(
            SensorReading(
                chip=chips.get((instance, chip)) or chip,
                chip_id=chip,
                sensor=sensor,
                label=names.get(key) or None,
                value=_celsius(value),
                cpu_package=False,
            )
        )
    hosts = {}
    for instance, sensors in readings.items():
        packages = _package_sensors(sensors)
        for item in sensors:
            item.cpu_package = (item.chip_id, item.sensor) in packages
        sensors.sort(key=lambda item: (not item.cpu_package, item.chip, item.chip_id, len(item.sensor), item.sensor))
        values = [item.value for item in sensors if item.cpu_package and item.value is not None]
        hosts[instance] = SensorHost(
            address=_address(instance),
            name=nodenames.get(instance) or None,
            cpu=CpuTemperature(value=max(values, default=None), packages=len(packages), series=[])
            if packages
            else None,
            sensors=sensors,
        )
    return hosts


def _regex(values: set[str]) -> str:
    # Escaped for RE2, then for the PromQL string literal around it.
    return "|".join(re.escape(value) for value in sorted(values)).replace("\\", "\\\\")


def package_history_query(hosts: dict[str, SensorHost]) -> str | None:
    """One range query for the package sensors of every host; the caller drops the extra combinations."""
    packages = [
        item
        for host in hosts.values()
        for item in host.sensors
        if item.cpu_package and _SAFE_SENSOR.match(item.chip_id) and _SAFE_SENSOR.match(item.sensor)
    ]
    if not packages:
        return None
    chips, sensors = _regex({item.chip_id for item in packages}), _regex({item.sensor for item in packages})
    return (
        "max by (instance, chip, sensor) "
        f'(node_hwmon_temp_celsius{{instance_id="",chip=~"{chips}",sensor=~"{sensors}"}})'
    )


def _grid(samples: dict[int, float | None], start: int, end: int) -> list[SeriesPoint]:
    """The whole range at a fixed step, so a missing sample stays a visible gap."""
    if not any(value is not None for value in samples.values()):
        return []
    return [SeriesPoint(ts=ts, value=samples.get(ts)) for ts in range(start, end + 1, STEP_SECONDS)]


def apply_package_history(hosts: dict[str, SensorHost], series: list, start: int, end: int) -> None:
    by_sensor = {_sensor_key(labels): dict(samples) for labels, samples in series}
    for instance, host in hosts.items():
        if host.cpu is None:
            continue
        packages = [by_sensor.get((instance, s.chip_id, s.sensor), {}) for s in host.sensors if s.cpu_package]
        hottest: dict[int, float | None] = {}
        for ts in range(start, end + 1, STEP_SECONDS):
            values = [_celsius(samples[ts]) for samples in packages if ts in samples]
            known = [value for value in values if value is not None]
            # Only a moment at which every package answered has a known hottest package.
            hottest[ts] = max(known) if known and len(known) == len(packages) else None
        host.cpu.series = _grid(hottest, start, end)


def _by_gpu(samples: list) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = defaultdict(dict)
    for labels, value in samples:
        if labels.get("instance_id") and labels.get("gpu"):
            found[labels["instance_id"]][labels["gpu"]] = value
    return found


def _reason(status: str, target: float | None, known: bool, registered: bool) -> NoDataReason:
    if status != "ACTIVE":
        return "stopped"
    if not known:
        return "unknown"
    if target is not None and target > 0:
        return "no_samples"
    # Service discovery lists every GPU-flavored server, so a target that is down proves no installation.
    # Only the registration its installer sends does.
    return "collector_down" if registered else "no_collector"


def build_guests(
    instances: list[dict],
    *,
    temperature: list[Sample],
    utilization: list[Sample],
    models: list[Sample],
    targets: list[Sample] | None,
    registered: Collection[str],
    temperature_series: list,
    utilization_series: list,
    start: int,
    end: int,
) -> list[GpuGuest]:
    """Attach each guest's DCGM readings to the hypervisor Nova reports for that guest."""
    temps, utils = _by_gpu(temperature), _by_gpu(utilization)
    temp_history, util_history = _by_gpu(temperature_series), _by_gpu(utilization_series)
    names: dict[tuple[str, str], str] = {
        (labels.get("instance_id", ""), labels.get("gpu", "")): labels["modelName"]
        for labels, _ in models
        if labels.get("modelName")
    }
    up = {labels.get("instance_id"): value for labels, value in targets or []}

    def history(samples: list[tuple[int, float]], clean: Callable[[float], float | None]) -> list[SeriesPoint]:
        return _grid({ts: clean(value) for ts, value in samples}, start, end)

    guests = []
    for instance in instances:
        iid = instance["id"]
        gpus = []
        for index in sorted(temps[iid].keys() | utils[iid].keys(), key=lambda value: (len(value), value)):
            temp, util = temps[iid].get(index), utils[iid].get(index)
            reading = GpuReading(
                index=index,
                model=names.get((iid, index)),
                temperature=None if temp is None else _celsius(temp),
                utilization=None if util is None else _percent(util),
                temperature_series=history(temp_history[iid].get(index, []), _celsius),
                utilization_series=history(util_history[iid].get(index, []), _percent),
            )
            if reading.temperature is not None or reading.utilization is not None:
                gpus.append(reading)
        if not instance["gpu_count"] and not gpus:
            continue
        missing = len(gpus) < instance["gpu_count"]
        guests.append(
            GpuGuest(
                **instance,
                gpus=gpus,
                reason=_reason(instance["status"], up.get(iid), targets is not None, iid in registered)
                if missing
                else None,
            )
        )
    return sorted(guests, key=lambda guest: (guest.host, guest.name, guest.id))


async def collect(load_instances: Callable[[], Awaitable[list[dict]]]) -> dict:
    """Eleven Prometheus queries at most and one Nova server listing, for any number of hosts and guests."""
    from app.api.common.sd_targets import _registered_instances
    from app.api.compute.instance_metrics import metric_expr

    collected_at = datetime.now(UTC).isoformat()
    end = int(time.time()) // STEP_SECONDS * STEP_SECONDS
    start = end - HISTORY_SECONDS
    span = {"start_ts": start, "end_ts": end, "step_s": STEP_SECONDS}
    temp_expr = metric_expr("gpu_temp", _GUESTS, per_gpu=True)
    util_expr = metric_expr("gpu_util", _GUESTS, per_gpu=True)

    async def attempt(name: str, call: Awaitable[list]) -> list | None:
        try:
            return await call
        except Exception:
            _logger.warning("Host sensor read failed (%s)", name, exc_info=True)
            return None

    instant, ranged = prom_query.query_instant_multi, prom_query.query_range_multi
    (
        temps,
        chips,
        labels,
        nodes,
        gpu_temp,
        gpu_util,
        models,
        targets,
        temp_past,
        util_past,
        instances,
    ) = await asyncio.gather(
        attempt("temperature", instant(f"max by (instance, chip, sensor) (node_hwmon_temp_celsius{_HOSTS})")),
        attempt("chip names", instant(f"group by (instance, chip, chip_name) (node_hwmon_chip_names{_HOSTS})")),
        attempt(
            "sensor labels",
            instant(f"group by (instance, chip, sensor, label) (node_hwmon_sensor_label{_HOSTS})"),
        ),
        attempt("node names", instant(f"group by (instance, nodename) (node_uname_info{_HOSTS})")),
        attempt("GPU temperature", instant(temp_expr)),
        attempt("GPU utilization", instant(util_expr)),
        attempt(
            "GPU models",
            instant(
                "group by (instance_id, gpu, modelName) "
                f"(DCGM_FI_DEV_GPU_TEMP{{{_GUESTS}}} or DCGM_FI_DEV_GPU_TEMP_CELSIUS{{{_GUESTS}}})"
            ),
        ),
        attempt("DCGM targets", instant(f'max by (instance_id) (up{{{_GUESTS},job=~".*dcgm.*"}})')),
        attempt("GPU temperature history", ranged(temp_expr, **span)),
        attempt("GPU utilization history", ranged(util_expr, **span)),
        attempt("Nova servers", load_instances()),
    )
    gpu_ok = gpu_temp is not None and gpu_util is not None
    if temps is None and gpu_temp is None and gpu_util is None:
        raise SensorsUnavailable
    hosts = build_hosts(temps, chips or [], labels or [], nodes or []) if temps is not None else {}
    query = package_history_query(hosts)
    if query:
        past = await attempt("temperature history", ranged(query, **span))
        apply_package_history(hosts, past or [], start, end)
    guests = build_guests(
        instances or [],
        temperature=gpu_temp or [],
        utilization=gpu_util or [],
        models=models or [],
        # A failed measurement query must not read as a guest without a collector.
        targets=targets if gpu_ok else None,
        registered=await _registered_instances(),
        temperature_series=temp_past or [],
        utilization_series=util_past or [],
        start=start,
        end=end,
    )
    return HostSensorsResponse(
        collected_at=collected_at,
        range_seconds=HISTORY_SECONDS,
        step_seconds=STEP_SECONDS,
        sources=SensorSources(temperature=temps is not None, gpu=gpu_ok, instances=instances is not None),
        hosts=sorted(hosts.values(), key=lambda host: (host.name or host.address, host.address)),
        guests=guests,
    ).model_dump()
