# Release checklist

- [x] Scope the minor release to the checked-in dev changes since 1.33.0.
- [x] Synchronize package, lock, and Helm release metadata and add bilingual changelog entries.
- [ ] Pass the local gate and the exact-SHA dev CI before tagging.
- [ ] Publish the numeric tag and bilingual GitHub Release; verify amd64 images, aliases, and Helm.
- [ ] Production rollout: separately authorized; not started by this change.
