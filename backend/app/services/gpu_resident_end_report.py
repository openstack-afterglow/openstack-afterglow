"""Validate the one bounded, versioned reply from the pinned guest management command."""

import json
import re

_ISSUES = frozenset(
    {
        "account_cleanup_incomplete",
        "booked_gpu_busy",
        "booking_uid_active",
        "container_scan_incomplete",
        "gpu_scan_incomplete",
        "process_scan_incomplete",
        "rootful_container_unattributed",
        "rootless_cleanup_incomplete",
        "system_unit_active",
        "system_unit_scan_incomplete",
    }
)
_NAME = re.compile(r"[a-zA-Z0-9_ .:+@?-]{1,15}")


def parse(output: bytes) -> dict | None:
    if len(output) > 12_288 or not output.startswith(b"end ") or output.count(b"\n") != 1:
        return None
    try:
        report = json.loads(output[4:])
    except (ValueError, RecursionError):
        return None
    if not isinstance(report, dict) or report.keys() - {"rootless"} != {
        "clean",
        "found",
        "cleared",
        "remaining",
        "remaining_count",
        "issues",
    }:
        return None
    if "rootless" in report and report["rootless"] != "stopped":
        return None
    issues = report["issues"]
    if (
        not isinstance(issues, list)
        or len(issues) > len(_ISSUES)
        or any(not isinstance(issue, str) or issue not in _ISSUES for issue in issues)
    ):
        return None
    for key in ("found", "cleared", "remaining"):
        entries = report[key]
        if not isinstance(entries, list) or len(entries) > 64:
            return None
        for entry in entries:
            if not isinstance(entry, dict) or entry.keys() != {"pid", "name"}:
                return None
            if (
                type(entry["pid"]) is not int
                or not 0 < entry["pid"] < 2**31
                or not isinstance(entry["name"], str)
                or not _NAME.fullmatch(entry["name"])
            ):
                return None
    count = report["remaining_count"]
    if type(count) is not int or not 0 <= count < 2**31 or min(64, count) != len(report["remaining"]):
        return None
    if report["clean"] is not (not issues and count == 0):
        return None
    return report
