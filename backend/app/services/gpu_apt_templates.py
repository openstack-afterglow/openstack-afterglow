"""System administrator publication and immutable apt recipe resolution."""

import base64
import hashlib
import re
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import func, select

from app.models.gpu_apt_template import GpuAptTemplateVersion as Version
from app.services import apt_formats, identity_roles
from app.services import apt_repository_analysis as analysis
from app.services import gpu_package_repositories as repositories
from app.services import gpu_reservations as base
from app.services import gpu_resident_package_guest as guest

error = repositories.error
COMPONENT = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,49}$")]
SUITE = Annotated[str, StringConstraints(pattern=r"^(?:\{codename\}|[a-zA-Z0-9])[a-zA-Z0-9._~-]{0,59}$")]
ARCH = Annotated[str, StringConstraints(pattern=r"^(?:\{arch\}|[a-z0-9][a-z0-9-]{1,19})$")]
RELEASE = Annotated[str, StringConstraints(pattern=r"^(?:ubuntu|debian):[0-9]{1,3}(?:\.[0-9]{1,3}){0,2}$")]
DOCKER = {
    "name": "Docker Engine",
    "description": "Docker Engine from Docker’s Ubuntu repository",
    "uri": "https://download.docker.com/linux/ubuntu",
    "key_url": "https://download.docker.com/linux/ubuntu/gpg",
    "suites": ["{codename}"],
    "components": ["stable"],
    "architectures": ["{arch}"],
    "releases": ["ubuntu:22.04", "ubuntu:24.04", "ubuntu:26.04"],
    "packages": [
        "ca-certificates",
        "curl",
        "docker-ce",
        "docker-ce-cli",
        "containerd.io",
        "docker-buildx-plugin",
        "docker-compose-plugin",
    ],
}


class Recipe(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=1000)
    uri: str = Field(max_length=300)
    key_url: str = Field(max_length=300)
    suites: list[SUITE] = Field(min_length=1, max_length=8)
    components: list[COMPONENT] = Field(min_length=1, max_length=8)
    architectures: list[ARCH] = Field(min_length=1, max_length=8)
    releases: list[RELEASE] = Field(min_length=1, max_length=24)
    packages: list[str] = Field(min_length=1, max_length=20)

    _packages = field_validator("packages")(repositories.package_specs)

    @field_validator("name", "description")
    @classmethod
    def text(cls, value):
        if apt_formats.plain(value, 1000) != value:
            raise ValueError("invalid text")
        return value

    @field_validator("suites", "components", "architectures", "releases")
    @classmethod
    def unique(cls, value):
        return list(dict.fromkeys(value))

    @field_validator("uri", "key_url")
    @classmethod
    def https(cls, value):
        try:
            url = analysis.https_url(value)
        except analysis.Refused as exc:
            raise ValueError("public HTTPS URL required") from exc
        if not re.fullmatch(guest.REPOSITORY_URI, url):
            raise ValueError("unsupported HTTPS URL")
        return url


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    version: int = Field(ge=1, le=2147483647)


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fingerprint: str = Field(pattern=r"^[A-F0-9]{40}$")


def dto(row, *, admin=False):
    result = {
        "id": row.template_id,
        "version": row.version,
        **row.recipe,
        "fingerprint": row.fingerprint,
        "confirmed_at": base._iso(row.confirmed_at),
    }
    if admin:
        result.update(created_at=base._iso(row.created_at), created_by=row.created_by, confirmed_by=row.confirmed_by)
    return result


def _admin(principal):
    if principal.get("_live_system_admin") is not True:
        raise error("system_admin_required", 403)
    return principal["user_id"]


async def listing(*, principal=None, offset=0):
    admin = principal is not None
    if admin:
        _admin(principal)
    async with base._storage() as session:
        stmt = select(Version)
        if not admin:
            published = (
                select(Version.template_id.label("id"), func.max(Version.version).label("version"))
                .where(Version.confirmed_at.is_not(None))
                .group_by(Version.template_id)
                .subquery()
            )
            stmt = stmt.join(
                published, (Version.template_id == published.c.id) & (Version.version == published.c.version)
            )
        rows = (
            await session.scalars(stmt.order_by(Version.template_id, Version.version.desc()).offset(offset).limit(51))
        ).all()
        return {
            "items": [dto(row, admin=admin) for row in rows[:50]],
            "next_offset": offset + 50 if len(rows) > 50 else None,
        }


