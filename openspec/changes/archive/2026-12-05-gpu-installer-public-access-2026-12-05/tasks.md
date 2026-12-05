# Checklist

- [x] Remove the ineffective static-installer exception from the SSR hook and preserve authentication for missing-asset fallthrough.
- [x] Compare an unpatched build containing the byte-identical installer against the patched build; both serve HTTP 200 before hooks.
- [x] Update architecture and OpenSpec contracts; remove the unsupported changelog claim.
- [x] Run 100 focused hook tests, build the SvelteKit adapter, and verify the corrected linux/amd64 smoke container serves the canonical asset byte-for-byte while near-prefix requests redirect to `/login`.
- [x] Record that production 302 cause remains unresolved without the deployed image/ingress, and GPU guest verification remains capacity-blocked.
