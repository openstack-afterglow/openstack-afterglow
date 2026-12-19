## Implementation Tasks

- [x] Reproduce the stuck-500 behavior and prove `need-app` recovery with a throwaway container from the real `nova_api` image (control stays 500; treatment exits and recovers 5s after the app can load under a restart policy).
- [x] Apply Prometheus retention one controller at a time (WAL replay 2-4 min each); data blocks unchanged.
- [x] Check-mode preview of the service reconfigure on c1 (22 expected changes, no unrelated drift).
- [x] Install systemd drop-ins on the three controllers (`StartLimitIntervalSec=0` verified after `daemon-reload`).
- [x] Roll out uwsgi `need-app` and `backend_expiration_time` in four waves (low-risk APIs, cinder/placement/nova, neutron, keystone), one controller at a time with health/HAProxy/log gates: 12 of 12 gates passed; new Keystone and nova_api memcached writes carry TTL 86400.
- [x] Update `deploy/kolla/README.md` and `ARCHITECTURE.md`.
