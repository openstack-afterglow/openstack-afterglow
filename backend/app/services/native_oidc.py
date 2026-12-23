"""Explicit, digest-pinned native federation; Keystone owns users and grants.

Only operator registry providers with native_mapping opt-in use this path. The
operator's mapping document stays pinned by digest and is never rewritten. The
only native write is the exact per-account local rule of an administrator-approved
signup: those rules are recorded in SQL, placed before the operator document and
restored when Keystone loses them. Normal account entry is unchanged.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from dataclasses import dataclass
from string import Formatter
from types import SimpleNamespace
from urllib.parse import quote

logger = logging.getLogger(__name__)

MODE = "ephemeral"
SUPPORTED_SCHEMAS = ("2.0",)
MAX_MANAGED_RULES = 2000
_EMAIL_ATTRIBUTE = "OIDC-email"
_VERIFIED_ATTRIBUTE = "OIDC-email_verified"


def _field(value, name, default=None):
    from app.services.identity_roles import _field as field

    return field(value, name, default)


def _require(value, message):
    from app.services.domain_auth import DomainAuthUnavailable

    if not value:
        raise DomainAuthUnavailable(message, code="native_mapping_unsafe")


@dataclass(frozen=True)
class NativeMapping:
    provider_id: str
    issuer: str
    client_id: str
    idp_id: str
    protocol_id: str
    mapping_id: str
    sha256: str
    account_domain_id: str
    personal_domain_id: str
    project_template: str = ""


def _configured():
    """Trusted registry only, without discovery or implicit provider enrollment."""
    from app.services import domain_auth as svc

    auth = getattr(svc.get_settings(), "auth", None)
    for key, provider in getattr(auth, "providers", {}).items():
        pin = getattr(provider, "native_mapping", None)
        if (
            not provider.enabled
            or pin is None
            or pin.mode != MODE
            or provider.kind != "oidc"
            or provider.federation_token_type != "id_token"
            or getattr(provider, "organization", None) is not None
        ):
            continue
        yield NativeMapping(
            provider_id=svc._CONFIG_PROVIDER_PREFIX + key,
            issuer=provider.issuer_url,
            client_id=provider.client_id,
            idp_id=provider.keystone_idp_id,
            protocol_id=provider.keystone_protocol_id,
            mapping_id=pin.mapping_id,
            sha256=pin.sha256,
            account_domain_id=pin.account_domain_id,
            personal_domain_id=pin.personal_domain_id,
        )


def configured(row):
    """Return this exact opted-in registry descriptor, never a SQL provider."""
    pin = getattr(row, "_native_mapping", None)
    if pin is None:
        return None
    for descriptor in _configured():
        if (
            row.id == descriptor.provider_id
            and row.kind == "oidc"
            and row.issuer_url == descriptor.issuer
            and row.client_id == descriptor.client_id
            and row.keystone_idp_id == descriptor.idp_id
            and row.keystone_protocol_id == descriptor.protocol_id
            and row.federation_token_type == "id_token"
            and getattr(row, "_organization", None) is None
            and pin.mode == MODE
            and pin.mapping_id == descriptor.mapping_id
            and pin.sha256 == descriptor.sha256
            and pin.account_domain_id == descriptor.account_domain_id
            and pin.personal_domain_id == descriptor.personal_domain_id
        ):
            return descriptor
    _require(False, "Native provider configuration changed")


def _digest(schema_version, rules):
    try:
        document = {"schema_version": schema_version, "rules": rules}
        return hashlib.sha256(json.dumps(document, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    except (TypeError, ValueError):
        return None


def _managed_rule(rule, descriptor):
    """Only the exact shape Afterglow writes: one verified email set to one local Accounts name."""
    if not isinstance(rule, dict) or set(rule) != {"local", "remote"}:
        return False
    local, remote = rule["local"], rule["remote"]
    if not isinstance(local, list) or len(local) != 1 or not isinstance(local[0], dict) or set(local[0]) != {"user"}:
        return False
    user = local[0]["user"]
    if (
        not isinstance(user, dict)
        or set(user) != {"name", "type", "domain"}
        or user["type"] != "local"
        or user["domain"] != {"id": descriptor.account_domain_id}
        or not isinstance(user["name"], str)
        or not user["name"]
        or "{" in user["name"]
        or "}" in user["name"]
    ):
        return False
    if not isinstance(remote, list) or not 1 <= len(remote) <= 2 or any(not isinstance(v, dict) for v in remote):
        return False
    emails = remote[0]
    if (
        set(emails) != {"type", "any_one_of"}
        or emails["type"] != _EMAIL_ATTRIBUTE
        or not isinstance(emails["any_one_of"], list)
        or not 1 <= len(emails["any_one_of"]) <= 3
        or any(not isinstance(v, str) or "@" not in v for v in emails["any_one_of"])
        or len({v.casefold() for v in emails["any_one_of"]}) != 1
    ):
        return False
    return len(remote) == 1 or (
        set(remote[1]) == {"type", "any_one_of"}
        and remote[1]["type"] == _VERIFIED_ATTRIBUTE
        and isinstance(remote[1]["any_one_of"], list)
        and all(isinstance(v, str) for v in remote[1]["any_one_of"])
    )


def split_mapping(mapping, descriptor):
    """Return (managed prefix, operator rules) when the operator part still equals the pin.

    The pin stays strict: only leading rules of the exact managed shape may sit
    before the unchanged operator document. Any other difference returns None.
    """
    rules, version = _field(mapping, "rules"), _field(mapping, "schema_version")
    if (
        _field(mapping, "id") != descriptor.mapping_id
        or version not in SUPPORTED_SCHEMAS
        or not isinstance(rules, list)
    ):
        return None
    leading = 0
    while leading < min(len(rules), MAX_MANAGED_RULES) and _managed_rule(rules[leading], descriptor):
        leading += 1
    # An operator document may itself begin with rules of the managed shape.
    for cut in range(leading, -1, -1):
        if _digest(version, rules[cut:]) == descriptor.sha256:
            return rules[:cut], rules[cut:]
    return None


def mapping_matches(mapping, descriptor):
    return split_mapping(mapping, descriptor) is not None


def managed_rule(descriptor, operator_rules, *, username, emails):
    """The exact local rule for one approved account; mirrors the operator's verified-email fence."""
    remote = [{"type": _EMAIL_ATTRIBUTE, "any_one_of": list(dict.fromkeys(emails))}]
    fences = [
        value
        for rule in operator_rules
        if isinstance(rule, dict)
        for value in (rule.get("remote") or [])
        if isinstance(value, dict) and value.get("type") == _VERIFIED_ATTRIBUTE
    ]
    if fences and all(value == fences[0] for value in fences) and set(fences[0]) == {"type", "any_one_of"}:
        remote.append(json.loads(json.dumps(fences[0])))
    rule = {
        "local": [{"user": {"name": username, "type": "local", "domain": {"id": descriptor.account_domain_id}}}],
        "remote": remote,
    }
    _require(_managed_rule(rule, descriptor), "Native account rule is invalid")
    return rule


