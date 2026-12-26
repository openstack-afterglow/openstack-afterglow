"""A loopback Keystone for credential tests: the real SDK talks HTTP to it.

It follows Keystone 2025.2 where the code under test depends on it: application
credentials are listed per user and created only by their owner with a non-delegated
token, implied roles are added to a chosen role, and the EC2 routes see EC2 rows only.
The policies are those of production: the generic credential resource, which also holds
second-factor secrets, answers administrators only, and people reach their own EC2 keys
under /users/{id}/credentials/OS-EC2 (creating and deleting need the member role).
"""

import hashlib
import json
import threading
import uuid
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote

from keystoneauth1 import session
from keystoneauth1.identity import v3
from openstack.connection import Connection


class FakeKeystone:
    def __init__(self):
        self.domains, self.users, self.projects = {}, {}, {}
        self.applications, self.credentials = {}, {}
        self.inferences = {"member-id": ["reader-id"]}
        self.role_names = {"reader-id": "reader", "member-id": "member", "admin-id": "admin"}
        # token -> {"user", "project", "methods", "roles", "expired"}
        self.tokens = {}
        self.fail = {}  # path prefix -> HTTP status
        self.truncated = set()  # collection names
        self.unlisted = set()  # access strings that a cached list of Keystone does not show yet
        self.calls = []
        self.app_limit = None
        self.active = self.peak = 0
        self.delay = 0
        self._lock = threading.Lock()

    # ── fixtures ──
    def domain(self, domain_id, name):
        self.domains[domain_id] = {"id": domain_id, "name": name, "enabled": True}

    def user(self, user_id, name, domain_id):
        self.users[user_id] = {"id": user_id, "name": name, "domain_id": domain_id, "enabled": True}

    def project(self, project_id, name, domain_id):
        self.projects[project_id] = {"id": project_id, "name": name, "domain_id": domain_id, "enabled": True}

    def application(self, app_id, user_id, project_id, **extra):
        row = {
            "id": app_id,
            "name": app_id,
            "description": "",
            "project_id": project_id,
            "expires_at": None,
            "roles": [{"id": "reader-id", "name": "reader"}],
            "unrestricted": False,
            **extra,
        }
        self.applications.setdefault(user_id, {})[app_id] = row
        return row

    def credential(self, cred_id, user_id, project_id, kind="ec2", blob='{"access":"AK","secret":"STORED-BLOB"}'):
        self.credentials[cred_id] = {
            "id": cred_id,
            "user_id": user_id,
            "project_id": project_id,
            "type": kind,
            "blob": blob,
        }

    def paths(self, method):
        return [path for verb, path, _ in self.calls if verb == method]

    # ── protocol ──
    def handle(self, method, path, query, body, token_id):
        if path == "/v3":
            links = [{"rel": "self", "href": self.endpoint + "/v3/"}]
            return 200, {"version": {"id": "v3.14", "status": "stable", "links": links}}
        if path == "/v3/auth/tokens" and method == "POST":
            return self.exchange(body)
        for prefix, status in self.fail.items():
            verb, _, start = prefix.rpartition(" ")
            if path.startswith("/v3" + start) and verb in ("", method):
                return status, {"error": {"message": "UPSTREAM-SECRET-DETAIL", "code": status}}
        token = self.tokens.get(token_id)
        if token is None or token.get("expired"):
            return 401, {"error": {"message": "expired", "code": 401}}
        parts = [unquote(part) for part in path.removeprefix("/v3/").split("/")]
        if parts == ["role_inferences"]:
            if not token.get("admin"):
                return 403, {}
            rules = [
                {"prior_role": {"id": prior}, "implies": [{"id": role} for role in implied]}
                for prior, implied in self.inferences.items()
            ]
            return 200, {"role_inferences": rules}
        if len(parts) >= 3 and parts[0] == "users" and parts[2] == "application_credentials":
            return self.app_routes(method, parts[1], parts[3:], body, token)
        if parts[0] == "users" and parts[2:4] == ["credentials", "OS-EC2"]:
            return self.ec2_routes(method, parts[1], parts[4:], body, token)
        if parts[0] == "credentials":
            if not token.get("admin"):
                return 403, {"error": {"message": "You are not resolved", "code": 403}}
            return self.cred_routes(method, parts[1:], query, body)
        for plural, singular in (("domains", "domain"), ("users", "user"), ("projects", "project")):
            if parts[0] != plural:
                continue
            rows = getattr(self, plural)
            if len(parts) == 2:
                row = rows.get(parts[1])
                return (200, {singular: row}) if row else (404, {})
            found = [
                row
                for row in rows.values()
                if all(row.get(key) == query[key][0] for key in ("domain_id", "name") if key in query)
            ]
            return 200, {plural: found, "links": {}, **({"truncated": True} if plural in self.truncated else {})}
        return 404, {}

    def exchange(self, body):
        source = body["auth"]["identity"].get("token", {}).get("id")
        token = self.tokens.get(source)
        if token is None or token.get("expired"):
            return 401, {"error": {"message": "expired", "code": 401}}
        user, project = self.users[token["user"]], self.projects[token["project"]]

        def domain(row):
            return {"id": row["domain_id"], "name": self.domains[row["domain_id"]]["name"]}

        scoped = f"scoped-{source}"
        self.tokens[scoped] = token
        data = {
            "methods": token["methods"],
            "issued_at": "2026-01-01T00:00:00.000000Z",
            "expires_at": "2099-01-01T00:00:00.000000Z",
            "user": {"id": user["id"], "name": user["name"], "domain": domain(user)},
            "project": {"id": project["id"], "name": project["name"], "domain": domain(project)},
            "roles": [{"id": role, "name": self.role_names[role]} for role in token["roles"]],
            "catalog": token.get("catalog", []),
        }
        if "application_credential" in token["methods"]:
            data["application_credential"] = {"id": "origin", "name": "origin", "restricted": True}
        return 201, {"token": data}, {"X-Subject-Token": scoped}

    def app_routes(self, method, user_id, rest, body, token):
        if user_id not in self.users:
            return 404, {}
        delegated = "application_credential" in token["methods"] or token.get("trust")
        own = self.applications.setdefault(user_id, {})
        if token["user"] != user_id and not token.get("admin"):
            return 403, {}
        if not rest and method == "GET":
            return 200, {"application_credentials": list(own.values()), "links": {}}
        if method == "POST":
            if delegated or token["user"] != user_id:
                return 403, {"error": {"message": "delegated", "code": 403}}
            if self.app_limit is not None and len(own) >= self.app_limit:
                return 403, {"error": {"message": "Unable to create, maximum of 1 exceeded", "code": 403}}
            values = dict(body["application_credential"])
            if any(row["name"] == values["name"] for row in own.values()):
                return 409, {}
            roles = [role["id"] for role in values["roles"]]
            for role in roles:
                roles.extend(extra for extra in self.inferences.get(role, []) if extra not in roles)
            if not set(roles) <= set(token["roles"]):
                return 400, {}
            values["roles"] = [{"id": role, "name": self.role_names[role]} for role in roles]
            row = self.application(uuid.uuid4().hex, user_id, token["project"], **values)
            return 201, {"application_credential": {**row, "secret": "ISSUED-APP-SECRET"}}
        row = own.get(rest[0]) if rest else None
        if row is None:
            return 404, {}
        if method == "DELETE":
            if delegated:
                return 403, {}
            del own[rest[0]]
            return 204, None
        return 200, {"application_credential": row}

    def ec2_routes(self, method, user_id, rest, body, token):
        admin, member = token.get("admin"), "member-id" in token["roles"]
        delegated = {"application_credential", "trust", "oauth1"} & set(token["methods"])

        def ec2(row):
            blob = json.loads(row["blob"])
            return {
                "user_id": row["user_id"],
                "tenant_id": row["project_id"],
                "access": blob["access"],
                "secret": blob["secret"],
                "trust_id": blob.get("trust_id"),
                "links": {"self": f"{self.endpoint}/v3/users/{user_id}/credentials/OS-EC2/{blob['access']}"},
            }

        if not rest:
            if not admin and (token["user"] != user_id or (method == "POST" and not member)):
                return 403, {}
            if method == "GET":
                rows = [ec2(r) for r in self.credentials.values() if r["user_id"] == user_id and r["type"] == "ec2"]
                rows = [r for r in rows if not delegated or r["tenant_id"] == token["project"]]
                return 200, {"credentials": [r for r in rows if r["access"] not in self.unlisted], "links": {}}
            if "application_credential" in token["methods"] or (delegated and body["tenant_id"] != token["project"]):
                return 403, {}
            if body["tenant_id"] not in self.projects:
                return 404, {}
            access = uuid.uuid4().hex
            row_id = hashlib.sha256(access.encode()).hexdigest()
            blob = json.dumps({"access": access, "secret": uuid.uuid4().hex, "trust_id": None})
            self.credential(row_id, user_id, body["tenant_id"], "ec2", blob)
            return 201, {"credential": ec2(self.credentials[row_id])}
        # The row is looked up before the policy, so an unknown key is "not found" for everybody.
        row = self.credentials.get(hashlib.sha256(rest[0].encode()).hexdigest())
        if row is None:
            return 404, {}
        if not admin and (row["user_id"] != token["user"] or (method == "DELETE" and not member)):
            return 403, {}
        if delegated and row["project_id"] != token["project"]:
            return 403, {}
        if method == "DELETE":
            del self.credentials[row["id"]]
            return 204, None
        return 200, {"credential": ec2(row)}

    def cred_routes(self, method, rest, query, body):
        if not rest and method == "GET":
            rows = [
                row
                for row in self.credentials.values()
                if all(row.get(key) == query[key][0] for key in ("user_id", "type") if key in query)
            ]
            extra = {"truncated": True} if "credentials" in self.truncated else {}
            return 200, {"credentials": rows, "links": {}, **extra}
        if method == "POST":
            row = {"project_id": None, **body["credential"], "id": uuid.uuid4().hex}
            if row["type"] == "ec2":
                # Keystone derives the ID of an EC2 row from its access key.
                row["id"] = hashlib.sha256(json.loads(row["blob"])["access"].encode()).hexdigest()
                if row["id"] in self.credentials:
                    return 409, {}
            self.credentials[row["id"]] = row
            return 201, {"credential": row}
        row = self.credentials.get(rest[0])
        if row is None:
            return 404, {}
        if method == "DELETE":
            del self.credentials[rest[0]]
            return 204, None
        if method == "PATCH":
            row.update(body["credential"])
        return 200, {"credential": row}

    @contextmanager
    def serve(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                pass

            def respond(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                route, _, query = self.path.partition("?")
                route = route.rstrip("/")
                with fake._lock:
                    fake.active += 1
                    fake.peak = max(fake.peak, fake.active)
                    if route not in ("/v3", "/v3/auth/tokens"):
                        fake.calls.append((self.command, self.path.removeprefix("/v3"), raw))
                try:
                    if fake.delay:
                        threading.Event().wait(fake.delay)
                    status, value, *headers = fake.handle(
                        self.command,
                        route,
                        parse_qs(query),
                        json.loads(raw) if raw else None,
                        self.headers.get("X-Auth-Token"),
                    )
                finally:
                    with fake._lock:
                        fake.active -= 1
                data = b"" if value is None else json.dumps(value).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for name, content in (headers[0] if headers else {}).items():
                    self.send_header(name, content)
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PATCH = do_DELETE = do_PUT = respond

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            block_on_close = False

        server = Server(("127.0.0.1", 0), Handler)
        self.endpoint = f"http://127.0.0.1:{server.server_address[1]}"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield self
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def connect(self, token):
        entry = self.tokens[token]
        plugin = v3.Token(auth_url=self.endpoint + "/v3", token=token, project_id=entry["project"])
        return Connection(
            session=session.Session(auth=plugin),
            identity_endpoint_override=self.endpoint + "/v3",
            identity_api_version="3",
            connect_retries=0,
        )


def two_domains() -> FakeKeystone:
    """Two domains with equal user names, a system administrator and a plain member."""
    fake = FakeKeystone()
    for domain_id, name in (("default", "Default"), ("tenant", "Tenant")):
        fake.domain(domain_id, name)
        fake.user(f"kim-{domain_id}", "kim", domain_id)
        fake.project(f"lab-{domain_id}", "lab", domain_id)
    fake.user("root", "root", "default")
    fake.tokens["admin-token"] = {
        "user": "root",
        "project": "lab-default",
        "methods": ["password"],
        "roles": ["admin-id", "member-id", "reader-id"],
        "admin": True,
    }
    fake.tokens["kim-token"] = {
        "user": "kim-default",
        "project": "lab-default",
        "methods": ["password"],
        "roles": ["member-id", "reader-id"],
    }
    return fake
