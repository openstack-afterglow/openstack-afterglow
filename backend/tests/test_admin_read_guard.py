"""Read-only administrator requests reuse this request's directory reads, never its grant proof.

Authentication and synthetic Keystone are real (the delayed directory harness); only the
administrator route's own data source is the existing fake Redis.
"""

from __future__ import annotations

from collections import Counter
from types import SimpleNamespace

import pytest

from app.api import deps
from tests.test_auth_domain_boundaries import domain_client as domain_client
from tests.test_authority_admin_latency import configure_admin
from tests.test_authority_resolution_latency import delayed_browser as delayed_browser

ADMIN_READ = "/api/v1/admin/monitoring/traffic"
SYSTEM_GRANT = ("roles.list", (), (("system", "all"), ("user", "user")))


def _auth(tokens):
    return {"Authorization": "Bearer " + tokens["token"]}


@pytest.mark.asyncio
async def test_admin_read_does_not_repeat_directory_provenance_but_rereads_the_system_grant(
    delayed_browser, monkeypatch
):
    configure_admin(delayed_browser, monkeypatch, "direct")
    client, tokens, _, _, recorder = delayed_browser
    response = await client.get(ADMIN_READ, headers=_auth(tokens))
    assert response.status_code == 200, response.text
    print("AUTHORITY_ADMIN_READ_DIRECTORY_CALLS=" + str(len(recorder.calls)))
    counts = Counter((label, args, query) for label, args, query, _ in recorder.calls)
    # Account, domain and project provenance come from the authentication that ran moments earlier...
    assert counts[("users.get", ("user",), ())] == 1
    assert counts[("domains.get", ("tenant-a",), ())] == 1
    # ...but the exact system:all grant is read again by the guard, so it is never an earlier proof.
    assert counts[SYSTEM_GRANT] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("revocation", ["system_role", "system_group_membership"])
async def test_admin_read_still_refuses_a_grant_revoked_after_authentication(delayed_browser, monkeypatch, revocation):
    configure_admin(delayed_browser, monkeypatch, "group" if revocation == "system_group_membership" else "direct")
    client, tokens, state, members, _ = delayed_browser
    real = deps._read_guard_operation
    reached = []

    def revoke_before_guard(request, token_info):
        operation = real(request, token_info)
        assert operation is not None, "the read-only guard must share this request's operation"
        reached.append(True)
        if revocation == "system_role":
            state.assignments = [item for item in state.assignments if "system" not in item["scope"]]
        else:
            members["team-0"].clear()
        return operation

    monkeypatch.setattr(deps, "_read_guard_operation", revoke_before_guard)
    response = await client.get(ADMIN_READ, headers=_auth(tokens))
    assert reached
    assert response.status_code == 403, response.text


@pytest.mark.asyncio
async def test_admin_read_still_refuses_a_revoked_native_token(delayed_browser, monkeypatch):
    configure_admin(delayed_browser, monkeypatch, "direct")
    client, tokens, _, _, _ = delayed_browser
    real = deps._read_guard_operation
    from keystoneauth1.exceptions.http import Unauthorized

    def revoke_token(request, token_info):
        operation = real(request, token_info)

        def rejected(*args, **kwargs):
            raise Unauthorized(message="revoked")

        monkeypatch.setattr(deps.keystone, "validate_token", rejected)
        return operation

    monkeypatch.setattr(deps, "_read_guard_operation", revoke_token)
    response = await client.get(ADMIN_READ, headers=_auth(tokens))
    assert response.status_code == 401, response.text


def _request(method, *, principal=None, operation=None):
    state = SimpleNamespace(_guard_principal=principal, _guard_operation=operation)
    return SimpleNamespace(method=method, state=state)


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_a_mutation_never_shares_the_authentication_operation(method):
    principal, operation = {"user_id": "user"}, object()
    assert deps._read_guard_operation(_request(method, principal=principal, operation=operation), principal) is None


def test_only_the_principal_this_request_authenticated_shares_its_operation():
    principal, operation = {"user_id": "user"}, object()
    request = _request("GET", principal=principal, operation=operation)
    assert deps._read_guard_operation(request, principal) is operation
    assert deps._read_guard_operation(request, dict(principal)) is None  # a copy or another principal
    assert deps._read_guard_operation(None, principal) is None  # a direct guard call
    assert deps._read_guard_operation(_request("GET", principal=None, operation=operation), principal) is None
