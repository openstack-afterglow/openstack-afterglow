"""An in-memory Keystone with exactly the calls that ``retired_role_migration`` makes."""

import re
from types import SimpleNamespace
from uuid import uuid4

GRANT = re.compile(
    r"^(?P<inherit>/OS-INHERIT)?/(?P<scope>projects|domains|system)(/(?P<sid>[^/]+))??"
    r"/(?P<actor>users|groups)/(?P<aid>[^/]+)/roles/(?P<rid>[^/]+)(/inherited_to_projects)?$"
)


class FakeIdentity:
    """Stands in for the authorized session; ``writes`` lists every change."""

    def __init__(self):
        self.tables = {name: {} for name in ("roles", "users", "groups", "domains", "projects")}
        self.rules, self.grants, self.members = set(), set(), set()
        self.applications, self.trusts, self.writes = {}, {}, []
        self.tables["domains"]["default"] = {"id": "default", "name": "Default"}
        for name in ("admin", "manager", "member", "reader"):
            self.tables["roles"][name + "-id"] = {"id": name + "-id", "name": name, "domain_id": None, "options": {}}
        self.rules = {("admin-id", "manager-id"), ("manager-id", "member-id"), ("member-id", "reader-id")}

    def get_endpoint(self, **_):
        return "http://identity.test/v3"

    def request(self, path, method, *, json=None, **_):
        if method not in {"GET", "HEAD"}:
            self.writes.append((method, path))
        status, body = self.answer(method, path, json)
        return SimpleNamespace(status_code=status, json=lambda: body)

    def answer(self, method, path, body):
        path, _, query = path.partition("?")
        if path == "/role_assignments":
            system, effective = "scope.system" in query, "effective" in query
            rows = self.effective() if effective else self.grants
            return 200, {"role_assignments": [self.row(g) for g in rows if (g[3] == "system") is system]}
        if path == "/role_inferences":
            priors = {a for a, _ in self.rules}
            return 200, {
                "role_inferences": [
                    {"prior_role": {"id": p}, "implies": [{"id": b} for a, b in self.rules if a == p]} for p in priors
                ]
            }
        if match := re.match(r"^/roles/([^/]+)/implies/([^/]+)$", path):
            return self.toggle(method, self.rules, match.groups())
        if match := GRANT.match(path):
            scope = match["scope"].rstrip("s") if match["scope"] != "system" else "system"
            if match["rid"] not in self.tables["roles"]:
                return 404, {}
            key = (
                match["rid"],
                match["actor"][:-1],
                match["aid"],
                scope,
                match["sid"] or "all",
                bool(match["inherit"]),
            )
            return self.toggle(method, self.grants, key)
        if match := re.match(r"^/groups/([^/]+)/users/([^/]+)$", path):
            return self.toggle(method, self.members, match.groups())
        if path == "/OS-TRUST/trusts":
            return 200, {"trusts": [{k: v for k, v in row.items() if k != "roles"} for row in self.trusts.values()]}
        if path.startswith("/OS-TRUST/trusts/"):
            return 200, {"trust": self.trusts[path.rsplit("/", 1)[1]]}
        if path.startswith("/users/"):
            parts = path.split("/")
            if len(parts) == 3:
                row = self.tables["users"].get(parts[2])
                return (200, {"user": row}) if row else (404, {})
            if len(parts) == 5 and method == "DELETE":
                row = self.applications.get(parts[4])
                if row and row["user_id"] == parts[2]:
                    del self.applications[parts[4]]
                    return 204, {}
                return 404, {}
            uid, kind = path.split("/")[2:4]
            return 200, {kind: [row for row in self.applications.values() if row["user_id"] == uid]}
        table = path.split("/")[1]
        if method == "POST":
            row = {"id": uuid4().hex, "domain_id": None, "options": {}, **body[table[:-1]]}
            self.tables[table][row["id"]] = row
            return 201, {table[:-1]: row}
        if method == "DELETE":
            rid = path.split("/")[2]
            del self.tables[table][rid]
            # Like Keystone: assignments and rules go silently with the role.
            self.grants = {g for g in self.grants if g[0] != rid}
            self.rules = {r for r in self.rules if rid not in r}
            return 204, {}
        return 200, {table: list(self.tables[table].values())}

    @staticmethod
    def toggle(method, rows, key):
        if method == "PUT":
            rows.add(key)
        elif key not in rows:
            return 404, {}
        elif method == "DELETE":
            rows.remove(key)
        return 204, {}

    @staticmethod
    def row(grant):
        role, actor, actor_id, scope, scope_id, inherited = grant
        target = {"system": {"all": True}} if scope == "system" else {scope: {"id": scope_id}}
        if inherited:
            target["OS-INHERIT:inherited_to"] = "projects"
        return {"role": {"id": role}, actor: {"id": actor_id}, "scope": target}

    def closure(self, role):
        found, pending = set(), [role]
        while pending:
            if (current := pending.pop()) not in found:
                found.add(current)
                pending.extend(b for a, b in self.rules if a == current)
        return found

    def effective(self):
        result = set()
        for role, actor, actor_id, scope, scope_id, inherited in self.grants:
            users = [actor_id] if actor == "user" else [u for g, u in self.members if g == actor_id]
            places = [(scope, scope_id)]
            if inherited:
                places = [("project", p["id"]) for p in self.tables["projects"].values() if p["domain_id"] == scope_id]
            result |= {(r, "user", u, *place, False) for r in self.closure(role) for u in users for place in places}
        return result

    def role_names(self, user_id, project_id):
        """What a new token of this user for this project would carry."""
        names = {rid: row["name"] for rid, row in self.tables["roles"].items()}
        return {names[g[0]] for g in self.effective() if g[2:5] == (user_id, "project", project_id)}
