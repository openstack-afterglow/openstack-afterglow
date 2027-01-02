# Tasks

- [x] POSIX prologue and `install` command, with tests under dash/sh and bash -s
- [x] Docs and translations
- [x] Release 1.55.0 and verify the served installer on production

## Rollout evidence (2026-12-17 UTC)

- Tag `1.55.0`; exact-SHA CI and tag Docker/Helm green; api `sha256:c7eb7d9c…`, frontend `sha256:772e674e…`, worker `sha256:4330fbb1…`.
- Recovery point `1.55.0-20261217T073032Z`; pin `zzzz-afterglow-1.55.0.yml`; pull and control reconfigure rc 0; all three controllers run the new backend and frontend.
- Production URL serves `served_afterglow_url='https://cloud.dmslab.re.kr'`; `curl -sfL https://cloud.dmslab.re.kr/install-gpu-monitoring.sh | dash -s - --help` and `| sh -s - --help` printed the new usage from the fetched copy, rc 0, no temporary copy left.
- Not observed: a one-line `install` on a real GPU VM.
