# Version-control the exact-host external HAProxy frontend override

## Why

Production relies on an operator-only template, `/etc/kolla/config/haproxy/services.d/external-frontend.cfg`, that replaces Kolla's stock suffix-matching (`map_dom`) external frontend after the 2026-11-20 apex-hostname shadowing incident. It existed only on the deployment host, and its stock-then-override rendering made a check-mode run look like a regression.

## What Changes

Add the override to `deploy/kolla/config/haproxy/services.d/external-frontend.cfg`, byte-identical to the deployed file. Document the render order, the check-mode artifact, and the HAProxy restart rule in the Kolla README and `ARCHITECTURE.md`. Add a test that renders the template for the enabled, disabled, and plain-HTTP cases and fails if suffix matching or the stock frontend contract changes.

No runtime change: the deployment host copy is unchanged and is not touched by this change.
