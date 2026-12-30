"""Move an installation from ``project_member``/``project_reader`` to ``member``/``reader``.

Used by ``scripts/retire_project_roles.py``; see docs/operations/retire-project-roles.md.

``project_owner`` and ``project_admin`` reach ``member`` only through the old roles, and deleting a
role in Keystone deletes its assignments. So the order is fixed: snapshot, new implied rules, new
assignments, check of delegations, removal of old assignments, removal of old rules, deletion of the
roles. Every step is safe to repeat, compares the effective rights of everybody with the state at the
start of the run, and reads the exact object again right before it writes.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from app.services.retired_project_roles import SUCCESSORS

PROJECTION_PREFIX = "afterglow-default-managers-"
MCP_PREFIX = "afterglow-mcp-"
CURRENT = tuple(SUCCESSORS.values())  # strongest first: member brings reader


class Refused(Exception):
    """The operator has to decide or repair something; nothing unsafe was written."""


@dataclass(frozen=True, order=True)
class Grant:
    role: str
    actor: str  # user | group
    actor_id: str
    scope: str  # project | domain | system
    scope_id: str
    inherited: bool = False

    @property
    def place(self):
        return self.actor, self.actor_id, self.scope, self.scope_id, self.inherited

    def as_role(self, role):
        return Grant(role, *self.place)

    @property
    def path(self):
        actor = f"{self.actor}s/{quote(self.actor_id, safe='')}/roles/{quote(self.role, safe='')}"
        if self.scope == "system":
            return f"/system/{actor}"
        target = f"{self.scope}s/{quote(self.scope_id, safe='')}/{actor}"
        return f"/OS-INHERIT/{target}/inherited_to_projects" if self.inherited else f"/{target}"

    def __str__(self):
        return (
            f"{self.actor} {self.actor_id} on {self.scope} {self.scope_id}"
            f"{' (inherited by its projects)' if self.inherited else ''}"
        )


class Identity:
    """The few Keystone v3 calls needed, through an authorized keystoneauth session."""

    def __init__(self, session, **endpoint):
        self.session = session
        self.endpoint = {"service_type": "identity", "interface": "public", **endpoint}

    def request(self, method, path, *, missing=False, **kwargs):
        response = self.session.request(
            "/v3" + path if not self._versioned() else path,
            method,
            endpoint_filter=self.endpoint,
            raise_exc=False,
            **kwargs,
        )
        if missing and response.status_code == 404:
            return None
        if not 200 <= response.status_code < 300:
            # The body can quote what was sent; the status and the path are enough to act on.
            raise RuntimeError(f"Keystone answered {response.status_code} to {method} {path}")
        return response

    def _versioned(self):
        if not hasattr(self, "_v3"):
            self._v3 = self.session.get_endpoint(**self.endpoint).rstrip("/").endswith("/v3")
        return self._v3

    def rows(self, path, key):
        body = self.request("GET", path).json()
        if not isinstance(body.get(key), list) or body.get("truncated") or (body.get("links") or {}).get("next"):
            raise RuntimeError(f"Keystone did not return the complete list of {path}")
        return body[key]

    def exists(self, path):
        return self.request("HEAD", path, missing=True) is not None

    def put(self, path):
        self.request("PUT", path)

    def delete(self, path):
        self.request("DELETE", path, missing=True)


def _grant(row):
    scope = row["scope"]
    kind = next(kind for kind in ("project", "domain", "system") if kind in scope)
    actor = "user" if "user" in row else "group"
    return Grant(
        row["role"]["id"],
        actor,
        row[actor]["id"],
        kind,
        "all" if kind == "system" else scope[kind]["id"],
        "OS-INHERIT:inherited_to" in scope,
    )


def _assignments(identity, *, effective=False):
    # The plain list does not promise to carry system assignments, so they are asked for by name.
    flag = "effective" if effective else ""
    queries = ("?" + flag if flag else "", "?scope.system=all" + ("&" + flag if flag else ""))
    return {_grant(row) for query in queries for row in identity.rows("/role_assignments" + query, "role_assignments")}


@dataclass
class State:
    roles: dict[str, dict]
    rules: set[tuple[str, str]]
    grants: set[Grant] = field(default_factory=set)

    def closure(self, role):
        seen, pending = set(), [role]
        while pending:
            current = pending.pop()
            if current not in seen:
                seen.add(current)
                pending.extend(child for prior, child in self.rules if prior == current)
        return seen

    def named(self, name):
        """The unique global role of this name, or None."""
        found = [r for r in self.roles.values() if r.get("domain_id") is None and r["name"].casefold() == name]
        if len(found) > 1 or (found and found[0]["name"] != name):
            raise Refused(f"More than one role could be {name}; repair the role list first")
        return found[0]["id"] if found else None

    @property
    def retired(self):
        return {rid for name in SUCCESSORS if (rid := self.named(name))}

    def rights(self, ignore):
        """Everything each actor holds at each place, by the roles assigned exactly there."""
        result = {}
        for grant in self.grants:
            result.setdefault(grant.place, set()).update(self.closure(grant.role) - ignore)
        return result


def read_state(identity, *, grants=True):
    roles = {row["id"]: row for row in identity.rows("/roles", "roles")}
    rules = {
        (row["prior_role"]["id"], child["id"])
        for row in identity.rows("/role_inferences", "role_inferences")
        for child in row["implies"]
    }
    return State(roles, rules, _assignments(identity) if grants else set())


def effective_rights(identity, ignore):
    """What Keystone itself says every user holds, without the ignored roles."""
    result = {}
    for grant in _assignments(identity, effective=True):
        if grant.role not in ignore:
            result.setdefault((grant.actor_id, grant.scope, grant.scope_id), set()).add(grant.role)
    return result


def _differences(before, after, names):
    lines = []
    for place in sorted(set(before) | set(after)):
        lost, gained = (
            before.get(place, set()) - after.get(place, set()),
            after.get(place, set()) - before.get(place, set()),
        )
        if lost or gained:
            label = " ".join(str(part) for part in place)
            lines.append(
                f"{label}: loses {sorted(names.get(r, r) for r in lost) or 'nothing'},"
                f" gains {sorted(names.get(r, r) for r in gained) or 'nothing'}"
            )
    return lines


@dataclass
class Plan:
    retired: dict[str, str]  # role ID -> old name
    successors: dict[str, list[str]]  # old role ID -> IDs to assign instead
    rules: list[tuple[str, str]]  # implied rules to add
    problems: list[str]


def make_plan(state):
    """New rules and assignments, and proof on paper that nobody's rights change."""
    retired = {rid: name for name in SUCCESSORS if (rid := state.named(name))}
    if not retired:
        return Plan({}, {}, [], [])
    current = [state.named(name) for name in CURRENT]
    if None in current:
        raise Refused(f"The roles {' and '.join(CURRENT)} must exist")
    kept = {(a, b) for a, b in state.rules if a not in retired and b not in retired}

    def missing(reached, graph, start):
        """The fewest current roles that give ``start`` what it reaches now."""
        found = []
        for rid in current:
            have = set().union(*(graph.closure(r) for r in [*start, *found])) if start or found else set()
            if rid in reached and rid not in have:
                found.append(rid)
        return found

    final = State({r: row for r, row in state.roles.items() if r not in retired}, set(kept))
    successors = {rid: missing(state.closure(rid), final, []) for rid in retired}
    added = []
    # Roles that lead directly to an old role, those nearest to it first.
    parents = {a for a, b in state.rules if b in retired and a not in retired}
    for parent in sorted(parents, key=lambda rid: (len(state.closure(rid)), rid)):
        for child in missing(state.closure(parent), final, [parent]):
            added.append((parent, child))
            final.rules.add((parent, child))
    final.grants = {
        new
        for grant in state.grants
        for new in ([grant] if grant.role not in retired else [grant.as_role(rid) for rid in successors[grant.role]])
    }
    names = {rid: row["name"] for rid, row in state.roles.items()}
    problems = _differences(state.rights(set(retired)), final.rights(set()), names)
    for rid in sorted(set(state.roles) - set(retired)):
        lost = state.closure(rid) - set(retired) - final.closure(rid)
        if lost:
            problems.append(f"role {names[rid]} would no longer include {sorted(names[r] for r in lost)}")
    for rid, name in retired.items():
        if (state.roles[rid].get("options") or {}).get("immutable"):
            problems.append(f"role {name} is immutable; clear that option first")
    return Plan(retired, successors, added, problems)


