# Design foundation B — loading, data, and numbers audit

Scope: 169 Svelte page entry points in this checkout. This is a source audit; it does not certify layouts, drawers, redirects, or unchanged routes as compliant. Follow-up order below is a core-workflow proxy, not measured traffic. The owner references are `3.png` (floating loading surface) and `4.png`/`5.png` (dashboard before/after); no visual parity claim.

## Implemented in this branch

| Page | Applied | Follow-up |
| --- | --- | --- |
| `/dashboard` | Overview, quota, Drover, trend and announcements reads settle independently; polling skips busy slots; old trend survives range changes (its former range is shown). Recent-instance and quota loading stay in their content areas; quota bars and existing stat/metric summaries use the shared reel. | Measure final slot heights across locales, empty/short/full inventories and responsive breakpoints; audit separately mounted notice and reminder widgets and the combined alert stack. |
| `/dashboard/secrets` | Three list tabs and quota apply independently; refresh preserves settled content; desktop loading is inside `tbody`, with a local compact state and quota slot. | Check heights and tab remount behavior in a browser; quota sentinel/unknown stays non-numeric. |
| `/dashboard/compute/instances` | Table/body and compact in-place first load; existing data stays on same-scope list refresh. | Animate localized result/summary counts and review related panel and secondary reads. |
| `/dashboard/compute/keypairs` | Persistent semantic table with body loader; compact equivalent; existing rows remain during refresh. | Verify responsive spacing and long fingerprints in a browser. |

## Parallel reservation branch — untouched (2)

- `/dashboard/compute/gpu-reservations`: the page still joins settings, capacity, reservations and selector inventories before applying results. Separate the independent readers and retain each prior result on refresh; reserve inline heights for calendar/list/settings/availability; roll only changing numeric summaries.
- `/dashboard/compute/gpu-reservations/resident/[id]`: `GpuResidentDetail` still reads settings before its grouped booking/flavor/image/network reads and enters a loading branch on reload. Preserve owner/ID guards and required identity dependencies, but separate independent metadata/history/metrics, keep the settled detail visible, and roll actual metrics (never missing-sample placeholders).

## Local verification

- Targeted Vitest: 135 passed across 11 files, including delayed quota and Key Manager siblings, retained data and reduced motion.
- `svelte-check`: 0 errors, 17 warnings in 11 unchanged files. `i18n:check`: 0 errors/warnings; `i18n:scan`: 0 hard-coded Korean lines; experience catalog and architecture checks passed.
- No authenticated browser visual verification, full `test:gate`, live cloud or datastore verification. No external resources created.

## Remaining (163) — inventory, not a compliance finding for every page

1. Common resource tables next: images, networks, routers, floating IPs, security groups, volumes, backups/snapshots, then storage/database/containers. Replace route-body `surface` branches with content slots before changing refresh semantics. Inspect detail drawers separately.
2. Prioritize observed fan-in in network routes, file storage/manage, cluster details, object storage, and backup/snapshot policies. Some joins aggregate completion only (e.g. object storage applies each result before `allSettled`); do not split already-independent rendering just because it contains `Promise.all`. Verify automatic scheduling independently of that barrier.
3. Usage/monitoring and admin next: audit range retention, number formatting/units, and chart/summary owners. The admin auth gate in `admin/+layout.svelte` can still show a route-level orbit; coordinate with the layout owner without exposing private content during authorization.
4. Then chat, IAM/settings, notifications, remaining admin and outside-dashboard pages. Distinguish intentional standalone auth/redirect states from loading that replaces available page chrome.

### Dashboard (67)

