# Release checklist

- [x] Commit the remaining dev work and synchronize 1.35.0 metadata.
- [ ] Pass the full local gate and exact-SHA CI.
- [ ] Publish the numeric tag and bilingual GitHub Release; verify images, aliases and Helm.
- [ ] Production rollout to the DMS Lab controllers (backup, migration 112, Kolla reconfigure units).
- [ ] Verify the IOMMU host play is installed in the operator package and registered in stock `kolla-host.yml`.