# ── things that name a role or hang on an assignment ───────────────────────────


@dataclass
class Delegation:
    kind: str  # trust | application
    id: str
    user_id: str
    project_id: str
    name: str
    reason: str
    loan: bool = False
    direct_only: bool = False
    expired: bool = False

    def snapshot(self):
        data = asdict(self)
        del data["name"]  # The owner chose it; counts and IDs are sufficient.
        return data


def _live(row, now):
    expires = row.get("expires_at")
    if not expires:
        return True
    moment = datetime.fromisoformat(str(expires).replace("Z", "+00:00"))
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)) > now


def _applications(identity, user_id):
    path = f"/users/{quote(user_id, safe='')}/application_credentials"
    response = identity.request("GET", path, missing=True)
    if response is None:
        if identity.request("GET", f"/users/{quote(user_id, safe='')}", missing=True) is not None:
            raise RuntimeError(f"Keystone could not list applications for existing user {user_id}")
        return []
    body = response.json()
    if (
        not isinstance(body.get("application_credentials"), list)
        or body.get("truncated")
        or (body.get("links") or {}).get("next")
    ):
        raise RuntimeError(f"Keystone did not return the complete list of {path}")
    return body["application_credentials"]


def _delegation_of(row, retired, direct, now):
    """Why this access entry ends with the migration, or None."""
    expired = not _live(row, now)
    names_old = any(role["id"] in retired for role in row.get("roles") or [])
    direct_only = not names_old and not expired and (row["user_id"], row["project_id"]) in direct
    if names_old:
        reason = "expired but still names an old role" if expired else "it names an old role"
    elif direct_only:
        # Keep the acknowledgement conservative for Keystone implementations that bulk-delete
        # on direct revocation. The production v3 endpoint does not invoke that callback.
        reason = "direct assignment removal: precaution for other Keystone versions"
    else:
        return None
    if row["name"].startswith(MCP_PREFIX):
        reason += "; assistant connection (MCP)"
    return Delegation(
        "application", row["id"], row["user_id"], row["project_id"], row["name"], reason, direct_only=direct_only
    )


