"""Flavor listing: the plain-JSON fast path must be indistinguishable from the SDK path, never wider."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.services import nova

ROWS = [
    {
        "id": "f-public",
        "name": "m1.small",
        "vcpus": 2,
        "ram": 4096,
        "disk": 20,
        "os-flavor-access:is_public": True,
        "extra_specs": {"hw:cpu_policy": "shared"},
    },
    {
        "id": "f-private",
        "name": "gpu.large",
        "vcpus": 8,
        "ram": 32768,
        "disk": 100,
        "os-flavor-access:is_public": False,
        "extra_specs": {},
    },
]


def _sdk_flavor(row):
    return SimpleNamespace(
        id=row["id"],
        name=row["name"],
        vcpus=row["vcpus"],
        ram=row["ram"],
        disk=row["disk"],
        is_public=row["os-flavor-access:is_public"],
        extra_specs=row["extra_specs"],
    )


def _conn(*, response=None, error=None, access_check=False):
    conn = MagicMock()
    conn._afterglow_project_id = "project-1"
    conn._afterglow_compute_admin = access_check
    if error is not None:
        conn.compute.get.side_effect = error
    else:
        conn.compute.get.return_value = response if response is not None else _ok(ROWS)
    conn.compute.flavors.return_value = [_sdk_flavor(row) for row in ROWS]
    conn.compute.get_flavor_access.side_effect = lambda flavor_id: (
        [{"tenant_id": "project-1"}] if flavor_id == "f-private" else []
    )
    return conn


def _ok(rows):
    return SimpleNamespace(status_code=200, json=lambda: {"flavors": rows})


def _sdk_only():
    return _conn(response=SimpleNamespace(status_code=406, json=lambda: {}))


def test_fast_path_lists_exactly_what_the_sdk_path_lists_without_building_sdk_resources():
    fast, sdk = _conn(), _sdk_only()

    assert [f.model_dump() for f in nova.list_flavors(fast)] == [f.model_dump() for f in nova.list_flavors(sdk)]
    fast.compute.flavors.assert_not_called()
    sdk.compute.flavors.assert_called_once()
    assert fast.compute.get.call_args.kwargs["microversion"] == nova._FLAVOR_LIST_MICROVERSION
    assert fast.compute.get.call_args.kwargs["params"] == {"is_public": "None"}


def test_fast_visibility_matches_the_sdk_path_and_a_missing_marker_keeps_the_sdk_default_of_public():
    rows = [*ROWS, {**ROWS[0], "id": "f-unmarked"}]
    del rows[-1]["os-flavor-access:is_public"]
    fast = _conn(response=_ok(rows))

    assert nova.project_flavor_visibility(fast) == {"f-public": True, "f-private": False, "f-unmarked": True}
    assert nova.project_flavor_visibility(_conn()) == nova.project_flavor_visibility(_sdk_only())
    fast.compute.flavors.assert_not_called()


@pytest.mark.parametrize(
    "response",
    [
        SimpleNamespace(status_code=406, json=lambda: {"flavors": ROWS}),
        SimpleNamespace(status_code=200, json=lambda: ["not", "an", "object"]),
        SimpleNamespace(status_code=200, json=lambda: {"flavors": "nope"}),
        SimpleNamespace(status_code=200, json=lambda: {"flavors": [{"name": "no-id"}]}),
        SimpleNamespace(status_code="200", json=lambda: {"flavors": ROWS}),
    ],
)
def test_any_irregular_listing_falls_back_to_the_sdk_path(response):
    conn = _conn(response=response)

    assert {f.id for f in nova.list_flavors(conn)} == {"f-public", "f-private"}
    assert nova.project_flavor_visibility(conn) == {"f-public": True, "f-private": False}
    assert conn.compute.flavors.call_count == 2


def test_a_paginated_listing_is_never_truncated_to_its_first_page():
    # Nova stops at its max_limit and points at the rest with rel=next; the SDK path follows it.
    page = SimpleNamespace(
        status_code=200,
        json=lambda: {
            "flavors": ROWS[:1],
            "flavors_links": [{"rel": "next", "href": "http://nova/flavors/detail?marker=f-public"}],
        },
    )
    conn = _conn(response=page)

    assert {f.id for f in nova.list_flavors(conn)} == {"f-public", "f-private"}
    assert nova.project_flavor_visibility(conn) == {"f-public": True, "f-private": False}
    assert conn.compute.flavors.call_count == 2


def test_a_listing_with_only_non_next_links_still_uses_the_fast_path():
    conn = _conn(
        response=SimpleNamespace(
            status_code=200, json=lambda: {"flavors": ROWS, "flavors_links": [{"rel": "self", "href": "http://nova/x"}]}
        )
    )

    assert {f.id for f in nova.list_flavors(conn)} == {"f-public", "f-private"}
    conn.compute.flavors.assert_not_called()


def test_a_transport_error_or_an_incomplete_row_falls_back_to_the_sdk_path():
    broken = _conn(error=ConnectionError("nova unreachable"))
    assert {f.id for f in nova.list_flavors(broken)} == {"f-public", "f-private"}

    incomplete = _conn(response=_ok([{"id": "f-public", "name": "m1.small", "extra_specs": {}}]))
    assert {f.id for f in nova.list_flavors(incomplete)} == {"f-public", "f-private"}
    incomplete.compute.flavors.assert_called_once()


def test_an_access_checked_connection_admits_a_private_row_only_on_a_fresh_native_grant():
    conn = _conn(access_check=True)

    assert [f.id for f in nova.list_flavors(conn)] == ["f-public", "f-private"]
    assert nova.project_flavor_visibility(conn) == {"f-public": True, "f-private": False}
    # The native listing supplies rows and specs; each admission still reads the private ACL, never a cache.
    assert [c.args[0] for c in conn.compute.get_flavor_access.call_args_list] == ["f-private", "f-private"]
    conn.compute.flavors.assert_not_called()

    conn.compute.get_flavor_access.side_effect = lambda _flavor_id: [{"tenant_id": "other-project"}]
    assert [f.id for f in nova.list_flavors(conn)] == ["f-public"]
    assert nova.find_project_flavor(conn, "f-private") is None


def test_an_access_checked_row_without_an_explicit_public_marker_is_decided_by_the_sdk_path():
    rows = [dict(ROWS[0]), dict(ROWS[1])]
    del rows[1]["os-flavor-access:is_public"]
    conn = _conn(response=_ok(rows), access_check=True)

    assert [f.id for f in nova.list_flavors(conn)] == ["f-public", "f-private"]
    conn.compute.flavors.assert_called_once()


PRIVATE_COUNT = 224  # Production DMSLab private flavors (2026-12-20).


def _admin_catalog(private=PRIVATE_COUNT):
    rows = [{**ROWS[0], "id": "pub-0", "name": "pub-0"}] + [
        {**ROWS[1], "id": f"priv-{i:03d}", "name": f"priv-{i:03d}", "extra_specs": {"k": str(i)}}
        for i in range(private)
    ]
    conn = _conn(response=_ok(rows), access_check=True)
    conn.compute.get_flavor_access.side_effect = lambda flavor_id: (
        [{"tenant_id": "project-1"}] if flavor_id == "priv-007" else [{"tenant_id": "other"}]
    )
    return conn


def _nova_paths(conn):
    return [c.args[0] for c in conn.compute.get.call_args_list]


def test_admin_choice_list_makes_one_listing_and_no_per_flavor_spec_or_get_reads():
    conn = _admin_catalog()

    assert [f.id for f in nova.list_flavors(conn)] == ["pub-0", "priv-007"]
    assert _nova_paths(conn) == ["/flavors/detail"]  # Before: + 224 os-extra_specs + 224 GET /flavors/{id}.
    conn.compute.flavors.assert_not_called()
    conn.compute.get_flavor.assert_not_called()
    # Strict project choice lists still read each private ACL fresh (authorization is never cached).
    assert conn.compute.get_flavor_access.call_count == PRIVATE_COUNT


def test_single_flavor_admission_reads_only_that_flavors_acl():
    conn = _admin_catalog()

    assert nova.find_project_flavor(conn, "priv-007").extra_specs == {"k": "7"}
    assert [c.args[0] for c in conn.compute.get_flavor_access.call_args_list] == ["priv-007"]
    assert nova.find_project_flavor(conn, "priv-008") is None
    assert nova.find_project_flavor(conn, "pub-0").id == "pub-0"
    assert nova.find_project_flavor(conn, "missing") is None
    assert conn.compute.get_flavor_access.call_count == 2
    assert _nova_paths(conn) == ["/flavors/detail"] * 4


def test_catalog_name_resolution_never_reads_flavor_access():
    conn = _admin_catalog()

    assert len(nova.list_catalog_flavors(conn)) == PRIVATE_COUNT + 1
    conn.compute.get_flavor_access.assert_not_called()
    assert _nova_paths(conn) == ["/flavors/detail"]


def test_server_list_name_resolution_reads_no_acl_and_skips_the_catalog_when_names_are_embedded():
    from app.api.compute.instances import _resolve_names

    conn = _admin_catalog()
    conn.image.images.return_value = []
    named = SimpleNamespace(flavor_name="priv-100", flavor_id="priv-100", image_id=None)
    named.model_dump = lambda: {"flavor_name": "priv-100", "flavor_id": "priv-100", "image_id": None}
    legacy = SimpleNamespace(flavor_name=None, flavor_id="priv-200", image_id=None)
    legacy.model_dump = lambda: {"flavor_name": None, "flavor_id": "priv-200", "image_id": None}

    _resolve_names([named], conn)
    assert "/flavors/detail" not in _nova_paths(conn)

    rows = _resolve_names([named, legacy], conn)
    assert [row["flavor_name"] for row in rows] == ["priv-100", "priv-200"]  # Foreign-ACL flavor still named.
    conn.compute.get_flavor_access.assert_not_called()
    assert _nova_paths(conn).count("/flavors/detail") == 1


def test_resize_suggestion_reads_acls_only_until_the_first_granted_candidate():
    conn = _admin_catalog()
    catalog = nova.list_catalog_flavors(conn)
    private = [f for f in catalog if not f.is_public]

    assert nova.first_project_visible_flavor(conn, private, "project-1").id == "priv-007"
    assert conn.compute.get_flavor_access.call_count == 8
    assert nova.first_project_visible_flavor(conn, catalog, "project-1").id == "pub-0"
    assert conn.compute.get_flavor_access.call_count == 8


def test_the_operator_catalog_has_no_project_filter_so_it_may_use_the_fast_path():
    conn = _conn(access_check=True)

    assert {f.id for f in nova.list_catalog_flavors(conn)} == {"f-public", "f-private"}
    conn.compute.flavors.assert_not_called()
