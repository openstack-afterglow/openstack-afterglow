- [x] DHSS-aware share network requirement in `create_file_storage`
- [x] Policy error mapping (422/503) with tests
- [x] API docs KO/EN, ARCHITECTURE, CHANGELOG
- [x] Release 1.54.6 and roll DMS Lab
- [x] Live check on 1.54.6 exposed the tenant protocol inference bug
- [x] 1.54.7: NFS markers before Ceph in `_infer_supported_protocols`, tenant-view test
- [ ] Release 1.54.7, roll, live NFS create/grant/delete

Rollout record (DMS Lab, UTC):
- 1.54.6 (`6301a524b`): api `sha256:306a562d…`, frontend `22cbb2f5…`, worker `6d5c5d29…`; pin `zzzz-afterglow-1.54.6.yml`; c1 2026-12-17 02:24:41–02:27:09 (canary, 0 5xx), c3 02:28:59–02:31:45, c2 02:31:45–02:34:08, all rc=0. HAProxy skipped.
- Live member check on 1.54.6 (temp user `nfsqa-1797474886`, deleted with both projects and the auto-created router/network): types as seen by a member were `cephfs`→CEPHFS and `cephfsnfstype`→CEPHFS (DHSS False for both). Typed NFS create returned 422 (type outside NFS policy) — the inference bug; untyped NFS returned 503 `file_storage_share_type_policy_unconfigured`; `cephfs` as NFS returned 422. No 500.