def _direct(grants, retired):
    return {
        (g.actor_id, g.scope_id)
        for g in grants
        if g.role in retired and g.actor == "user" and g.scope == "project" and not g.inherited
    }


def find_trusts(identity, retired, *, loan_trusts=frozenset(), service_user=None):
    now, found = datetime.now(UTC), []
    for listed in identity.rows("/OS-TRUST/trusts", "trusts"):
        response = identity.request("GET", f"/OS-TRUST/trusts/{quote(listed['id'], safe='')}", missing=True)
        if response is None:
            continue
        row = response.json()["trust"]
        if not _live(row, now) or not any(role["id"] in retired for role in row.get("roles") or []):
            continue
        # Whatever is delegated to Afterglow itself is running work: servers and lent volumes.
        loan = row["id"] in loan_trusts or row["trustee_user_id"] == service_user
        found.append(
            Delegation(
                "trust",
                row["id"],
                row["trustor_user_id"],
                row.get("project_id") or "",
                f"to user {row['trustee_user_id']}",
                "it names an old role",
                loan,
            )
        )
    return found


def find_delegations(identity, state, retired, *, loan_trusts=frozenset(), service_user=None, users=()):
    now, direct = datetime.now(UTC), _direct(state.grants, retired)
    found = find_trusts(identity, retired, loan_trusts=loan_trusts, service_user=service_user)
    # A user can retain a delegation referencing a role even after losing all assignments.
    holders = {row["id"] for row in identity.rows("/users", "users")} | set(users) | {uid for uid, _ in direct}
    for user_id in sorted(holders):
        rows = (_delegation_of(row, retired, direct, now) for row in _applications(identity, user_id))
        found.extend(row for row in rows if row)
    return found


# ── the snapshot, which is also the journal of what was added ──────────────────


