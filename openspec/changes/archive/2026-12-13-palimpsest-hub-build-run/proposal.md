# Palimpsest Hub Build & Run

## Why

The Palimpsest packages workspace can browse Hub layers, but members must leave Afterglow to build a Hub image and run it as a VM. Add that workflow without using the administrator's native squashfs builder or expanding package-key authority.

## What changes

- Extend the browser JWT Hub gateway with the exact Build & Run method/path allowlist and bounded admission and lifecycle requests. Keep the established legacy roots, export tickets, and native package credentials unchanged.
- Require Palimpsest Hub 0.3.43 or newer. Add Docker Hub imports, inline Dockerfile builds, pinned HTTPS Git builds, image-job monitoring, and `dev` or `service` VM lifecycle operations. The Run form defaults to `dev`.
- Use Hub receipts and read-only reconciliation for progress. VM acceptance prepares a boot volume; an explicit, separately eligible action starts the server. Do not expose worker-log streaming, local build-context upload, registry/Git credentials, or published-image routes.

## Contract and impact

Upstream authority: [Palimpsest Hub consumer API contract](https://github.com/openstack-afterglow/palimpsest/blob/93665c1ef1bbad99bb368def740c8d1d2df71b3a/docs/afterglow-api-contract.md), read from Palimpsest `origin/dev:docs/afterglow-api-contract.md`. The change-local spec defines the smaller Afterglow browser surface; it does not add a root OpenSpec specs layer. No Hub code, OpenStack provider policy, or Afterglow database migration is part of this change.
