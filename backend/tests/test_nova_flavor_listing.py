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


def test_an_access_checked_connection_never_uses_the_unfiltered_listing_for_project_admission():
    conn = _conn(access_check=True)

    assert [f.id for f in nova.list_flavors(conn)] == ["f-public", "f-private"]
    assert nova.project_flavor_visibility(conn) == {"f-public": True, "f-private": False}
    conn.compute.get.assert_not_called()
    conn.compute.get_flavor_access.assert_called()


def test_the_operator_catalog_has_no_project_filter_so_it_may_use_the_fast_path():
    conn = _conn(access_check=True)

    assert {f.id for f in nova.list_catalog_flavors(conn)} == {"f-public", "f-private"}
    conn.compute.flavors.assert_not_called()
