"""Stub single-flavor admission (`nova.find_project_flavor`) from a fixed project catalog.

`find_project_flavor(conn, flavor_id)` answers exactly what `next(f for f in list_flavors(conn) if f.id == id)`
answers (pinned in test_nova_flavor_listing.py), so route tests that used to stub the whole project catalog stub
the same catalog here.
"""

from __future__ import annotations


def project_flavor(flavors):
    """A `find_project_flavor` stand-in over `flavors`; an exception instance is raised instead."""

    def find(_conn, flavor_id, **_kwargs):
        if isinstance(flavors, BaseException):
            raise flavors
        return next((flavor for flavor in flavors if flavor.id == flavor_id), None)

    return find


def stub_project_flavors(monkeypatch, flavors, module="app.services.nova"):
    """Stub both the project choice list and single-flavor admission with the same catalog."""

    def listing(_conn, **_kwargs):
        if isinstance(flavors, BaseException):
            raise flavors
        return list(flavors)

    monkeypatch.setattr(f"{module}.list_flavors", listing)
    monkeypatch.setattr(f"{module}.find_project_flavor", project_flavor(flavors))