class Snapshot:
    """One JSON file, mode 0600, replaced as a whole; it holds IDs and names, no secrets."""

    def __init__(self, path, data):
        self.path, self.data = Path(path), data

    @classmethod
    def load(cls, path):
        try:
            data = json.loads(Path(path).read_text())
            if data["version"] != 1:
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError):
            raise Refused(f"{path} is not a snapshot of this command") from None
        return cls(path, data)

    @classmethod
    def create(cls, path, state, plan, effective, delegations, stored):
        old = set(plan.retired)
        used = old | {b for a, b in state.rules if a in old} | {a for a, b in state.rules if b in old}
        data = {
            "version": 1,
            "created_at": datetime.now(UTC).isoformat(),
            "roles": [
                {key: state.roles[rid].get(key) for key in ("id", "name", "description", "domain_id", "options")}
                for rid in sorted(used | {rid for ids in plan.successors.values() for rid in ids})
            ],
            "retired": plan.retired,
            "successors": plan.successors,
            "rules": sorted(state.rules),
            "grants": [asdict(g) for g in sorted(state.grants) if g.role in old],
            "effective": [[*place, sorted(roles)] for place, roles in sorted(effective.items())],
            "delegations": [row.snapshot() for row in delegations],
            "stored": stored,
            "added_rules": [],
            "added_grants": [],
        }
        snapshot = cls(path, data)
        snapshot.save(new=True)
        return snapshot

    def save(self, *, new=False):
        if new and self.path.exists():
            raise Refused(f"{self.path} exists already")
        draft = self.path.with_name(f".{self.path.name}.{os.getpid()}")
        descriptor = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(descriptor, "w") as handle:
                json.dump(self.data, handle, indent=1, ensure_ascii=False)
                handle.flush()
                os.fsync(handle.fileno())
            draft.replace(self.path)
        except BaseException:
            with suppress(OSError):
                draft.unlink()
            raise

    def note(self, key, value):
        """Written before the change itself, so an interruption cannot hide an addition."""
        if value not in self.data[key]:
            self.data[key].append(value)
            self.save()

    def forget(self, key, value):
        if value in self.data[key]:
            self.data[key].remove(value)
            self.save()

    def grants(self, key="grants") -> list[Grant]:
        return [Grant(**row) for row in self.data[key]]


class NoStore:
    """No Afterglow database: only for a Keystone without Afterglow, such as in tests."""

    def loan_trusts(self):
        return frozenset()

    def plan(self, mapping):
        return [], []

    def apply(self, rows):
        return []


