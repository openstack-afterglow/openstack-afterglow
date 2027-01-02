# Remove the audio function from GPU profiles, one model at a time

## Why

Nova claims every PCI alias on its own. `GTX-1080ti:1,GP102-audio:1` can take the GPU of one card and the audio function of another; both functions of a card share an IOMMU group, so the next GPU on that host cannot start. Policy writes already refuse audio companions, but the check covers the whole list: with eight stored profiles that have one, no profile can be saved. Saving a profile without audio would also give all its flavors new IDs.

## What changes

- A profile that loses its audio function keeps the earlier request in `detached_audio`. Flavor IDs, reservation fingerprints and quota request digests are computed from it and stay the same.
- A policy write may keep an audio function that the saved profile has, and may not add one.
- An administrator previews and applies the removal (or the way back) for one named profile. Managed flavors are edited in place; other flavors are listed and only the chosen ones are edited, after their request was recorded.
- Policy and Nova are compared on every run. There is no progress record to become stale.
- A resident with audio may change its size to a flavor of the same GPUs without audio.
- A card with a function held by another server is not counted as free.

## Decisions

- **In place, not replacement flavors.** Nova 2025.2 stores the flavor in the server and the request specification, so running servers, rebuild and unshelve are unaffected. Replacement would change IDs and access lists and take away the flavor that a failed resident change returns to.
- **The policy is saved first.** From then on both requests are accepted as the same GPU model, so there is no moment in which flavors are unusable.
- **The background pass finishes a removal, not a restore.** A restored profile has no record, so that an earlier release can read the policy. A flavor without audio under such a profile stays a conflict, as before.

## Out of scope

Running servers, host VFIO binding, and choosing between free cards of one host, which Placement and Nova decide.
