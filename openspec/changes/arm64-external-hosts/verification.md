# Verification

Changes are based on `76cc31eb2`, confined to `feat/arm64-hosts`.

| Path | Decision / evidence |
| --- | --- |
| Setup and management check | Existing Ubuntu/Debian package and systemd checks are not architecture gates. Setup prints the native architecture and ARM compatibility notice; no driver is installed. The inspection reads CPU architecture/model, Linux `MemTotal` and per-GPU capacity independently of SSH authorization checks. |
| sshd and accounts | Existing config-layout, allow-list, sudo and host-key pinning checks stay in force; passwd/login and scoped key scripts have no architecture selection. Local test doubles cover grant/revoke/duplicate handling; the native end-to-end suite is still pending. |
| Guest tools | `uv`/`uvx` use the existing pinned `0.14.0` AArch64 GNU/musl targets. Both official tarballs matched the installer SHA-256 digests, and both binaries in each archive had little-endian AArch64 ELF64 headers. Linux execution is still pending. |
| APT inventory and package selections | Apt resolves unqualified package names in the guest; inventory uses `dpkg --print-architecture` and retains foreign suffixes. Explicit `:arm64` is accepted; explicit `:amd64` is not rewritten. `dgx-*` joins the protected stack. Retain vendor DGX OS packages; do not run the separate driver/monitoring installer as part of external setup. |
| GPU inventory and telemetry | GB10 samples are documentation-based assumptions, not captures. Missing VRAM, power limit and other sensors are nullable. `MemTotal` is the host usable memory pool, not separate GPU memory. Grace CPU power is not fabricated; Linux counters and exposed thermal readings are independent of NVIDIA fields. |
| GPU device limits and power | Single-GPU GB10 can be booked as a whole. The GPU subset limiter still uses verified NVIDIA PCI/device mappings and systemd isolation and fails closed, not an x86 CPU check. External automatic power remains disabled; reboot still requires explicit permission. Shutdown refuses unavailable compute usage, and does not infer idle from `[N/A]`. |
| UI | Registration review, details, list, timeline and booking use standard architecture values and hardware messages in all nine locales. Known dedicated VRAM sorts first, while unknown/shared capacities sort after it. |

Local focused Python: **223 passed, 26 skipped, 1 deselected**. Focused frontend: **303 passed** (24 files). Svelte check: **0 errors, 15 warnings**. Ruff, catalog freshness and working/index architecture checks passed. Wider non-DB backend: **18,569 passed, 195 skipped, 7 failed**, all seven in the unchanged resize guest suite. The JS orchestration gate failed on local service configuration assertions. The complete release gate was not run successfully.

## Native Ubuntu follow-up

Cached 22.04/24.04 images were identified as `arm64`; four guest-tool cases errored during setup because Docker Desktop could not start, before guest execution. The default Docker socket resolves to the same Desktop runtime; Colima was not installed. No test container was successfully started by this attempt. Do not count this as native verification.

On a working local ARM64 Docker/Colima daemon, run from `backend/` after `uv sync --frozen --extra dev` (the generated names are `tarsus-*` and labeled as tests):

```sh
AFTERGLOW_ALLOW_INSECURE=1 AFTERGLOW_TEST_GUEST_DOCKER=1 \
  uv run --frozen --extra dev pytest -q \
  tests/test_gpu_server_setup_container.py tests/test_reservation_guest_tools_container.py -k '22.04 or 24.04'
```

After those pass, use the separate [real Spark checklist](../../../docs/external-servers.md#ubuntu-arm64--nvidia-dgx-spark-연결-체크리스트) during an approved owner session; this change did not contact a real server.