async def _latest(session, template_id, *, published=False, lock=False):
    stmt = select(Version).where(Version.template_id == template_id)
    if published:
        stmt = stmt.where(Version.confirmed_at.is_not(None))
    stmt = stmt.order_by(Version.version.desc()).limit(1)
    return await session.scalar(stmt.with_for_update() if lock else stmt)


@identity_roles._complete_mutation
async def draft(principal, recipe: Recipe, template_id=None):
    actor = _admin(principal)
    try:
        raw = await analysis.Fetcher().get(recipe.key_url, guest.MAX_KEY - 1)
        key = apt_formats.dearmor(raw or b"")
        keys = apt_formats.keys(key)
        if len(keys) != 1 or not 0 < len(key) < guest.MAX_KEY:
            raise apt_formats.Invalid("one public primary key required")
    except (analysis.Refused, apt_formats.Invalid, OverflowError):
        raise error("template_key_invalid", 422) from None
    async with base._storage() as session:
        version = 1
        if template_id:
            # All revision and confirmation transactions take the same permanent anchor lock.
            anchor = await session.get(Version, (template_id, 1), with_for_update=True)
            if anchor is None:
                raise error("not_found", 404)
            version = (await _latest(session, template_id, lock=True)).version + 1
        row = Version(
            template_id=template_id or str(uuid4()),
            version=version,
            recipe=recipe.model_dump(),
            key_data=key,
            fingerprint=keys[0]["fingerprint"],
            created_by=actor,
            created_at=base._db_time(base._clock()),
        )
        session.add(row)
        result = dto(row, admin=True)
        await session.commit()
    return result


@identity_roles._complete_mutation
async def confirm(principal, template_id, version, fingerprint):
    actor = _admin(principal)
    async with base._storage() as session:
        if await session.get(Version, (template_id, 1), with_for_update=True) is None:
            raise error("not_found", 404)
        row = await _latest(session, template_id, lock=True)
        if row.version != version or row.fingerprint != fingerprint:
            raise error("template_changed")
        if row.confirmed_at is None:
            row.confirmed_by = actor
            row.confirmed_at = base._db_time(base._clock())
        result = dto(row, admin=True)
        await session.commit()
    return result


async def approved(session, template_id, version):
    row = await _latest(session, template_id, published=True)
    if row is None or row.version != version:
        raise error("template_changed")
    return row


def source_name(template_id):
    return f"tpl-{template_id}"


async def for_guest(session, resident_id, template_id, version):
    row = await approved(session, template_id, version)
    _, target = await repositories.target(session, resident_id)
    recipe = row.recipe
    release = f"{target.os}:{target.version}"
    architectures = list(dict.fromkeys(arch.replace("{arch}", target.architecture) for arch in recipe["architectures"]))
    if release not in recipe["releases"] or target.architecture not in architectures:
        raise error("template_unsupported")
    suites = list(dict.fromkeys(suite.replace("{codename}", target.codename) for suite in recipe["suites"]))
    repository = {
        "name": source_name(template_id),
        "title": recipe["name"],
        "uri": recipe["uri"],
        "suite": ",".join(suites),
        "parts": ",".join(recipe["components"]),
        "pin": "host",
        "priority": guest.LOW,
        "signer": row.fingerprint,
        "fingerprints": [row.fingerprint],
        "analysis_id": None,
        "key_sha256": hashlib.sha256(row.key_data).hexdigest(),
        "key": base64.b64encode(row.key_data).decode(),
        "template_id": template_id,
        "template_version": version,
        "architectures": ",".join(architectures),
        "release": release,
        "codename": target.codename,
        "architecture": target.architecture,
    }
    if not guest.valid_repository(repository):
        raise error("template_unsupported")
    return recipe["packages"], repository