- `/dashboard/account`
- `/dashboard/account/activity`
- `/dashboard/account/api-access`
- `/dashboard/account/beta`
- `/dashboard/account/keypairs`
- `/dashboard/account/mcp`
- `/dashboard/account/sessions`
- `/dashboard/activity`
- `/dashboard/chat`
- `/dashboard/chat/audio`
- `/dashboard/chat/decisions`
- `/dashboard/chat/embeddings`
- `/dashboard/chat/images`
- `/dashboard/chat/projects`
- `/dashboard/chat/projects/[id]`
- `/dashboard/chat/settings`
- `/dashboard/chat/tools`
- `/dashboard/compute/images`
- `/dashboard/compute/instances/[id]`
- `/dashboard/compute/instances/[id]/console-log`
- `/dashboard/containers/clusters`
- `/dashboard/containers/clusters/[id]`
- `/dashboard/database/backups`
- `/dashboard/database/instances`
- `/dashboard/database/instances/[id]`
- `/dashboard/drover`
- `/dashboard/drover/[id]`
- `/dashboard/file-storage`
- `/dashboard/file-storage/[id]`
- `/dashboard/file-storage/manage`
- `/dashboard/file-storage/networks`
- `/dashboard/file-storage/security-services`
- `/dashboard/file-storage/snapshots`
- `/dashboard/iam`
- `/dashboard/iam/api-keys`
- `/dashboard/iam/groups`
- `/dashboard/iam/projects`
- `/dashboard/iam/users`
- `/dashboard/instances/[id]`
- `/dashboard/loadbalancers/[id]`
- `/dashboard/my-resources`
- `/dashboard/network/floating-ips`
- `/dashboard/network/loadbalancers`
- `/dashboard/network/loadbalancers/[id]`
- `/dashboard/network/loadbalancers/new`
- `/dashboard/network/networks`
- `/dashboard/network/networks/[id]`
- `/dashboard/network/routers`
- `/dashboard/network/routers/[id]`
- `/dashboard/network/security-groups`
- `/dashboard/network/topology`
- `/dashboard/network/waygate`
- `/dashboard/networks/[id]`
- `/dashboard/notifications`
- `/dashboard/object-storage/buckets`
- `/dashboard/object-storage/buckets/[name]`
- `/dashboard/observability`
- `/dashboard/project-settings`
- `/dashboard/routers/[id]`
- `/dashboard/security-groups`
- `/dashboard/topology`
- `/dashboard/usage`
- `/dashboard/usage-report`
- `/dashboard/volumes`
- `/dashboard/volumes/[id]`
- `/dashboard/volumes/backups`
- `/dashboard/volumes/snapshots`

### Admin (76)

- `/admin`
- `/admin/announcements`
- `/admin/application-credentials`
- `/admin/chat`
- `/admin/chat/domains`
- `/admin/chat/models`
- `/admin/chat/stats`
- `/admin/chat/tools`
- `/admin/chat/users`
- `/admin/database-instances`
- `/admin/database-instances/[id]`
- `/admin/domains`
- `/admin/domains/[id]`
- `/admin/drover`
- `/admin/drover/templates`
- `/admin/events`
- `/admin/file-storage`
- `/admin/flavors`
- `/admin/floating-ips`
- `/admin/gpu`
- `/admin/groups`
- `/admin/hypervisors`
- `/admin/images`
- `/admin/infrastructure-topology`
- `/admin/infrastructure-topology/switches`
- `/admin/infrastructure-topology/switches/[id]`
- `/admin/instances`
- `/admin/layers`
- `/admin/libraries`
- `/admin/libraries/hub-quotas`
- `/admin/loadbalancers`
- `/admin/monitoring`
- `/admin/monitoring/aodh`
- `/admin/monitoring/aodh/settings`
- `/admin/monitoring/ceph`
- `/admin/monitoring/etcd`
- `/admin/monitoring/gnocchi`
- `/admin/monitoring/haproxy`
- `/admin/monitoring/libvirt`
- `/admin/monitoring/logins`
- `/admin/monitoring/memcached`
- `/admin/monitoring/mysql`
- `/admin/monitoring/node`
- `/admin/monitoring/openstack`
- `/admin/monitoring/proxysql`
- `/admin/monitoring/rabbitmq`
- `/admin/monitoring/temperatures`
- `/admin/monitoring/traffic`
- `/admin/monitoring/valkey`
- `/admin/networks`
- `/admin/networks/[id]`
- `/admin/notion`
- `/admin/object-storage`
- `/admin/object-storage/[name]`
- `/admin/orphans`
- `/admin/ports`
- `/admin/projects`
- `/admin/projects/[id]`
- `/admin/projects/[id]/resources`
- `/admin/quotas`
- `/admin/roles`
- `/admin/routers`
- `/admin/secrets`
- `/admin/services`
- `/admin/settings`
- `/admin/subnets`
- `/admin/subnets/[id]`
- `/admin/system-admins`
- `/admin/system-info`
- `/admin/topology`
- `/admin/usage-requests`
- `/admin/user-credentials`
- `/admin/users`
- `/admin/volumes`
- `/admin/volumes/[id]`
- `/admin/waygate`

### Other (including entry, callback, and documentation) (20)

- `/`
- `/auth/callback`
- `/create`
- `/docs`
- `/docs/[slug]`
- `/invitations/[token]`
- `/login`
- `/logout`
- `/lumen/sources/assets/[asset_id]`
- `/lumen/sources/runs/[run_id]/[citation_id]`
- `/oauth/claude/authorize`
- `/oauth/mcp/authorize`
- `/palimpsest/packages`
- `/recover`
- `/recover/[token]`
- `/registrations/[token]`
- `/select-domain`
- `/select-project`
- `/settings`
- `/signup`
