# Tasks: archived-vm-extension

- [x] Confirm the Nova 409 on metadata writes for `SHELVED_OFFLOADED` and the unshelve failure causes on the live dev cloud.
- [x] `effective_schedule`, `restore_offloaded`, deferred intent, `restore_with_deferred`; route/admin unshelve wiring.
- [x] Backend pytest (`test_instance_usage_routes.py`: archived read, deferred extend, restore+apply, failed restore, no-intent unshelve).
- [x] Frontend types/controller/review/section, nine locale keys, vitest case.
- [x] ARCHITECTURE.md, docs/deployment.md.
- [ ] NOT DONE: live end-to-end proof of the new code (the dev backend container runs the old image), commit, archive.
