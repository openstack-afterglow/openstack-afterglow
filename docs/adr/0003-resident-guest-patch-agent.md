# ADR 0003: Managed resident guest patch agent

Status: Proposed; design only. This change ships no updater or migration to it.

## Decision

- A managed server opts in at provisioning or through a separately approved onboarding operation. An unprivileged service polls an authenticated release endpoint with jitter and bounded backoff; nothing listens for inbound commands. A per-server identity can read its rollout assignment and submit its own health receipts only. A release assignment is data, not a command.
- Publish immutable artifacts by digest with signed version, hardware/OS compatibility, expiry and rollback policy in the manifest. Use an established signed repository framework (for example TUF), with a pinned trust root, offline threshold signing for root/rollover, separated release roles, expiration and monotonic metadata versions. Verify metadata, artifact digest, version and size locally before staging. Transport authentication alone is insufficient. No remote shell, package URL override or arbitrary script parameters.
- Keep downloads and network access out of the privileged helper. It may install only verified, allowlisted Afterglow guest components into fixed root-owned paths. It verifies the signature again over the exact bytes it installs, prevents symlink/substitution races, takes the booking-state lock, and uses atomic activation. No blanket sudo, cloud credentials or access to renter files. Keep pull credentials outside artifact and log paths.
- Stage in an inactive version slot. Preflight active bookings and maintenance window, snapshot only owned configuration, then health-check the candidate against the local component protocol. Keep the previous verified slot and compatible state. Roll back on timeout or failed health check, cap retries, quarantine the failed digest and report the result. A remote downgrade requires an explicitly signed, bounded rollback assignment; retain the monotonic release watermark. Never drop an active account's protection to make a rollout pass.
- Canary by OS and driver cohort, pause on errors, and support per-instance pause, pin and revocation. Publish desired version, active version, last verification, pending reason and rollout/rollback result without guest secrets. Invalid or unreachable metadata leaves the last healthy version running.
- **Never reboot without explicit permission** tied to that server, operation and maintenance window. If a patch requires rebooting, report it as pending. Neither eligibility nor an approved download implies reboot permission. Expired or revoked approval is not reusable. External/linked servers are out of scope for the first version.

## Acceptance before implementation

Exercise signature, expiry, rotation, replay, interrupted install, rollback, active booking compatibility and independently denied reboot cases in disposable guests. Document the bootstrap trust root, key rotation/recovery ownership and the remediation path if both version slots are unhealthy.
