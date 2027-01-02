# Apply renewed external TLS certificates to Kolla HAProxy automatically

## Why

certbot on the deployment host renews the `*.dmslab.re.kr` Let's Encrypt certificate, but Kolla copies `/etc/kolla/certificates/haproxy.pem` into HAProxy only during a `loadbalancer` reconfigure, which restarts HAProxy and Keepalived. No hook connects the two, so every renewal so far needed a manual copy, and a forgotten copy lets HAProxy serve an expiring certificate.

## What changes

- Add `deploy/kolla/operator/afterglow_kolla_operator/haproxy_cert_sync.py`: validate the lineage, update the operator copy and each controller's Kolla source file, reload HAProxy gracefully (master-worker `SIGUSR2`, no container restart), and verify the serial per node and through the VIP.
- Add a systemd service and daily timer plus a certbot deploy hook that starts the service after a renewal.
- Document installation in `deploy/kolla/README.md` and the architecture.

## Impact

No application, schema, or Kolla template change. Installing the files on the deployment host is a separate operator step.
