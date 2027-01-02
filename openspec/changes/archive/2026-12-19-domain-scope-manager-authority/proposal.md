# Domain-scope manager authority

## Why

OpenStack does not inherit domain-scope grants into projects. Afterglow stored the domain manager role as a `manager` grant on the canonical Default project and gave every Default manager an inherited `manager` grant on every project in the domain. The owner asked for the standard model: domain managers hold a domain-scope `manager` grant and manage per-project roles explicitly. They also asked for explicit grades (domain owner > domain manager > project owner > project admin) and for system administrators to assign these grades directly on any domain or project.

## What Changes

- Domain manager = direct (non-inherited) native `manager`-bearing grant on the domain (user or group members). Exact `manager` grants on the Default project count until `_sync` migrates them (grant on the domain first, then revoke from Default, then verify the readback).
- The manager projection group now grants inherited `project_reader` (read-only on every project) instead of `manager`. The old manager grant is migrated.
- Project-scope `manager` (and `project_admin`) is the project management grade. Domain managers assign project `manager` and below on any project, including to themselves; project owners and system administrators may too. Project grants never make a domain manager. `manager`-bearing grants on the canonical Default project are refused (422 `manager_requires_domain_scope`), as are implication edges that would make existing inherited or Default-project grants manager-bearing.
- A domain-scope manager without project grants is a domain member and appears in the domain IAM directory.
- System administrators: the admin user screen designates the domain owner (`PUT /api/v1/admin/domains/{id}/owner`). `PUT /api/v1/admin/projects/{project_id}/owner` (from the project access screen) designates the sole project owner on any organization project, including projects without an owner.

## Impact

- No schema change. The first login or role change in each domain performs native writes under the role-graph lease (migration). Managers lose implicit write access to projects; they must grant themselves `project_admin`/`project_member` where needed.
- Production deployment and migration are not part of this change.
