## Verified locally

- `pytest -q tests/test_resident_telemetry.py tests/test_gpu_external_servers.py tests/test_gpu_external_guest_arm64.py tests/test_gpu_external_reboot.py`: 113 passed, 4 skipped. Includes loopback fake SSH, installer state/retry, manager/domain authorization, removal, DCGM values and legacy fallback history.
- `bash scripts/test-external-dcgm-containers.sh`: 16 scenarios passed on Ubuntu 22.04 and 16 on 24.04 (fake APT/systemd/curl; no network; disposable labeled containers). No test containers remain.
- Vitest `GpuResidentDetail.test.ts ExternalServer.test.ts residentHistory.test.ts`: 39 passed across 3 files.
- Svelte check: 0 errors, 17 warnings. Nine-locale i18n check/scan, experience catalog check, Ruff check/format for changed Python, Bash syntax and architecture check passed.

## Not verified

No real hosts, GPUs, package repositories, NVIDIA package maintainer scripts, live systemd services, or browser responsive flows exercised. No full repository test gate or functional DB stack was run in this isolated scope. No push, PR or deployment.
