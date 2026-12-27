"""Repository analyses of managers: limits, cache, and the exact description that a guest gets.

Only managers of the domain start a fetch. A person with a booking can name an address in a request, but nothing
contacts it until a manager looks at the request.
"""

import base64
import hashlib
import json
from datetime import timedelta
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, func, select

from app.models.gpu_package_request import GpuPackageRepositoryAnalysis as Analysis
from app.models.gpu_package_request import GpuResidentPackageInventory as Inventory
from app.models.gpu_resident_package import GpuResidentPackageOperation as Operation
from app.services import (
    apt_repository_analysis,
    gpu_resident,
    gpu_resident_package_guest,
    gpu_resident_package_inventory,
    gpu_resident_resize,
    identity_roles,
)
from app.services import gpu_reservations as base

PREFIX = "gpu_resident_packages_"
MAX_PACKAGES = 32
# Fetches of one person. Answers from the cache do not count.
PER_HOUR = 30
CACHED = timedelta(hours=1)
USABLE = timedelta(hours=2)
KEPT = timedelta(days=7)
PRIORITIES = {"low": gpu_resident_package_guest.LOW, "normal": gpu_resident_package_guest.NORMAL}


def error(code: str, status: int = 409) -> HTTPException:
    return HTTPException(status, PREFIX + code)


def package_specs(value: list[str]) -> list[str]:
    """Shared by every request that names packages."""
    if not all(map(gpu_resident_package_guest.valid_spec, value)):
        raise ValueError("invalid package name")
    names = [item.partition("=")[0] for item in value]
    if len(set(names)) != len(names):
        raise ValueError("a package is named twice")
    return value


