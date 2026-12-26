# Checklist

- [x] Add the registration endpoint with Nova lookup, exporter probe, rate limit and Redis store.
- [x] Merge registered instances into the SD targets response with age-gated pruning.
- [x] Add `--afterglow-url` / `AFTERGLOW_URL` registration to the installer, non-fatal and rerun-safe.
- [x] Add backend tests (merge, prune, registration, rejection paths) and installer tests.
- [x] Update `ARCHITECTURE.md`, `docs/api`, and `CHANGELOG.md`.
- [x] Deploy backend and frontend, then verify end to end against a real GPU guest (2026-12-06, see evidence).
- [x] Add `--check`, `--reinstall-driver`, `--yes`, `--skip-monitoring`, `--tui`, `--unattended`, `--reboot` with installer tests (bash 3.2 and 5.2, real pty).
- [x] Real GPU guest (2026-12-06): cloud-init --unattended, --check, whiptail TUI reinstall and --reboot resume (module load blocked until reboot) verified.
- [x] Not verified and not claimed: `curl | bash -s` TUI (docs tell users to run a saved file), Prometheus jobs that read the SD endpoint (production `monitoring_sd_token` is unset and the Kolla dcgm jobs use `openstack_sd_configs`).

## Production rollout evidence (2026-12-06)

- Delta between the running 1.34.0 images (revision `fdf6ebc`) and the rollout images (revision `96f4b6d7`) was only `sd_targets.py` and the installer plus its test; no migration changed.
- Pins: `globals.d/zzzz-afterglow-1.34.0.yml` frontend `sha256:8b224add...0509` and backend `sha256:1019fbbc...6411` replaced the previous digests (file name unchanged, worker pin untouched). Previous file kept in `/etc/kolla/afterglow-release-backups/installer-sd-20261206T085726Z`.
- `kolla-ansible prechecks`/`reconfigure --limit control --tags afterglow --skip-tags haproxy` rc 0 on all three controllers. The stock inventory run was blocked because `dms-compute5` (172.30.0.105) was unreachable during fact gathering, so a temporary copy of `multinode` without that host was used; `/etc/kolla/multinode` is unchanged.
- Runtime: frontend and backend run the new digests on all three controllers (restart count 0, healthy); worker unchanged. Public health 200, `/install-gpu-monitoring.sh` 200 with sha256 equal to the repository file, `.shx` 302 to `/login`, `POST /api/v1/sd/dcgm/register` returns 404 for an unknown UUID and 422 for a malformed one.
- End to end: a `gpu.gtx-1080tix1_1c_2g` guest (the 4c_8g 1080 Ti and TITAN X flavors failed on `vfio ... group is not viable` at dms-compute3/8 and others, unrelated to this change) downloaded the installer from production through cloud-init, ran `--unattended --afterglow-url https://cloud.dmslab.re.kr`, and printed `Registered <uuid> ... "registered":true` with target `<ip>:9400`; driver 470.256.02 and DCGM active. Executing the production backend code from controllers 1 and 2 showed the instance in the shared Redis hash and in the merged SD result (the flavor-derived dcgm group exists for GPU flavors; with that group removed the merge adds `dcgm_exporter` with `registered="true"` from Nova data).
- Cleanup: guest, keypair, security group and boot volume deleted; test registration removed from Redis; temporary files removed from the deployment host.
