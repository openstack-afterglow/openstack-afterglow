# Release Afterglow 1.54.4

## Why
Short read authentication reuse is per process; round robin spread one session across three controllers (4-7 of 20 requests reused).

## What changes
- Kolla `afterglow-api` backend: `balance hdr(Authorization)`, `hash-type consistent`; real-HAProxy contract test.

## Impact
Role default only; DMS Lab applies it to the rendered cfg with a graceful reload per host, VIP holder last.
