# Defer usage writes rejected by Nova VM state

Avoid repeated schedule writes to shelved-offloaded instances. Keep native schedule/replay fences authoritative; offload satisfies shelving, not deletion. Verify state conflicts, restored eligibility and exact-404 handling without a live cloud.
