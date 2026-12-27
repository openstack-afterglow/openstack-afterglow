# Manager-only booking instance power policy

Baseline: Afterglow 1.58.30, `c8961515f`. People book an instance, not a power policy. Keep the policy in the domain manager’s creation wizard and add a confirmed change action to the manager list and instance detail. Retain the domain booking-mode card only for existing per-booking domains, without changing domain settings or their API.

Use the existing instance power API. Only eligible Afterglow-managed instances can use the non-resident policy. Policy updates must not displace active or nearby bookings; reconciliation starts eligible powered-off instances switched to resident and only powers down idle guests using the existing safety checks. Preserve the server’s booking lead-time validation, manager authorization and removal guard. No schema, version or production changes.
