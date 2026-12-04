# Release checklist

- [x] Scope the minor release to the checked-in dev changes; exclude uncommitted GPU monitoring work.
- [x] Synchronize package and Helm release metadata and add bilingual changelog entries.
- [ ] Pass the local gate and exact-SHA dev CI before tagging.
- [ ] Publish the immutable tag and bilingual GitHub Release; verify amd64 images, aliases, and Helm.
- [ ] Verify the production database recovery point, schema, installed roles, and target inventory; then run the authorized Kolla rollout and authenticated smoke checks.
