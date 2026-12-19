# Tasks

- [x] Copy the deployed override into the repository and confirm it is byte-identical (sha256 prefix `d54a5417`).
- [x] Document the stock-then-override order, the check-mode artifact, and the restart rule.
- [x] Add the rendered-template contract test and confirm it fails when `map_str` is replaced by `map_dom`.
- [x] Apply the pending Lumen HAProxy timeouts (3600s to 21600s). Done 2026-12-07 on all three controllers by writing exactly the lines Kolla's check-mode diff showed into `services.d/lumen-api.cfg` (client, server, tunnel) and `lumen-public.cfg` (server, tunnel), validating with `haproxy -c`, and restarting HAProxy backups first, VIP holder last. `kolla-ansible reconfigure --tags lumen` was not used because its HAProxy reconcile (`loadbalancer check-containers`) would also have restarted ProxySQL, whose container still differs from disk in `users/palimpsest.yaml` (Palimpsest rollout scope).
