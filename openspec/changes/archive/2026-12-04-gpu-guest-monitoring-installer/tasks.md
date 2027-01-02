# Checklist

- [x] Add standalone curl-runnable installer with GPU/OS/driver inspection, safe retain/upgrade choice, automatic or forced driver selection, and DCGM exporter setup.
- [x] Add isolated installer tests for supported and rejected systems, driver choices, and exporter ordering.
- [x] Add Nova UUID as `instance_id` to Prometheus node/DCGM discovery labels and update target tests.
- [x] Correct Helm Prometheus HTTP-SD route.
- [x] Document manual installation, supported OS/architecture, driver/reboot behavior, and scrape prerequisites.
- [x] Run full installer test module, SD target test module, shell syntax check, Helm chart lint, and architecture checks.
