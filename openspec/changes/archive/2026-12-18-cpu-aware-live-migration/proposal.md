# CPU-model-aware live migration

## Why

On 2026-12-18 two admin live migrations from dms-compute10 (Xeon E5-2620 v4, `Broadwell-IBRS`) to dms-compute5 (i9-13900K, `Skylake-Client-noTSX-IBRS`) failed after transfer started with `guest CPU doesn't match specification: missing features: pdcm,hle,rtm` and left both instances in ERROR. All hosts use `cpu_mode = host-model`, so a guest exposes its boot host's CPU features; the cluster mixes CPU generations. The request had no explicit target, the Nova scheduler picked the incompatible host, and the server never checked CPU compatibility.

## What changes

- The single-instance `live-migrate` endpoint compares the libvirt CPU model of source and explicit target and requests cold migration to the same target when they differ or are unknown. Without a target, Afterglow plans one (capacity, GPU, CPU model) instead of delegating to the scheduler and refuses with 409 when nothing fits.
- Host drain planning prefers targets with the source CPU model for live candidates and switches to cold migration (reason `cpu_model_mismatch`) when only another model fits.
- The admin UI warns when a live request became a cold migration.

## Scope

No change to Nova `cpu_mode`, aggregates or running guests. Cold migration restarts the guest and needs resize confirmation, as before.
