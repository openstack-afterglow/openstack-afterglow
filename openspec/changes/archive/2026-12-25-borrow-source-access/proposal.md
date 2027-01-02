# Reach the source project of a borrowed volume

## Problem

`POST .../volumes/loans` answered `503 source_unavailable` for every project a user created. Keystone issues a project token only for a role on that project. `create_project_for_user` grants its owner role to the user (and domain managers through a group), and Personal project creation grants `member` to the user. Neither gives the service account anything, on purpose. It has roles only where an operator assigned them outside Afterglow: the configured admin project, the service project, and possibly older projects made with the cloud's own tools.

## Options

- **Trust from the borrower**: works for every project including Personal ones, needs no new role, ends with the loan. Stops when the borrower loses the role, is disabled or is deleted.
- **`member` for the service account, for one step at a time**: works without the borrower. Changes real membership: a Personal project refuses its own owner while a second member is present, and a crash could leave the role behind.
- **Admin-scoped Cinder call**: an administrator can create a transfer for another project's volume, but accepting always assigns the volume to the project of the token (`context.project_id`). There is no target-project argument, so the return cannot use it.
- **Standing role on every project**: rejected. It would give one credential permanent write access to all tenants for a rare operation, and would break Personal projects.

## Decision

Use the trust. When Keystone definitely refuses it after something was sent, use the one-step role, so the return never depends on the borrower. Record both in SQL132 before use. Prove the trust, the fallback role's existence and the source quota before the volume can leave.
