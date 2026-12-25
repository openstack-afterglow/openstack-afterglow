#!/usr/bin/env python3
"""Plan, apply and restore the removal of audio PCI aliases from GPU flavors, gated per host.

A GPU-only flavor is safe on a model only when every host that carries that model passes
``gpu_group_preflight.py`` (group-mates on vfio-pci now and after a reboot). This tool therefore
requires a fresh preflight report for EVERY expected compute host and plans per flavor:

* manual GPU flavors of ready models can be edited in place (``apply``), with a backup file that
  ``restore`` replays;
* Afterglow-managed flavors are never edited by this tool. They are listed so an administrator removes
  the audio function of that GPU model in Afterglow, which edits them in place and can undo it.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ALIAS_SPEC = "pci_passthrough:alias"
MANAGED_MARKER = "afterglow:managed_by"
AUDIO_BASE_CLASS = 0x04
_ENTRY = re.compile(r"^([^:,\s]+):(\d+)$")


class GateError(Exception):
    """The evidence is incomplete or stale; nothing may be planned from it."""


def parse_properties(value) -> dict:
    if isinstance(value, dict):
        return {str(key): str(item) for key, item in value.items()}
    if not isinstance(value, str) or not value.strip():
        return {}
    text = value.strip()
    if text.startswith("{"):
        try:
            return {str(key): str(item) for key, item in ast.literal_eval(text).items()}
        except (ValueError, SyntaxError, AttributeError):
            pass
    return dict(re.findall(r"([\w:.\-]+)='([^']*)'", text))


def parse_alias_request(value: str) -> list[tuple[str, int]]:
    entries = []
    for raw in value.split(","):
        match = _ENTRY.fullmatch(raw.strip())
        if match is None:
            raise ValueError(f"unsupported alias entry {raw!r}")
        entries.append((match.group(1), int(match.group(2))))
    return entries


def read_aliases(paths) -> dict[str, str]:
    """alias name -> ``vendor:product`` from Nova ``alias = {...}`` lines."""
    aliases: dict[str, str] = {}
    for path in paths:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            key, separator, body = line.partition("=")
            if not separator or key.strip() != "alias":
                continue
            try:
                item = json.loads(body.strip())
                aliases[item["name"]] = f"{str(item['vendor_id']).lower().removeprefix('0x')}:{str(item['product_id']).lower().removeprefix('0x')}"
            except (ValueError, KeyError, TypeError):
                continue
    return aliases


def load_reports(directory: Path, expected_hosts, *, now: datetime, max_age: timedelta) -> dict[str, dict]:
    reports, problems = {}, []
    for host in expected_hosts:
        path = directory / f"{host}.json"
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
            generated = datetime.strptime(report["generated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except (OSError, ValueError, KeyError):
            problems.append(f"{host}: report missing or unreadable")
            continue
        if now - generated > max_age:
            problems.append(f"{host}: report is older than {max_age}")
            continue
        if report.get("ready") is not None and not isinstance(report.get("models"), dict):
            problems.append(f"{host}: report has no model verdicts")
            continue
        reports[host] = report
    if problems:
        raise GateError("incomplete or stale host evidence: " + "; ".join(problems))
    return reports


def model_readiness(reports: dict[str, dict]):
    """(model -> ready, model -> hosts, set of audio ``vendor:product`` ids)."""
    ready: dict[str, bool] = {}
    hosts: dict[str, list[str]] = {}
    audio_ids: set[str] = set()
    for host, report in sorted(reports.items()):
        for model, verdict in (report.get("models") or {}).items():
            ready[model] = ready.get(model, True) and verdict is True
            hosts.setdefault(model, []).append(host)
        for gpu in report.get("gpus") or []:
            for mate in gpu.get("group_mates") or []:
                if int(mate["class"], 16) >> 16 == AUDIO_BASE_CLASS:
                    audio_ids.add(":".join(mate["id"].split(":")[:2]))
    return ready, hosts, audio_ids


def plan(flavors, aliases, reports, models=None) -> dict:
    """``models`` (optional ``vendor:product`` allow-list) limits which ready models may be edited."""
    ready, hosts, audio_ids = model_readiness(reports)
    unknown = sorted(set(models or ()) - set(ready))
    if unknown:
        raise GateError(f"--models names models that no host report carries: {', '.join(unknown)}")
    rows = []
    for flavor in flavors:
        properties = parse_properties(flavor.get("Properties", flavor.get("properties")))
        request = properties.get(ALIAS_SPEC)
        if not request:
            continue
        try:
            entries = parse_alias_request(request)
        except ValueError as error:
            rows.append({"id": flavor["ID"], "name": flavor["Name"], "status": "unsupported_alias", "detail": str(error)})
            continue

        def is_audio(name: str) -> bool:
            return "audio" in name.lower() or aliases.get(name) in audio_ids

        audio = [entry for entry in entries if is_audio(entry[0])]
        primary = [entry for entry in entries if not is_audio(entry[0])]
        if not audio:
            continue
        row = {
            "id": flavor["ID"],
            "name": flavor["Name"],
            "managed": properties.get(MANAGED_MARKER) is not None,
            "old_alias": request,
            "new_alias": ",".join(f"{name}:{count}" for name, count in primary),
            "models": sorted({aliases.get(name, "unknown") for name, _ in primary}),
        }
        if not primary:
            row["status"] = "only_audio_alias"
        else:
            blocked = []
            for name, _ in primary:
                model = aliases.get(name)
                if model is None:
                    blocked.append(f"{name}: alias is not defined in the supplied Nova configuration")
                elif model not in ready:
                    blocked.append(f"{name}: no host report carries model {model}")
                elif not ready[model]:
                    not_ready = [h for h in hosts[model] if reports[h]["models"].get(model) is not True]
                    blocked.append(f"{name}: model {model} not ready on {', '.join(not_ready)}")
            if blocked:
                row.update(status="blocked", blocked=blocked)
            elif models is not None and not set(row["models"]) <= set(models):
                row["status"] = "not_selected"
            elif row["managed"]:
                row["status"] = "admin_profile_save_required"
            else:
                row["status"] = "would_update"
        rows.append(row)
    return {
        "models": {model: {"ready": ready[model], "hosts": hosts[model]} for model in sorted(ready)},
        "flavors": sorted(rows, key=lambda row: row["name"]),
    }


def _openstack(run, *args) -> str:
    return run(["openstack", *args])


def _read_alias(run, flavor_id: str) -> str:
    data = json.loads(_openstack(run, "flavor", "show", flavor_id, "-f", "json", "-c", "properties"))
    return parse_properties(data.get("properties")).get(ALIAS_SPEC, "")


def apply_plan(result: dict, run, backup_path: Path) -> list[dict]:
    """Edit manual flavors flagged ``would_update``; the backup is written before the first edit."""
    targets = [row for row in result["flavors"] if row["status"] == "would_update"]
    backup = [{"id": row["id"], "name": row["name"], "old_alias": row["old_alias"], "new_alias": row["new_alias"]} for row in targets]
    backup_path.write_text(json.dumps(backup, indent=2), encoding="utf-8")
    for item in backup:
        current = _read_alias(run, item["id"])
        if current != item["old_alias"]:
            raise GateError(f"{item['name']}: alias changed since the plan ({current!r}); rerun the plan")
    done = []
    for item in backup:
        _openstack(run, "flavor", "set", "--property", f"{ALIAS_SPEC}={item['new_alias']}", item["id"])
        after = _read_alias(run, item["id"])
        if after != item["new_alias"]:
            raise GateError(f"{item['name']}: read-back returned {after!r}; restore with the backup file")
        done.append(item)
    return done


def restore_backup(backup_path: Path, run) -> list[dict]:
    backup = json.loads(backup_path.read_text(encoding="utf-8"))
    for item in backup:
        _openstack(run, "flavor", "set", "--property", f"{ALIAS_SPEC}={item['old_alias']}", item["id"])
        if _read_alias(run, item["id"]) != item["old_alias"]:
            raise GateError(f"{item['name']}: restore read-back mismatch")
    return backup


def _run(command: list[str]) -> str:
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def live_flavors(run) -> list[dict]:
    """Afterglow-managed GPU flavors are private, so --all is required to see them."""
    return json.loads(run(["openstack", "flavor", "list", "--all", "--long", "-f", "json"]))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["plan", "apply", "restore"])
    parser.add_argument("--reports", type=Path, help="directory with one <host>.json preflight report per host")
    parser.add_argument("--hosts", type=Path, help="file listing every compute host, one per line")
    parser.add_argument("--aliases", type=Path, nargs="+", help="nova.conf files containing alias = {...} lines")
    parser.add_argument("--flavors", type=Path, help="JSON from `openstack flavor list --long -f json` (default: query live)")
    parser.add_argument("--max-age-hours", type=float, default=6.0)
    parser.add_argument("--backup", type=Path, help="backup file written by apply and read by restore")
    parser.add_argument("--models", nargs="+", metavar="VENDOR:PRODUCT", help="only edit flavors whose GPU models are all listed (models that are not ready stay blocked)")
    args = parser.parse_args(argv)
    try:
        if args.command == "restore":
            if args.backup is None:
                parser.error("restore needs --backup")
            for item in restore_backup(args.backup, _run):
                print(f"restored {item['name']} -> {item['old_alias']}")
            return 0
        for required in ("reports", "hosts", "aliases"):
            if getattr(args, required) is None:
                parser.error(f"{args.command} needs --{required}")
        hosts = [line.strip() for line in args.hosts.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]
        reports = load_reports(args.reports, hosts, now=datetime.now(timezone.utc), max_age=timedelta(hours=args.max_age_hours))
        flavors = json.loads(args.flavors.read_text(encoding="utf-8")) if args.flavors else live_flavors(_run)
        result = plan(flavors, read_aliases(args.aliases), reports, args.models)
        if args.command == "plan":
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0
        if args.backup is None:
            parser.error("apply needs --backup")
        for item in apply_plan(result, _run, args.backup):
            print(f"updated {item['name']}: {item['old_alias']} -> {item['new_alias']}")
        return 0
    except (GateError, OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"gpu_flavor_audio_alias: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