def _mapping_document(ks, descriptor):
    mapping = ks.federation.mappings.get(descriptor.mapping_id)
    parts = split_mapping(mapping, descriptor)
    _require(parts is not None, "Native federation configuration changed")
    return _field(mapping, "schema_version"), parts[0], parts[1]


def _write_rules(ks, descriptor, schema_version, rules):
    # Keystone validates a PATCH by the schema version in its body.
    ks.federation.mappings.update(descriptor.mapping_id, rules=rules, schema_version=schema_version)


async def recorded_rules(descriptor, *, session=None):
    """Rules Afterglow recorded for this mapping, in the order they are written."""
    from sqlalchemy import select
    from sqlalchemy.exc import SQLAlchemyError

    from app.models.enrollment_policy import NativeMappingRule
    from app.services import domain_auth as svc

    query = (
        select(NativeMappingRule)
        .where(NativeMappingRule.mapping_id == descriptor.mapping_id)
        .order_by(NativeMappingRule.id)
        .limit(MAX_MANAGED_RULES + 1)
    )
    try:
        if session is not None:
            rows = list((await session.execute(query)).scalars())
        else:
            async with svc._factory()() as owned:
                rows = list((await owned.execute(query)).scalars())
    except SQLAlchemyError:
        raise svc.DomainAuthUnavailable("Native account rules are unavailable", code="native_mapping_unsafe") from None
    _require(
        len(rows) <= MAX_MANAGED_RULES
        and all(row.provider_id == descriptor.provider_id and _managed_rule(row.rule, descriptor) for row in rows),
        "Recorded native account rules are invalid",
    )
    return rows


def _live_rules(rows, descriptor, ks, staged_user_id):
    """Recorded rules whose account still exists, enabled, under the recorded name."""
    if not rows:
        return []
    from app.services import account_identity

    users = {_field(user, "id"): user for user in account_identity._account_users(ks, descriptor.account_domain_id)}
    live = []
    for row in rows:
        user = users.get(row.user_id)
        if (
            user is not None
            and _field(user, "name") == row.username
            # The account being approved is linked while still disabled.
            and (_field(user, "enabled") is True or row.user_id == staged_user_id)
        ):
            live.append(row.rule)
        else:
            logger.warning("native mapping %s: account rule %s is withheld", descriptor.mapping_id, row.id)
    return live


