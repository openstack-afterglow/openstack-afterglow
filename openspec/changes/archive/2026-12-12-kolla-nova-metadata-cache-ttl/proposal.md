## Why

New OpenStack VMs on `private_provider` booted with cloud-init `DataSourceNone`; Nova metadata requests failed. The 12-10 Kolla override set `backend_expiration_time = 86400`, but Nova's EC2-ID cache sets `expiration_time` to `WEEK = 604800`. oslo.cache rejects the mismatch, returning metadata HTTP 500 and preventing key and hostname injection.

## What changes

- Set Nova API and Nova metadata memcached backend expiration to 604800 seconds in the deploy-host overrides.
- Keep the general 86400-second fragment for Keystone and Placement, and a Nova-specific 604800-second snippet for API and metadata.
- Add a regression assertion that rejects a value below Nova's one-week EC2-ID cache TTL.
- Apply the focused Kolla `nova-api-deploy` reconfigure to the full `control` group and verify container health, effective cache settings, Nova HAProxy backends, and absence of new cache configuration errors.

## Non-goals

- No Nova image rebuild, database migration, Neutron/network change, instance rebuild, or guest reboot.
- Do not change Keystone or Placement TTLs; controller logs showed no matching error in those services.