@dataclass
class Migration:
    identity: Identity
    store: object
    service_user: str | None = None
    accepted: Iterable[str] = ()
    say: object = print

    # ── reading ────────────────────────────────────────────────────────────

    def survey(self, users=()):
        state = read_state(self.identity)
        plan = make_plan(state)
        delegations, stored, running = [], [], []
        if plan.retired:
            delegations = find_delegations(
                self.identity,
                state,
                set(plan.retired),
                loan_trusts=self.store.loan_trusts(),
                service_user=self.service_user,
                users=users,
            )
            stored, running = self.store.plan({old: new[0] for old, new in plan.successors.items() if new})
        return state, plan, delegations, stored, running

    def report(self, state, plan, delegations, stored, running):
        names = {rid: row["name"] for rid, row in state.roles.items()}
        counts = Counter(
            (names[g.role], g.actor, g.scope, "inherited" if g.inherited else "direct")
            for g in state.grants
            if g.role in plan.retired
        )
        for key, count in sorted(counts.items()):
            self.say(f"count: {' '.join(key)}: {count}")
        self.say(
            f"count: assignments {sum(counts.values())}, implied rules to add {len(plan.rules)},"
            f" access entries or trusts requiring acknowledgement {len(delegations)}"
            f" (assistant connections {sum(row.name.startswith(MCP_PREFIX) and not row.expired for row in delegations)},"
            f" owners {len({row.user_id for row in delegations})}), stored records {len(stored)},"
            f" unfinished enrolments {len(running)}, rights that would change {len(plan.problems)}"
        )
        for label, impacts in (
            (
                "applications naming old roles",
                [r for r in delegations if r.kind == "application" and not r.direct_only and not r.expired],
            ),
            ("expired applications requiring cleanup", [r for r in delegations if r.expired]),
            ("applications direct-revocation precaution only", [r for r in delegations if r.direct_only]),
            ("trusts naming old roles", [r for r in delegations if r.kind == "trust"]),
        ):
            self.say(f"count: {label} {len(impacts)}, owners {len({r.user_id for r in impacts})}")
        for rid, name in plan.retired.items():
            grants = sorted(g for g in state.grants if g.role == rid)
            new = ", ".join(names[r] for r in plan.successors[rid]) or "nothing"
            self.say(f"{name} ({rid}): {len(grants)} assignments, replaced by {new}")
            for grant in grants:
                present = all(grant.as_role(r) in state.grants for r in plan.successors[rid])
                self.say(f"  {grant}{' - has the new role already' if present else ''}")
        for prior, implied in plan.rules:
            self.say(f"new implied rule: {names[prior]} -> {names[implied]}")
        for prior, implied in sorted(state.rules):
            if prior in plan.retired or implied in plan.retired:
                self.say(f"implied rule to remove: {names[prior]} -> {names[implied]}")
        self.say(f"invitations and account records that name an old role: {len(stored)}")
        for row in running:
            self.say(f"BLOCKED unfinished enrolment, finish or settle it first: {row}")
        for row in delegations:
            mark = "NEVER ACCEPTED, running work" if row.loan else "accepted" if self._accepts(row) else "NOT ACCEPTED"
            # IDs only: the owner of an access entry chose its name.
            self.say(f"{row.kind} {row.id} of user {row.user_id} on project {row.project_id}: {row.reason} [{mark}]")
        for problem in plan.problems:
            self.say(f"BLOCKED effective rights would change: {problem}")

    def _accepts(self, row):
        return not row.loan and row.id in set(self.accepted)

    def _permit(self, delegations):
        refused = [row for row in delegations if not self._accepts(row)]
        if any(row.loan for row in refused):
            raise Refused("Running servers or lent volumes use a trust with an old role; let them end first")
        if refused:
            raise Refused(
                "These could stop working. Tell their owners, then name each with --accept: "
                + " ".join(row.id for row in refused)
            )

    def _verify(self, before, ignore, step):
        names = {row["id"]: row["name"] for row in self.identity.rows("/roles", "roles")}
        changed = _differences(before, effective_rights(self.identity, ignore), names)
        if changed:
            raise Refused(
                f"Rights differ from the start of this run after '{step}'. Somebody changed roles meanwhile, or a"
                " rule is unknown to this command. Nothing more was written; check and run it again:\n"
                + "\n".join(changed)
            )
        self.say(f"checked: {step}; every user has the same rights as before")

    # ── forward ────────────────────────────────────────────────────────────

    def dry_run(self, path=None):
        survey = self.survey()
        state, plan, delegations, stored, running = survey
        if not plan.retired:
            self.say("The old roles do not exist; nothing to do")
            return
        self.report(*survey)
        if path is not None:
            Snapshot.create(path, state, plan, effective_rights(self.identity, set(plan.retired)), delegations, stored)
            self.say(f"snapshot written to {path}")
        if plan.problems or running:
            raise Refused("The migration would refuse to start")
        self.say("dry run: nothing was changed")

    def apply(self, path):
        known = Snapshot.load(path) if Path(path).exists() else None
        survey = self.survey({g.actor_id for g in known.grants() if g.actor == "user"} if known else ())
        state, plan, delegations, stored, running = survey
        if not plan.retired:
            self.say("The old roles do not exist; nothing to do")
            return
        self.report(*survey)
        if plan.problems or running:
            raise Refused("Nothing was changed")
        self._permit(delegations)
        old = set(plan.retired)
        before = effective_rights(self.identity, old)
        # a. snapshot; a run that continues keeps the first one and adds what appeared since
        if known is None:
            known = Snapshot.create(path, state, plan, before, delegations, stored)
        elif not old <= set(known.data["retired"]):
            raise Refused(f"{path} belongs to other roles; use a new snapshot file")
        for grant in sorted(g for g in state.grants if g.role in old):
            known.note("grants", asdict(grant))
        self.say(f"a. snapshot: {path}")

        # b. implied rules
        for prior, implied in plan.rules:
            rule = f"/roles/{prior}/implies/{implied}"
            if not self.identity.exists(rule):
                known.note("added_rules", [prior, implied])
                self.identity.put(rule)
        self._verify(before, old, "b. implied rules added")

        # c. the new assignment beside each old one
        for grant in sorted(g for g in state.grants if g.role in old):
            for role in plan.successors[grant.role]:
                self._add(known, grant, grant.as_role(role))
        self._verify(before, old, "c. member and reader assigned")

        # d. what would stop working
        self._permit(self._delegations(old, known))
        stored, running = self.store.plan({rid: new[0] for rid, new in plan.successors.items() if new})
        if running:
            raise Refused(f"An enrolment is running; finish or settle it first: {running}")
        for row in stored:
            known.note("stored", row)
        skipped = self.store.apply(stored)
        if skipped:
            raise Refused(f"Stored invitations changed meanwhile; run it again: {skipped}")
        self.say("d. delegations and stored invitations are ready")

        # e. the old assignments, rules and roles
        for grant in sorted(g for g in _assignments(self.identity) if g.role in old):
            self._remove_old(known, grant, plan.successors[grant.role], old)
        self._verify(before, old, "e. old assignments removed")
        self._remove_roles(before, old, known)
        self.say("done: project_member and project_reader are gone")

    def _delegations(self, old, known=None):
        return find_delegations(
            self.identity,
            State({}, set(), _assignments(self.identity)),
            old,
            loan_trusts=self.store.loan_trusts(),
            service_user=self.service_user,
            users={g.actor_id for g in known.grants() if g.actor == "user"} if known else (),
        )

    def _add(self, known, source, grant):
        """Give ``grant`` because ``source`` exists; take it back if that disappeared meanwhile."""
        if not self.identity.exists(source.path) or self.identity.exists(grant.path):
            return
        known.note("added_grants", asdict(grant))
        self.identity.put(grant.path)
        if not self.identity.exists(source.path):
            self.identity.delete(grant.path)
            known.forget("added_grants", asdict(grant))
            self.say(f"skipped, removed by somebody else meanwhile: {grant}")

    def _remove_old(self, known, grant, successors, old):
        if grant.actor == "user" and grant.scope == "project" and not grant.inherited:
            now = datetime.now(UTC)
            rows = [r for r in _applications(self.identity, grant.actor_id) if r["project_id"] == grant.scope_id]
            pair = {(grant.actor_id, grant.scope_id)}
            self._permit([row for r in rows if (row := _delegation_of(r, old, pair, now))])
        for role in successors:
            if not self.identity.exists(grant.path):
                return
            if not self.identity.exists(grant.as_role(role).path):
                raise Refused(f"The new role is missing for {grant}; run the command again")
        self.identity.delete(grant.path)

    def _remove_roles(self, before, old, known):
        state = read_state(self.identity)
        left = [str(g) for g in state.grants if g.role in old]
        problems = make_plan(state)
        if left or problems.rules or problems.problems:
            raise Refused(f"Roles changed meanwhile; run the command again: {left or problems}")
        for prior, implied in sorted(state.rules):
            if prior in old or implied in old:
                self.identity.delete(f"/roles/{prior}/implies/{implied}")
        self._verify(before, old, "e. old implied rules removed")
        # The v3 grant API can leave broken rows. Their missing role would cause the
        # owner's whole list request to fail, not just authentication for those IDs.
        delegations = self._delegations(old, known)
        self._permit(delegations)
        for row in delegations:
            if row.kind == "application" and not row.direct_only:
                user_id, entry_id = quote(row.user_id, safe=""), quote(row.id, safe="")
                known.note("delegations", row.snapshot())
                self.identity.delete(f"/users/{user_id}/application_credentials/{entry_id}")
                self.say(f"removed application {row.id} referencing a retired role")
        remaining = self._delegations(old, known)
        if any(row.kind == "application" and not row.direct_only for row in remaining):
            raise Refused("Applications still reference an old role; stop concurrent issuance and run it again")
        self._permit(remaining)
        for role in sorted(old):
            # Deleting a role silently deletes its assignments, so look once more.
            if any(g.role == role for g in _assignments(self.identity)):
                raise Refused("An old role was assigned again; run the command again")
            self.identity.delete(f"/roles/{role}")
        self._verify(before, old, "e. old roles deleted")

    # ── back ───────────────────────────────────────────────────────────────

    def rollback(self, path, *, write):
        """Recreate the old roles, rules and assignments. Needed before an older Afterglow release runs."""
        known = Snapshot.load(path)
        state = read_state(self.identity)
        names = known.data["retired"]
        ids = {old: state.named(name) for old, name in names.items()}
        successors = known.data["successors"]
        projections = self._projections(state)
        restore, gone = [], []
        for grant in known.grants():
            kept = all(grant.as_role(role) in state.grants for role in successors[grant.role])
            present = ids[grant.role] and grant.as_role(ids[grant.role]) in state.grants
            if not present:
                (restore if kept else gone).append(grant)
        for old, name in names.items():
            if ids[old] is None:
                self.say(f"create role {name}; it gets a new ID instead of {old}")
        self.say(f"restore {len(restore)} assignments")
        for grant in gone:
            self.say(f"not restored, access was taken away since: {grant}")
        for grant in projections:
            self.say(f"manager group, gets project_member instead of member: {grant}")
        if not write:
            self.say("dry run: nothing was changed")
            return

        for old, name in names.items():
            if ids[old] is None:
                row = next(row for row in known.data["roles"] if row["id"] == old)
                body = {"role": {"name": name, "description": row.get("description") or ""}}
                self.identity.request("POST", "/roles", json=body)
                ids[old] = read_state(self.identity, grants=False).named(name)
        ignore = set(ids.values())
        before = effective_rights(self.identity, ignore)
        for prior, implied in known.data["rules"]:
            if prior in names or implied in names:
                rule = f"/roles/{ids.get(prior, prior)}/implies/{ids.get(implied, implied)}"
                if not self.identity.exists(rule):
                    self.identity.put(rule)
        self._verify(before, ignore, "roles and implied rules restored")

        for grant in restore:
            if all(self.identity.exists(grant.as_role(role).path) for role in successors[grant.role]):
                self.identity.put(grant.as_role(ids[grant.role]).path)
        member = next(old for old, name in names.items() if name == "project_member") if projections else None
        for grant in projections:
            self.identity.put(grant.as_role(ids[member]).path)
        self._verify(before, ignore, "assignments restored")

        for grant in [*known.grants("added_grants"), *projections]:
            self._remove_added(known, grant, ids)
        for prior, implied in list(known.data["added_rules"]):
            self.identity.delete(f"/roles/{prior}/implies/{implied}")
            known.forget("added_rules", [prior, implied])
        self._verify(before, ignore, "additions of the migration removed")

        back = {new[0]: ids[old] for old, new in successors.items() if new}
        rows = [
            {**row, "before": row["after"], "after": replace_ids(row["before"], ids)} for row in known.data["stored"]
        ]
        for row in self.store.apply(rows) if back else ():
            self.say(f"stored record changed since, left as it is: {row}")
        self.say("rolled back; deleted trusts and access entries cannot be restored")

    def _projections(self, state):
        """Domain manager groups that this release already moved to member.

        An older release accepts nothing but project_member there and refuses every sign-in to the
        domain otherwise, so member goes away again even when a dry run was the only thing that ran.
        """
        member = state.named("member")
        groups = {row["id"] for row in self.identity.rows("/groups", "groups") if _is_projection(row)}
        return sorted(
            g
            for g in state.grants
            if g.role == member and g.actor == "group" and g.actor_id in groups and g.scope == "domain" and g.inherited
        )

    def _remove_added(self, known, grant, ids):
        if grant.actor == "user" and grant.scope == "project" and not grant.inherited:
            rows = [r for r in _applications(self.identity, grant.actor_id) if r["project_id"] == grant.scope_id]
            blocked = [r["id"] for r in rows if r["id"] not in set(self.accepted)]
            if blocked:
                self.say(
                    f"kept beside the old role, to avoid possible access entry deletion on direct revocation: {grant};"
                    f" to remove it, run the rollback again with --accept {' '.join(blocked)}"
                )
                return
        # Only when an old role holds the place, so nobody loses access.
        if any(self.identity.exists(grant.as_role(role).path) for role in ids.values()):
            self.identity.delete(grant.path)
            known.forget("added_grants", asdict(grant))


def _is_projection(group):
    return str(group.get("name") or "").startswith(PROJECTION_PREFIX)


def replace_ids(value, mapping):
    """The same JSON value with role IDs exchanged; a list that would repeat an ID keeps it once."""
    if isinstance(value, str):
        return mapping.get(value, value)
    if isinstance(value, dict):
        return {key: replace_ids(item, mapping) if key in _ROLE_KEYS else item for key, item in value.items()}
    if isinstance(value, list):
        result = []
        for item in (replace_ids(item, mapping) for item in value):
            if not (isinstance(item, str) and item in result):
                result.append(item)
        return result
    return value


_ROLE_KEYS = frozenset({"role_id", "role_ids"})