async def reconcile(descriptor, *, ks, lease, session=None, staged_user_id=None):
    """Require pinned operator document + exactly the live recorded rules; restore missing ones.

    A rule is written only while its account exists, is enabled and keeps the recorded
    name: a local rule selects by name, so a deleted or renamed account's rule could
    hand the email to whoever holds that name next. Such rules are withheld (and
    removed from Keystone); the record stays until the account is retired.

    Kolla re-registers the operator's document on each Keystone reconfigure, which
    drops Afterglow's rules. Restoring is idempotent and runs under the identity
    graph lease. A leading rule that was never recorded is refused, not adopted.
    """
    rows = await recorded_rules(descriptor, session=session)
    try:
        wanted = await asyncio.to_thread(_live_rules, rows, descriptor, ks, staged_user_id)
    except Exception:
        _require(False, "Native account rule owners could not be read")
    version, managed, operator = await asyncio.to_thread(_mapping_document, ks, descriptor)
    if managed == wanted:
        return rows
    recorded = [row.rule for row in rows]
    _require(all(rule in recorded for rule in managed), "Native mapping contains an unrecorded account rule")
    from app.services import identity_roles

    logger.warning(
        "native mapping %s: writing %d recorded account rule(s); %d were present",
        descriptor.mapping_id,
        len(wanted),
        len(managed),
    )
    try:
        await identity_roles._write(lease, _write_rules, ks, descriptor, version, [*wanted, *operator])
        checked = await asyncio.to_thread(_mapping_document, ks, descriptor)
    except Exception as exc:
        from app.services.domain_auth import DomainAuthError

        if isinstance(exc, DomainAuthError):
            raise
        logger.warning("native account rule restore failed: %s", type(exc).__name__)
        _require(False, "Native account rules could not be restored")
    _require(checked[1] == wanted and checked[2] == operator, "Native account rule readback failed")
    await lease.assert_owned()
    return rows


def require_recorded_owner(rows, email, user_id):
    """A recorded rule authorizes only the account it was approved for."""
    key = (email or "").casefold()
    _require(
        all(row.user_id == user_id for row in rows if row.email == key),
        "Native account rule belongs to another account",
    )


async def unlink_account(descriptor, *, request_id, ks, lease, session):
    """Retire the rule of a deleted approved account: Keystone first, then the record.

    A crash in between leaves a recorded rule that the next reconcile restores,
    never an unrecorded rule that would refuse every native login.
    """
    from sqlalchemy import select

    from app.models.enrollment_policy import NativeMappingRule
    from app.services import identity_roles

    await reconcile(descriptor, ks=ks, lease=lease, session=session)
    rows = list(
        (
            await session.execute(
                select(NativeMappingRule).where(
                    NativeMappingRule.mapping_id == descriptor.mapping_id, NativeMappingRule.request_id == request_id
                )
            )
        ).scalars()
    )
    if not rows:
        return
    version, managed, operator = await asyncio.to_thread(_mapping_document, ks, descriptor)
    retired = [row.rule for row in rows]
    kept = [rule for rule in managed if rule not in retired]
    try:
        await identity_roles._write(lease, _write_rules, ks, descriptor, version, [*kept, *operator])
        checked = await asyncio.to_thread(_mapping_document, ks, descriptor)
    except Exception as exc:
        from app.services.domain_auth import DomainAuthError

        if isinstance(exc, DomainAuthError):
            raise
        _require(False, "Native account rule could not be retired")
    _require(checked[1] == kept and checked[2] == operator, "Native account rule readback failed")
    for row in rows:
        await session.delete(row)
    await lease.assert_owned()
    await session.commit()


