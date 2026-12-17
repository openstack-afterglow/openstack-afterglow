- [x] Enable the NVIDIA repository before `ubuntu-drivers devices` (install, upgrade, reinstall, TUI)
- [x] Update tests and add an ordering test
- [x] Release 1.55.3 and roll out

## Evidence (2026-12-18 UTC)

- Installer tests: 58 passed (new ordering test: `dpkg -i cuda-keyring` and `apt-get update` precede `ubuntu-drivers devices`).
- Real VM (fresh driverless GTX 1080 Ti, ubuntu:24.04-server): `curl -sfL https://cloud.dmslab.re.kr/install-gpu-monitoring.sh | sudo sh -s - install` installed `nvidia-driver-555` (555.42.06) at first run; `afterglow-gpu status` reported UP TO DATE. Before the fix the same flow installed 470.
- Rollout 1.55.3: recovery point `1.55.3-20261217T161626Z` (a concurrent session's `…T161619Z` applied the same digests); backend `36603bdd…` on all controllers.
