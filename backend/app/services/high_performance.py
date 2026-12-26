"""What a high-performance system without a GPU is, and that it is booked instead of created like any other instance.

``qualifies`` is the only place that knows the rule: no GPU, at least ``min_vcpus`` vCPUs and more than
``over_ram_gib`` GiB of memory. The API tells clients the outcome for each flavor; they never compute it themselves.

A GPU flavor is not covered here. It is governed by GPU quotas and pools and can still be created the ordinary way.

Every path on which a person chooses the flavor of a new or resized server calls ``require_ordinary``. Servers that
Afterglow or one of its services creates for itself do not pass through those paths; ``tests/test_high_performance.py``
lists every call that creates or resizes a server and fails when a new one appears.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException

from app.models.gpu_reservations import MAX_RESERVATION_DURATION
from app.services.gpu_inventory import is_gpu_flavor

_logger = logging.getLogger(__name__)

MIN_VCPUS = "compute.hpc_min_vcpus"
OVER_RAM_GIB = "compute.hpc_over_ram_gib"
ENFORCE = "compute.hpc_require_reservation"

REQUIRED = "high_performance_reservation_required"
ADMIN_ONLY = "high_performance_exception_admin_only"
UNRECORDED = "high_performance_exception_not_recorded"
EXCEPTION_ACTION = "instance.high_performance_exception"
MAX_HOURS = int(MAX_RESERVATION_DURATION.total_seconds() // 3600)


@dataclass(frozen=True)
class Policy:
    min_vcpus: int = 12
    over_ram_gib: int = 32
    enforced: bool = True

    def public(self) -> dict[str, Any]:
        return {
            "min_vcpus": self.min_vcpus,
            "over_ram_gib": self.over_ram_gib,
            "enforced": self.enforced,
            "max_hours": MAX_HOURS,
        }


DEFAULT = Policy()
_last_known = DEFAULT


async def load_policy() -> Policy:
    """The administrator's settings. During a database outage the last ones this process read stay in effect."""
    global _last_known
    from app.database import is_db_configured
    from app.services import resource_policy_store as store

    if not is_db_configured():
        return DEFAULT
    try:
        values = await store.get_runtime_settings((MIN_VCPUS, OVER_RAM_GIB, ENFORCE))
    except Exception:
        _logger.warning("high-performance settings are unavailable; the last known ones stay in effect", exc_info=True)
        return _last_known
    _last_known = Policy(
        min_vcpus=values.get(MIN_VCPUS, DEFAULT.min_vcpus),
        over_ram_gib=values.get(OVER_RAM_GIB, DEFAULT.over_ram_gib),
        enforced=values.get(ENFORCE, DEFAULT.enforced),
    )
    return _last_known


def _field(flavor: Any, name: str) -> Any:
    return flavor.get(name) if isinstance(flavor, dict) else getattr(flavor, name, None)


def _size(flavor: Any) -> tuple[int, int]:
    vcpus, ram = _field(flavor, "vcpus"), _field(flavor, "ram")
    return vcpus if type(vcpus) is int else 0, ram if type(ram) is int else 0


def qualifies(flavor: Any, policy: Policy) -> bool:
    """The rule. ``ram`` of a flavor is in MiB."""
    vcpus, ram_mb = _size(flavor)
    return vcpus >= policy.min_vcpus and ram_mb > policy.over_ram_gib * 1024 and not is_gpu_flavor(flavor)


def reservation_required(flavor: Any, policy: Policy, *, current: Any | None = None) -> bool:
    """Whether the ordinary way is closed. ``current`` is the flavor that a resize replaces; going down stays open."""
    if not policy.enforced or not qualifies(flavor, policy):
        return False
    if current is None:
        return True
    return any(new > old for new, old in zip(_size(flavor), _size(current), strict=True))


def describe(flavor: Any, policy: Policy, *, current: Any | None = None) -> dict[str, bool]:
    """The outcome of the rule as it is shown on every flavor in the API."""
    return {
        "high_performance": qualifies(flavor, policy),
        "reservation_required": reservation_required(flavor, policy, current=current),
    }


def guidance(flavor: Any, policy: Policy) -> str:
    vcpus, ram_mb = _size(flavor)
    return (
        f"이 사양({vcpus} vCPU, 메모리 {ram_mb / 1024:g} GiB)은 고성능 컴퓨팅에 해당하므로 일반 인스턴스로 만들거나 늘릴 수 없습니다. "
        f"컴퓨트 > 고성능 컴퓨팅 예약에서 최대 {MAX_HOURS}시간까지 예약해 사용하세요. "
        "계속 실행해야 하는 서비스는 도메인 매니저에게 상주 인스턴스를 요청하거나, "
        f"{policy.min_vcpus} vCPU 미만이거나 메모리가 {policy.over_ram_gib} GiB 이하인 플레이버를 선택하세요."
    )


def guidance_en(flavor: Any, policy: Policy) -> str:
    vcpus, ram_mb = _size(flavor)
    return (
        f"This size ({vcpus} vCPU, {ram_mb / 1024:g} GiB memory) is high-performance computing and must be booked at "
        f"Compute > High-performance computing reservations, for up to {MAX_HOURS} hours. For a service that must run "
        "permanently, ask the domain manager for a resident instance, or choose a flavor with fewer than "
        f"{policy.min_vcpus} vCPU or at most {policy.over_ram_gib} GiB of memory."
    )


def refusal(flavor: Any, policy: Policy) -> HTTPException:
    return HTTPException(
        409, {"code": REQUIRED, "message": guidance(flavor, policy), "high_performance": policy.public()}
    )


async def refused_text(flavor: Any, *, current: Any | None = None) -> str | None:
    """For callers without HTTP answers and without exceptions for administrators, such as MCP tools."""
    policy = await load_policy()
    return guidance_en(flavor, policy) if reservation_required(flavor, policy, current=current) else None


async def require_ordinary(
    principal: dict,
    project_id: str,
    flavor: Any,
    *,
    current: Any | None = None,
    reason: str | None = None,
    resource_id: str | None = None,
    resource_name: str | None = None,
) -> None:
    """Refuse a server that has to be booked, before anything is created.

    A system administrator may go on with a reason. It is stored in the activity log first; without that record there is
    no exception.
    """
    if reason is not None and principal.get("is_system_admin") is not True:
        raise HTTPException(403, {"code": ADMIN_ONLY, "message": "예외 사유는 시스템 관리자만 지정할 수 있습니다."})
    policy = await load_policy()
    if not reservation_required(flavor, policy, current=current):
        return
    if reason is None:
        raise refusal(flavor, policy)
    from app.services import activity

    vcpus, ram_mb = _size(flavor)
    try:
        await activity.record_separately(
            project_id=project_id,
            user_id=str(principal.get("user_id") or ""),
            username=str(principal.get("username") or ""),
            resource_type="instance",
            action=EXCEPTION_ACTION,
            status="success",
            resource_id=resource_id,
            resource_name=resource_name,
            extra={
                "reason": reason,
                "flavor_id": _field(flavor, "id"),
                "flavor_name": _field(flavor, "name"),
                "vcpus": vcpus,
                "ram_mb": ram_mb,
                "operation": "create" if current is None else "resize",
            },
        )
    except activity.ActivityNotRecorded as exc:
        error = HTTPException(
            503, {"code": UNRECORDED, "message": "예외 사유를 활동 기록에 남기지 못해 요청을 처리하지 않았습니다."}
        )
        error._afterglow_safe_public_detail = True
        raise error from exc