class RepositoryAddress(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: str = Field(min_length=3, max_length=500)
    suite: str = Field(default="", max_length=100)
    parts: list[str] = Field(default_factory=list, max_length=apt_repository_analysis.MAX_COMPONENTS)
    key_url: str = Field(default="", max_length=500)

    def canonical(self) -> dict:
        """What is stored and compared. Raises 422 for an address that is never fetched."""
        try:
            address = apt_repository_analysis.parse_address(self.address, self.suite.strip(), tuple(self.parts))
            key_url = apt_repository_analysis.https_url(self.key_url.strip()) if self.key_url.strip() else ""
        except apt_repository_analysis.Refused as exc:
            raise error(str(exc), 422) from None
        return {
            "kind": address.kind,
            "value": address.value,
            "suite": address.suite,
            "parts": list(address.parts),
            "key_url": key_url if address.kind == "https" else "",
        }


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resident_id: UUID
    repository: RepositoryAddress
    packages: list[str] = Field(default_factory=list, max_length=MAX_PACKAGES)
    refresh: bool = False

    _specs = field_validator("packages")(package_specs)


def person_lock(user: str) -> str:
    return "package-person:" + hashlib.sha256(user.encode()).hexdigest()[:40]


def dto(row: Analysis, *, cached: bool) -> dict:
    return {
        "id": row.id,
        "resident_id": row.resident_id,
        "cached": cached,
        "created_at": base._iso(row.created_at),
        **{key: value for key, value in row.data.items() if key != "pin"},
    }


async def target(session, resident_id: str) -> tuple[Inventory, apt_repository_analysis.Target]:
    """The system of the instance as its last check reported it."""
    inventory = await session.get(Inventory, resident_id)
    operation = await session.get(Operation, inventory.operation_id) if inventory else None
    os = ((operation.report if operation else None) or {}).get("os") or {}
    if inventory is None or not inventory.data.get("architecture"):
        raise error("not_checked")
    codename = inventory.data["codename"] or apt_repository_analysis.CODENAMES.get(
        (os.get("id"), os.get("version")), ""
    )
    versions = {name: key for key, name in apt_repository_analysis.CODENAMES.items()}
    system, version = versions.get(codename, (os.get("id", ""), os.get("version", "")))
    if system not in {"ubuntu", "debian"} or not codename:
        raise error("unsupported")
    return inventory, apt_repository_analysis.Target(system, version, codename, inventory.data["architecture"])


@identity_roles._complete_mutation
async def analyse(principal, request: AnalysisRequest) -> dict:
    _, domain, user = gpu_resident._scope(principal)
    resident_id = str(request.resident_id)
    place = request.repository.canonical()
    names = sorted({item.partition("=")[0].partition(":")[0] for item in request.packages})
    now = base._db_time(base._clock())
    async with base._storage() as session:
        await base._lock_profiles(session, domain, {person_lock(user)})
        await gpu_resident_resize._resident(session, domain, resident_id)
        inventory, system = await target(session, resident_id)
        subject = hashlib.sha256(
            json.dumps([place, names, inventory.operation_id], sort_keys=True).encode()
        ).hexdigest()
        if not request.refresh:
            cached = await session.scalar(
                select(Analysis)
                .where(
                    Analysis.resident_id == resident_id,
                    Analysis.subject == subject,
                    Analysis.data.is_not(None),
                    Analysis.created_at > now - CACHED,
                )
                .order_by(Analysis.created_at.desc())
                .limit(1)
            )
            if cached is not None:
                return dto(cached, cached=True)
        used = await session.scalar(
            select(func.count())
            .select_from(Analysis)
            .where(Analysis.actor_id == user, Analysis.created_at > now - timedelta(hours=1))
        )
        if used >= PER_HOUR:
            raise error("analysis_limit", 429)
        await session.execute(delete(Analysis).where(Analysis.domain_id == domain, Analysis.created_at < now - KEPT))
        # Counted before the fetch, so that many at once cannot pass the limit.
        row = Analysis(
            id=str(uuid4()),
            resident_id=resident_id,
            domain_id=domain,
            actor_id=user,
            subject=subject,
            error_code=PREFIX + "analysis_running",
            created_at=now,
        )
        session.add(row)
        await session.commit()
    installed = gpu_resident_package_inventory.rows(inventory.installed)
    code = data = keyring = None
    try:
        data, keyring = await apt_repository_analysis.analyse(
            apt_repository_analysis.Address(place["kind"], place["value"], place["suite"], tuple(place["parts"])),
            system,
            names,
            installed,
            key_url=place["key_url"],
        )
        data["place"] = place
    except apt_repository_analysis.Refused as exc:
        code = str(exc)
    async with base._storage() as session:
        row = await session.get(Analysis, row.id, with_for_update=True)
        if row is None:  # The instance was removed meanwhile.
            raise error("not_found", 404)
        row.data, row.key_data, row.error_code = data, keyring, PREFIX + code if code else None
        await session.commit()
        if code:
            raise error(code)
        return dto(row, cached=False)


def describe(data: dict, key: bytes, priority: str) -> dict:
    """What ``gpu_resident_package_guest`` needs, and what an approval is bound to."""
    return {
        "name": data["name"],
        "title": data["title"],
        "uri": data["uri"],
        "suite": data["suite"],
        "parts": ",".join(data["parts"]) if data["parts"] and not data["suite"].endswith("/") else "-",
        "pin": data["pin"],
        "priority": PRIORITIES[priority],
        "signer": data["signer"],
        "fingerprints": [item["fingerprint"] for item in data["keys"]],
        "key_sha256": hashlib.sha256(key).hexdigest(),
        "key": base64.b64encode(key).decode(),
        "place": data.get("place"),
    }


async def for_guest(session, domain: str, resident_id: str, analysis_id: str, priority: str, now) -> dict:
    """The repository exactly as it was analysed, with the bytes of its key."""
    row = await session.get(Analysis, analysis_id)
    if row is None or (row.domain_id, row.resident_id) != (domain, resident_id) or row.data is None:
        raise error("analysis_required")
    if row.created_at <= now - USABLE:
        raise error("analysis_required")
    data = row.data
    if not data["usable"] or not row.key_data:
        raise error("repository_unusable")
    repository = {"analysis_id": row.id, **describe(data, row.key_data, priority)}
    if not gpu_resident_package_guest.valid_repository(repository):
        raise error("repository_unusable")
    inventory = await session.get(Inventory, resident_id)
    for source in inventory.data["sources"] if inventory else []:
        # The same archive twice makes apt complain, or fail when the keys differ.
        if (
            source["uri"].rstrip("/") == repository["uri"]
            and source["enabled"]
            and not source.get("managed")
            and any(
                (item["name"].rstrip("/") or "/") == (repository["suite"].rstrip("/") or "/")
                for item in source["suites"]
            )
        ):
            raise error("repository_exists")
    return repository


def public(repository: dict | None) -> dict | None:
    """Without the key and the internal names."""
    if not repository:
        return None
    return {
        **{key: repository[key] for key in ("name", "title", "uri", "suite", "signer", "fingerprints", "analysis_id")},
        **{key: repository[key] for key in ("template_id", "template_version", "architectures") if key in repository},
        "parts": [] if repository["parts"] == "-" else repository["parts"].split(","),
        "priority": "low" if repository["priority"] == gpu_resident_package_guest.LOW else "normal",
    }
