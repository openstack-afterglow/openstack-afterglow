# GPU exporter on tenant networks and served installer origin

## Why
- `cobalt-summit-edec2c` (GPU flavor, tenant network `192.168.0.0/24` behind a router, floating IP `172.30.100.249`) could not register: `_scrape_address` picked the tenant fixed address, which Afterglow cannot route to (connect timeout), while the floating IP serves DCGM samples. The endpoint returned 502 and the sanitizer replaced its detail with `내부 서버 오류`, hiding the actionable reason. Prometheus SD targets used the same unreachable address.
- `curl -fsSL -o install-gpu-monitoring.sh https://<afterglow>/install-gpu-monitoring.sh` needed `--afterglow-url` to register. The served installer should default to the Afterglow origin that served it, like a k3s-style install script.

## What changes
- `_scrape_address`: prefer a fixed address on a network without a floating IP (directly routed provider network, previous private-first rule within it), then the floating IPv4, then the previous rule over all fixed addresses. Used by SD targets and the registration probe.
- The registration 502 detail is a safe public detail.
- The canonical installer moves to `backend/app/data/install-gpu-monitoring.sh`. The backend renders it with the configured `app.frontend_base_url` origin at `GET /api/v1/install/install-gpu-monitoring.sh`; the frontend serves `/install-gpu-monitoring.sh` anonymously by proxying that path. Cloud-init embeds the same rendered copy.
- Installer URL order: `--afterglow-url`, `AFTERGLOW_URL`, the remembered URL, then the served origin. A raw source copy has no served origin.