async def link_account(descriptor, *, email, claim_email, username, user_id, request_id, ks, lease, session):
    """Record, then write, the exact rule that lets one approved account federate."""
    from sqlalchemy import select

    from app.models.enrollment_policy import NativeMappingRule
    from app.services import domain_auth as svc

    key = svc.normalize_email(email).casefold()
    existing = (
        await session.execute(
            select(NativeMappingRule).where(
                NativeMappingRule.mapping_id == descriptor.mapping_id, NativeMappingRule.email == key
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        _require(
            existing.user_id == user_id and existing.username == username and existing.request_id == request_id,
            "Native account rule belongs to another account",
        )
    else:
        _, managed, operator = await asyncio.to_thread(_mapping_document, ks, descriptor)
        _require(len(managed) < MAX_MANAGED_RULES, "Native account rule capacity is exhausted")
        for rule in operator:
            for remote in rule.get("remote", []) if isinstance(rule, dict) else []:
                values = remote.get("any_one_of") if isinstance(remote, dict) else None
                _require(
                    not (
                        isinstance(remote, dict)
                        and remote.get("type") == _EMAIL_ATTRIBUTE
                        and isinstance(values, list)
                        and any(isinstance(v, str) and v.casefold() == key for v in values)
                        and any(isinstance(local, dict) and "user" in local for local in rule.get("local", []))
                    ),
                    "The operator mapping already selects an account for this email",
                )
        # Keystone compares the provider's own spelling; Afterglow compares its normalized form.
        spelled = claim_email or email
        _require(svc.normalize_email(spelled).casefold() == key, "Native account rule email changed")
        emails = [spelled, svc.normalize_email(spelled)]
        session.add(
            NativeMappingRule(
                provider_id=descriptor.provider_id,
                mapping_id=descriptor.mapping_id,
                email=key,
                username=username,
                user_id=user_id,
                request_id=request_id,
                rule=managed_rule(descriptor, operator, username=username, emails=emails),
            )
        )
        await lease.assert_owned()
        await session.commit()
    return await reconcile(descriptor, ks=ks, lease=lease, session=session, staged_user_id=user_id)


def _project_template(mapping, descriptor):
    """Extract the single Personal template from the already pinned full mapping."""
    templates = []
    for rule in _field(mapping, "rules", []):
        for local in rule.get("local", []):
            projects = [
                p for p in local.get("projects", []) if p.get("domain", {}).get("id") == descriptor.personal_domain_id
            ]
            if not projects:
                continue
            user = local.get("user", {})
            _require(
                len(projects) == 1
                and user.get("type") == "ephemeral"
                and user.get("domain", {}).get("id") == descriptor.account_domain_id,
                "Native Personal mapping is unavailable",
            )
            template = projects[0].get("name")
            try:
                fields = [
                    (name, spec, conversion)
                    for _, name, spec, conversion in Formatter().parse(template)
                    if name is not None
                ]
            except (TypeError, ValueError):
                fields = []
            _require(
                len(fields) == 1 and fields[0][0].isdigit() and not fields[0][1] and fields[0][2] is None,
                "Native Personal project template is invalid",
            )
            position = int(fields[0][0])
            placeholder = "{" + str(position) + "}"
            literals = template.replace(placeholder, "", 1)
            _require(
                "{" not in literals and "}" not in literals,
                "Native Personal project template contains extra placeholders",
            )
            remote = rule.get("remote", [])
            _require(
                position < len(remote)
                and all(isinstance(value, dict) and set(value) == {"type"} for value in remote[:position])
                and remote[position] == {"type": "OIDC-preferred_username"}
                and user.get("name") == "{" + str(position) + "}"
                and projects[0].get("roles") == [{"name": "member"}],
                "Native Personal mapping must use the signed username and member role",
            )
            # Normalize the mapping's numbered username placeholder for safe formatting.
            templates.append(template.replace("{" + str(position) + "}", "{0}"))
    _require(len(templates) == 1, "Native Personal project template is ambiguous")
    return templates[0]


def _protocol_rows(ks, descriptor):
    protocols = ks.federation.protocols.list(descriptor.idp_id)
    links = getattr(protocols, "links", {})
    _require(
        not getattr(protocols, "next", None)
        and not getattr(protocols, "truncated", False)
        and not getattr(protocols, "limited", False)
        and not (isinstance(links, dict) and links.get("next")),
        "Incomplete native protocol inventory",
    )
    return list(protocols)


def _has_projects(mapping):
    """Any `projects` clause means the Personal template path owns the mapping."""
    rules = _field(mapping, "rules", [])
    return isinstance(rules, list) and any(
        isinstance(rule, dict)
        and isinstance(rule.get("local"), list)
        and any(isinstance(clause, dict) and "projects" in clause for clause in rule["local"])
        for rule in rules
    )


def accepts(ks, row, idp, protocol, mapping):
    descriptor = configured(row)
    if descriptor is None:
        return None
    _require(
        _field(idp, "id") == descriptor.idp_id
        and _field(idp, "enabled") is True
        and _field(idp, "remote_ids") == [descriptor.issuer]
        and _field(protocol, "id") == descriptor.protocol_id
        and _field(protocol, "mapping_id") == descriptor.mapping_id
        and mapping_matches(mapping, descriptor),
        "Native federation configuration changed",
    )
    remote_id_attribute = _field(protocol, "remote_id_attribute")
    if remote_id_attribute is None:
        # Some Keystone versions expose this extension only on protocol LIST.
        protocols = _protocol_rows(ks, descriptor)
        matches = [p for p in protocols if _field(p, "id") == descriptor.protocol_id]
        _require(
            len(matches) == 1 and _field(matches[0], "mapping_id") == descriptor.mapping_id,
            "Native protocol readbacks disagree",
        )
        remote_id_attribute = _field(matches[0], "remote_id_attribute")
    _require(remote_id_attribute == "HTTP_OIDC_ISS", "Native issuer transport changed")
    from app.services import account_spaces

    _require(
        _field(account_spaces.shared_domain("account", ks=ks), "id") == descriptor.account_domain_id
        and _field(account_spaces.shared_domain("personal", ks=ks), "id") == descriptor.personal_domain_id,
        "Native shared domains changed",
    )
    from dataclasses import replace

    _require(_has_projects(mapping), "Native Personal mapping is required")
    template = _project_template(mapping, descriptor)
    return replace(descriptor, project_template=template)


def _read_mapping(ks, descriptor):
    from app.services import domain_auth as svc

    row = SimpleNamespace(
        id=descriptor.provider_id,
        kind="oidc",
        issuer_url=descriptor.issuer,
        client_id=descriptor.client_id,
        keystone_idp_id=descriptor.idp_id,
        keystone_protocol_id=descriptor.protocol_id,
        federation_token_type="id_token",
        _organization=None,
        _native_mapping=SimpleNamespace(
            mode=MODE,
            mapping_id=descriptor.mapping_id,
            sha256=descriptor.sha256,
            account_domain_id=descriptor.account_domain_id,
            personal_domain_id=descriptor.personal_domain_id,
        ),
    )
    return svc._require_native_mapping(ks, row)


def _native_user(user, descriptor=None, *, ks=None):
    """Recognize configured associations or aliases proven by current native pins."""
    name = _field(user, "name")
    if (
        _field(user, "enabled") is not True
        or not isinstance(name, str)
        or not name
        or _field(user, "afterglow_service_identity")
        or _field(user, "afterglow_identity_kind") == "service"
    ):
        return False
    federated = _field(user, "federated", []) or []
    if not isinstance(federated, list):
        return False
    for config in (descriptor,) if descriptor is not None else _configured():
        if _field(user, "domain_id") != config.account_domain_id:
            continue
        protocols = {
            protocol["protocol_id"]
            for idp in federated
            if isinstance(idp, dict) and idp.get("idp_id") == config.idp_id and isinstance(idp.get("protocols"), list)
            for protocol in idp["protocols"]
            if isinstance(protocol, dict)
            and isinstance(protocol.get("protocol_id"), str)
            and protocol["protocol_id"]
            and protocol.get("unique_id") == quote(name)
        }
        if config.protocol_id in protocols:
            return True
        if not protocols or ks is None:
            continue
        try:
            # An alias is not an implicit registry provider. Its native transport
            # must prove the same complete mapping and exact issuer association.
            _read_mapping(ks, config)
            rows = _protocol_rows(ks, config)
            for protocol_id in protocols:
                matches = [row for row in rows if _field(row, "id") == protocol_id]
                if (
                    len(matches) == 1
                    and _field(matches[0], "mapping_id") == config.mapping_id
                    and _field(matches[0], "remote_id_attribute") == "HTTP_OIDC_ISS"
                ):
                    return True
        except Exception:
            # Unproven shadows stay in the normal candidate set. In particular,
            # an unavailable native read must not resolve a password ambiguity.
            continue
    return False


def _email_user(user, identity, descriptor):
    """Preserve existing password names and stable external-subject bindings."""
    from app.services import domain_auth as svc

    identities = _field(user, "afterglow_external_identities", [])
    try:
        email = svc.normalize_email(_field(user, "email"))
    except svc.DomainAuthError:
        return False
    return (
        _field(user, "domain_id") == descriptor.account_domain_id
        and _field(user, "enabled") is True
        and isinstance(_field(user, "name"), str)
        and bool(_field(user, "name"))
        and not _field(user, "afterglow_service_identity")
        and _field(user, "afterglow_identity_kind") != "service"
        and email.casefold() == identity.email.casefold()
        and isinstance(identities, list)
        and all(
            isinstance(i, dict) and (i.get("issuer") != descriptor.issuer or i.get("subject") == identity.subject)
            for i in identities
        )
    )


def personal_project(user_id, *, ks, operation=None):
    configs = list(_configured())
    if not configs:
        return None
    user = operation.get("users", user_id) if operation is not None else ks.users.get(user_id)
    matches = [config for config in configs if _native_user(user, config, ks=ks)]
    if not matches:
        return None
    # Multiple configured protocols may describe the same mapping, but conflicting
    # mapping authorities for one user must never pick the first provider.
    authorities = {(c.mapping_id, c.sha256, c.account_domain_id, c.personal_domain_id) for c in matches}
    _require(len(authorities) == 1, "Native Personal mapping is ambiguous")
    for config in matches:
        _read_mapping(ks, config)
    return _mapped_personal_project(user_id, _field(user, "name"), ks=ks, operation=operation, descriptor=matches[0])


def _mapped_personal_project(user_id, mapped_username, *, ks, descriptor, operation=None):
    from fastapi import HTTPException

    from app.services import account_spaces, identity_roles

    descriptor = _read_mapping(ks, descriptor)
    domain = account_spaces.shared_domain("personal", ks=ks, operation=operation)
    _require(_field(domain, "id") == descriptor.personal_domain_id, "Native Personal domain changed")
    name = descriptor.project_template.format(mapped_username)
    rows = account_spaces._rows(ks.projects, domain=descriptor.personal_domain_id)
    _require(
        all(_field(p, "domain_id") == descriptor.personal_domain_id for p in rows),
        "Native Personal inventory has foreign scope",
    )
    matches = [p for p in rows if _field(p, "name") == name]
    if len(matches) != 1:
        raise HTTPException(503, "Native federation personal project is missing or ambiguous")
    pid = _field(matches[0], "id")
    _require(isinstance(pid, str) and bool(pid), "Native personal project identity is unavailable")
    project = operation.get("projects", pid) if operation is not None else ks.projects.get(pid)
    _require(
        _field(project, "id") == pid
        and _field(project, "enabled") is True
        and _field(project, "domain_id") == descriptor.personal_domain_id
        and _field(project, "name") == name,
        "Native personal project changed",
    )
    owner, primary = _field(project, "afterglow_personal_user_id"), _field(project, "afterglow_personal_primary")
    _require(
        (owner is None and primary is None) or (owner == user_id and primary is True),
        "Personal project already has different provenance",
    )
    catalog = operation.catalog() if operation is not None else identity_roles._trusted_catalog()
    account_spaces._verify_personal_member(ks, catalog, project, user_id, operation=operation)
    return {key: _field(project, key) for key in ("id", "name", "domain_id", "enabled")}


def adopt_personal_project(user_id, project, *, ks, descriptor):
    """Record provenance under the caller's IAM lease; never create native grants."""
    from app.services import account_spaces, identity_roles

    pid = project["id"]
    current = ks.projects.get(pid)
    owner, primary = _field(current, "afterglow_personal_user_id"), _field(current, "afterglow_personal_primary")
    _require(
        _field(current, "id") == pid
        and _field(current, "name") == project["name"]
        and _field(current, "enabled") is True
        and _field(current, "domain_id") == descriptor.personal_domain_id,
        "Native personal project changed",
    )
    _require(
        (owner is None and primary is None) or (owner == user_id and primary is True),
        "Personal project already has different provenance",
    )
    for row in account_spaces._rows(ks.projects, domain=descriptor.personal_domain_id):
        _require(
            not (
                _field(row, "afterglow_personal_user_id") == user_id
                and _field(row, "afterglow_personal_primary") is True
                and _field(row, "id") != pid
            ),
            "Another personal primary already exists",
        )
    catalog = identity_roles._trusted_catalog()
    account_spaces._verify_personal_member(ks, catalog, current, user_id)
    if owner is None:
        ks.projects.update(pid, afterglow_personal_user_id=user_id, afterglow_personal_primary=True)
    checked = ks.projects.get(pid)
    _require(
        _field(checked, "id") == pid
        and _field(checked, "domain_id") == descriptor.personal_domain_id
        and _field(checked, "enabled") is True
        and _field(checked, "name") == project["name"]
        and _field(checked, "afterglow_personal_user_id") == user_id
        and _field(checked, "afterglow_personal_primary") is True,
        "Personal project provenance readback failed",
    )
    account_spaces._verify_personal_member(ks, catalog, checked, user_id)


def _local_identity_reason(native, identity, descriptor, ks):
    """Return why a local-account token is not the pinned mapping's local-rule result, or None when it is."""
    from app.services.identity_roles import _field

    domain = native.get("domain")
    if not isinstance(domain, dict) or domain.get("id") != descriptor.account_domain_id:
        return "user_domain_not_accounts"
    if not (isinstance(native.get("name"), str) and isinstance(native.get("id"), str) and native["id"]):
        return "identity_fields_missing"
    email = (identity.email or "").casefold()
    for rule in _field(ks.federation.mappings.get(descriptor.mapping_id), "rules", []):
        emails = {
            value.casefold()
            for remote in rule.get("remote", [])
            if remote.get("type") == "OIDC-email"
            for value in (remote.get("any_one_of") or [])
        }
        if email not in emails:
            continue
        for local in rule.get("local", []):
            user = local.get("user")
            if isinstance(user, dict) and user.get("type") == "local" and user.get("name") == native["name"]:
                return None
    return "local_rule_not_matched"


def _federation_identity_reason(native, descriptor):
    """Return the first failed Keystone identity condition for server logs, or None when it matches."""
    federation = native.get("OS-FEDERATION", {})
    if not isinstance(federation, dict):
        return "federation_block_missing"
    identity_provider = federation.get("identity_provider")
    if not isinstance(identity_provider, dict) or identity_provider.get("id") != descriptor.idp_id:
        return "identity_provider_mismatch"
    protocol = federation.get("protocol")
    if not isinstance(protocol, dict) or protocol.get("id") != descriptor.protocol_id:
        return "protocol_mismatch"
    domain = native.get("domain")
    if not isinstance(domain, dict):
        return "user_domain_missing"
    if domain.get("id") != descriptor.account_domain_id:
        return "user_domain_not_accounts"
    if not (isinstance(native.get("name"), str) and isinstance(native.get("id"), str) and native["id"]):
        return "identity_fields_missing"
    return None


def _require_username(identity, descriptor):
    username = identity.username
    _require(
        identity.issuer == descriptor.issuer
        and isinstance(username, str)
        and 0 < len(username) <= 255
        and not any(ord(c) < 32 for c in username),
        "Verified OIDC username is required",
    )


_YES, _NO, _MAYBE = "yes", "no", "maybe"


def _predicate(remote, identity):
    """Evaluate one remote requirement the way Keystone does; anything not provable is _MAYBE."""
    if not isinstance(remote, dict) or not isinstance(remote.get("type"), str):
        return _MAYBE
    kind, keys = remote["type"], set(remote) - {"type"}
    known = {
        _EMAIL_ATTRIBUTE: identity.claim_email or identity.email,
        "OIDC-preferred_username": identity.username,
    }
    if kind == _VERIFIED_ATTRIBUTE:
        # Afterglow itself required the verified claim; the transport renders it as true/1.
        if not keys:
            return _YES
        values = remote.get("any_one_of")
        if keys != {"any_one_of"} or not isinstance(values, list):
            return _MAYBE
        return _YES if any(isinstance(v, str) and v.casefold() in ("true", "1") for v in values) else _NO
    if kind not in known:
        return _MAYBE
    if not keys:
        return _YES
    values = remote.get("any_one_of", remote.get("not_any_of"))
    if keys not in ({"any_one_of"}, {"not_any_of"}) or not isinstance(values, list):
        return _MAYBE
    if not all(isinstance(v, str) for v in values):
        return _MAYBE
    exact = known[kind] in values
    if not exact and kind == _EMAIL_ATTRIBUTE and identity.email.casefold() in {v.casefold() for v in values}:
        # Keystone compares the provider's spelling; a case-only difference is not provable here.
        return _MAYBE
    return (_YES if exact else _NO) if "any_one_of" in keys else (_NO if exact else _YES)


def _rule_target(rule, identity, descriptor, users):
    """The users one user-selecting rule resolves to; None when the rule's result cannot be proven."""
    remote = rule.get("remote") if isinstance(rule.get("remote"), list) else []
    selecting = [v for v in rule.get("local", []) if isinstance(v, dict) and "user" in v]
    user = selecting[0]["user"]
    name = user.get("name") if isinstance(user, dict) else None
    if not isinstance(name, str) or "id" in user or user.get("domain") != {"id": descriptor.account_domain_id}:
        return None
    if user.get("type") == "local":
        if "{" in name or "}" in name:
            return None
        return [row for row in users if _field(row, "name") == name]
    position = name[1:-1]
    if (
        user.get("type", "ephemeral") != "ephemeral"
        or not position.isdigit()
        or name != "{" + position + "}"
        or int(position) >= len(remote)
        or any(not isinstance(v, dict) or set(v) != {"type"} for v in remote[: int(position) + 1])
        or remote[int(position)] != {"type": "OIDC-preferred_username"}
    ):
        return None
    return [
        row
        for row in users
        for idp in _field(row, "federated", []) or []
        if isinstance(idp, dict)
        and idp.get("idp_id") == descriptor.idp_id
        and any(
            protocol.get("protocol_id") == descriptor.protocol_id
            and protocol.get("unique_id") == quote(identity.username)
            for protocol in idp.get("protocols", [])
        )
    ]


def _walk_rules(rules, identity, descriptor, users):
    """Every result Keystone's first-user-wins rule walk may produce: (target lists, proven).

    Each result is (ephemeral, users); an ephemeral rule without a user would create one.
    """
    from app.services.domain_auth import DomainAuthUnavailable

    outcomes = []
    for rule in rules:
        if not isinstance(rule, dict):
            raise DomainAuthUnavailable("Native mapping rule is not provable", code="native_mapping_unsafe")
        if not any(isinstance(v, dict) and "user" in v for v in rule.get("local") or []):
            continue  # group-only rules never select the account
        remote = rule.get("remote") if isinstance(rule.get("remote"), list) else [None]
        verdicts = [_predicate(v, identity) for v in remote]
        if _NO in verdicts:
            continue
        targets = _rule_target(rule, identity, descriptor, users)
        if targets is None:
            raise DomainAuthUnavailable("Native mapping rule is not provable", code="native_mapping_unsafe")
        ephemeral = next(v["user"] for v in rule["local"] if isinstance(v, dict) and "user" in v).get("type") != "local"
        outcomes.append((ephemeral, targets))
        if _MAYBE not in verdicts:
            return outcomes, True
    return outcomes, False


def resolve_account(identity, *, ks, descriptor):
    """Return the one existing account ID the exchange will select; None when no rule selects an account.

    The walk mirrors Keystone: rules in order, every remote requirement of a rule,
    the first user-selecting match wins. When a requirement is not provable every
    possible result must be the same existing account, otherwise the login is
    refused before any exchange. A result that would create a shadow user is never
    exchanged: alone it is offered signup, next to another result it is refused.
    """
    from app.services import account_identity
    from app.services.domain_auth import DomainAuthConflict, DomainAuthDenied

    _require_username(identity, descriptor)
    users = account_identity._account_users(ks, descriptor.account_domain_id)
    rules = _field(ks.federation.mappings.get(descriptor.mapping_id), "rules", [])
    outcomes, _ = _walk_rules(rules, identity, descriptor, users)
    ids = {tuple(sorted(str(_field(row, "id")) for row in targets)) for _, targets in outcomes}
    # No exchange follows "no account yet": every possible result would only create a shadow user.
    if any(targets or not ephemeral for ephemeral, targets in outcomes):
        targets = outcomes[0][1]
        if len(ids) == 1 and len(targets) == 1 and _field(targets[0], "enabled") is not True:
            raise DomainAuthDenied("Account is disabled", code="account_disabled")
        if len(ids) != 1 or len(targets) != 1 or not _email_user(targets[0], identity, descriptor):
            raise DomainAuthConflict("External identity belongs to another account", code="native_binding_conflict")
        return _field(targets[0], "id")
    email = identity.email.casefold()
    if any((_field(user, "email") or "").casefold() == email for user in users):
        raise DomainAuthConflict("Email belongs to an unlinked account", code="account_email_conflict")
    name = identity.username.casefold()
    project = descriptor.project_template.format(identity.username).casefold()
    if any((_field(user, "name") or "").casefold() == name for user in users) or any(
        (_field(row, "name") or "").casefold() == project
        for row in ks.projects.list(domain=descriptor.personal_domain_id)
    ):
        raise DomainAuthConflict("Username belongs to another account", code="native_binding_conflict")
    return None


async def federate(row, identity, domain, *, ks, lease, catalog, descriptor, user_id):
    from app.api.deps import _load_backup_system_identity
    from app.services import account_spaces, backup_system_account, organization_provisioning
    from app.services import domain_auth as svc

    username = identity.username
    _require_username(identity, descriptor)
    await lease.assert_owned()
    await svc.require_provider(domain["id"], row.id, int(row.revision), identity.email)
    await _load_backup_system_identity()
    token, native = await svc.keystone_federate(row, identity.bearer)
    # Keystone returns a local account (no OS-FEDERATION block) when the pinned mapping's local rule matched.
    local_identity = "OS-FEDERATION" not in native
    try:
        from app.services.domain_auth import DomainAuthUnavailable

        await backup_system_account.assert_login_allowed(
            user_id=native.get("id"), username=native.get("name"), domain_id=_field(native.get("domain"), "id")
        )
        if local_identity:
            reason = await asyncio.to_thread(_local_identity_reason, native, identity, descriptor, ks)
        else:
            reason = _federation_identity_reason(native, descriptor)
        if reason is None and (not isinstance(user_id, str) or not user_id or native.get("id") != user_id):
            reason = "resolved_account_mismatch"
        if reason is not None:
            # Server-side diagnosis only: the public detail stays one generic message.
            logger.warning("native federation identity rejected: reason=%s", reason)
            raise DomainAuthUnavailable(
                "Native federation returned an unexpected identity", code="native_mapping_unsafe"
            )
        user = await asyncio.to_thread(ks.users.get, native["id"])
        _require(
            _field(user, "id") == native["id"]
            and _email_user(user, identity, descriptor)
            and _field(user, "name") == native["name"],
            "Native federation identity readback failed",
        )
        _require(
            await asyncio.to_thread(svc._require_native_mapping, ks, row) == descriptor,
            "Native mapping changed during login",
        )
        if not local_identity:
            project = await asyncio.to_thread(
                account_spaces.personal_project,
                native["id"],
                ks=ks,
                native_mapping=descriptor,
                mapped_username=username,
            )
            _require(project is not None, "Native personal project is unavailable")
            await lease.assert_owned()
            current = await asyncio.to_thread(ks.projects.get, project["id"])
            if _field(current, "afterglow_personal_user_id") is None:
                await asyncio.to_thread(adopt_personal_project, native["id"], project, ks=ks, descriptor=descriptor)
            else:
                _require(
                    _field(current, "afterglow_personal_user_id") == native["id"]
                    and _field(current, "afterglow_personal_primary") is True,
                    "Personal project already has different provenance",
                )
        else:
            # Local-linked account: the same human session preparation as password login creates or verifies its Personal primary.
            await lease.assert_owned()
        await svc.require_provider(domain["id"], row.id, int(row.revision), identity.email)
        await organization_provisioning.require_current(row, ks=ks, user_id=native["id"], subject=identity.subject)
        return svc.FederatedLogin(
            unscoped_token=token,
            user_id=native["id"],
            username=native["name"],
            domain_id=domain["id"],
            domain_name=domain["name"],
            provider_id=row.id,
            provider_revision=int(row.revision),
            provider_kind=row.kind,
            login_email=identity.email,
        )
    except BaseException:
        await svc._revoke_quietly(token)
        raise


async def retire_deleted_primary_intent(intent, project, *, ks, lease, session):
    """Retain historical receipt fields; release only a proven deleted primary fence."""
    from fastapi import HTTPException
    from keystoneclient.exceptions import NotFound

    from app.services import account_spaces, identity_roles

    configs = [
        c
        for c in _configured()
        if c.account_domain_id == intent.identity_domain_id and c.personal_domain_id == intent.personal_domain_id
    ]
    if (
        not configs
        or intent.status != "accepted"
        or intent.primary is not True
        or intent.primary_user_id != intent.user_id
        or intent.project_creation_uncertain
        or not intent.personal_project_id
        or project.get("enabled") is not True
        or project.get("domain_id") != intent.personal_domain_id
        or project.get("id") == intent.personal_project_id
    ):
        return False
    authorities = {(c.mapping_id, c.sha256) for c in configs}
    _require(len(authorities) == 1, "Native Personal mapping is ambiguous")
    descriptor = await asyncio.to_thread(_read_mapping, ks, configs[0])
    prefix, suffix = descriptor.project_template.split("{0}")
    name = project.get("name", "")
    if not name.startswith(prefix) or not name.endswith(suffix) or len(name) <= len(prefix) + len(suffix):
        return False
    username = name[len(prefix) : len(name) - len(suffix) if suffix else None]
    candidate = await asyncio.to_thread(
        _mapped_personal_project, intent.user_id, username, ks=ks, descriptor=descriptor
    )
    if candidate != project:
        return False
    current = await asyncio.to_thread(ks.projects.get, project["id"])
    if (
        _field(current, "afterglow_personal_user_id") != intent.user_id
        or _field(current, "afterglow_personal_primary") is not True
    ):
        return False
    try:
        await asyncio.to_thread(ks.projects.get, intent.personal_project_id)
    except NotFound:
        pass
    except Exception as exc:
        raise HTTPException(503, "Old personal project deletion could not be verified") from exc
    else:
        return False
    catalog = await asyncio.to_thread(identity_roles._trusted_catalog)
    await asyncio.to_thread(account_spaces._verify_personal_member, ks, catalog, current, intent.user_id)
    await lease.assert_owned()
    intent.status = "cancelled"
    intent.primary_user_id = None
    await session.commit()
    return True
