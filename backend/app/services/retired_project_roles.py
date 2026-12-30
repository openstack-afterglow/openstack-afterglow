"""Transition only: the project roles ``project_member`` and ``project_reader`` are no longer used.

``member`` and ``reader`` replace them. Until ``scripts/retire_project_roles.py`` ran in an
installation, old assignments still exist there (and a rollback can bring them back), so readers
treat an old assignment as its successor. Nothing creates, assigns, offers or shows the old roles.

Delete this module and its callers when no installation has the two roles any more.
"""

from collections.abc import Iterable, Mapping

SUCCESSORS = {"project_member": "member", "project_reader": "reader"}


def current_name(name):
    return SUCCESSORS.get(name.casefold(), name) if isinstance(name, str) else name


def current_names(names: Iterable) -> list:
    """Role names as people and policies know them now, in order and without repeats."""
    return list(dict.fromkeys(current_name(name) for name in names))


def current_role_rows(rows: Iterable[Mapping]) -> list[dict]:
    """``{id, name}`` rows for display. An old role disappears beside its successor.

    Alone it keeps its own ID under the new name, so an action on the row still reaches the grant.
    """
    rows = [dict(row) for row in rows]
    present = {row.get("name") for row in rows}
    return [
        {**row, "name": current_name(row.get("name"))}
        for row in rows
        if current_name(row.get("name")) == row.get("name") or current_name(row.get("name")) not in present
    ]


def is_retired(row: Mapping) -> bool:
    return row["domain_id"] is None and row["name"].casefold() in SUCCESSORS


def _successor_ids(catalog) -> dict[str, str]:
    current = {row["name"]: row["id"] for row in catalog if row["domain_id"] is None}
    return {
        row["id"]: current[SUCCESSORS[row["name"].casefold()]]
        for row in catalog
        if is_retired(row) and SUCCESSORS[row["name"].casefold()] in current
    }


def current_id(catalog, role_id):
    return _successor_ids(catalog).get(role_id, role_id)


def current_ids(catalog, role_ids: Iterable) -> set:
    successors = _successor_ids(catalog)
    return {successors.get(role_id, role_id) for role_id in role_ids}


def same_role_ids(catalog, role_id) -> set:
    """The role and the old role it replaces; a grant of either counts as this role."""
    return {role_id} | {old for old, new in _successor_ids(catalog).items() if new == role_id}


def current_catalog(catalog) -> list[dict]:
    """The role graph without the old roles; whatever led to one leads to its successor."""
    successors = _successor_ids(catalog)
    if not successors:
        return catalog
    from app.services.identity_roles import _catalog

    kept = [row for row in catalog if row["id"] not in successors]
    return _catalog(
        kept,
        [
            {
                "prior_role": {"id": row["id"]},
                "implies": [
                    {"id": child}
                    for child in sorted({successors.get(rid, rid) for rid in row["implied_role_ids"]} - {row["id"]})
                ],
            }
            for row in kept
        ],
    )
