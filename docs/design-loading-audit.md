# Design foundation B — loading, data, and numbers audit

Scope: 170 Svelte page entry points on dev `118019592` plus this branch. Direct changes: 21. Reservation exclusions: 3. Other entries: 146. This is a source audit; it does not certify layouts, drawers, redirects, or unchanged routes as compliant. Follow-up order below is a core-workflow proxy, not measured traffic. The owner references are `3.png` (floating loading surface) and `4.png`/`5.png` (dashboard before/after); no visual parity claim.

## Behavior and loading rollout (10)

| Page | Applied | Follow-up |
| --- | --- | --- |
| `/dashboard` | Overview, quota, Drover, trend and announcements reads settle independently; polling skips busy slots; old trend survives range changes (its former range is shown). Recent-instance and quota loading stay in their content areas; quota bars and existing stat/metric summaries use the shared reel. | Measure final slot heights across locales, empty/short/full inventories and responsive breakpoints; audit separately mounted notice and reminder widgets and the combined alert stack. |
| `/dashboard/secrets` | Three list tabs and quota apply independently; refresh preserves settled content; desktop loading is inside `tbody`, with a local compact state and quota slot. | Check heights and tab remount behavior in a browser; quota sentinel/unknown stays non-numeric. |
| `/dashboard/compute/instances` | Table/body and compact in-place first load; existing data stays on same-scope list refresh. | Animate localized result/summary counts and review related panel and secondary reads. |
| `/dashboard/compute/keypairs` | Persistent semantic table with body loader; compact equivalent; existing rows remain during refresh. | Verify responsive spacing and long fingerprints in a browser. |
| `/dashboard/network/networks` | Networks, default network and floating IPs refresh independently; the IP card appears without network inventory and keeps settled rows on failure. Scope and request-order checks discard old replies. | Check browser sizing; the fallback for a missing default network is still implicit. |
| `/dashboard/network/security-groups` | Group list, quota and selected-group instance reads run independently. Quota and instance sections retain settled data; quota values use the shared reel. | Localize and animate remaining rule/instance counts. |
| `/dashboard/volumes` | Volume, snapshot, backup and quota reads no longer share an automatic refresh barrier; persistent table/grid bodies show initial loading. Available summary values roll independently. | Verify responsive measurements; review detail drawers and inline retry for each summary. |
| `/dashboard/usage` | Trend cards and the stats table render and poll independently. Range changes retain previous labeled values; auth changes clear private data. Trend latest values use the shared reel. | Review trend min/max, localized result counts, and a manual refresh affordance. |

| `/dashboard/file-storage` | Quota has its own owner-scoped read: a slow quota no longer holds back list refresh, and a failed refresh keeps the last value. First load sits in the card grid. | The list still uses its own fetch path (not owner-scoped like the quota); detail panel and wizard not reviewed. No number reel on cards. |
| `/dashboard/file-storage/manage` | Storages and library catalogue load and refresh independently; settled storages survive a failed refresh. Prebuilt build actions appear only after the storage inventory is known (both reads are needed). | Browser check of placeholder sizes; surface an inline error/retry for the library catalogue. |

## Loading placement only (11)

| Pages | Applied | Follow-up |
| --- | --- | --- |
| `/dashboard/compute/images`, `/dashboard/network/routers`, `/dashboard/network/loadbalancers` | First-load placeholder in the resource card grid. Image filters stay visible. | Check placeholder heights against the actual cards and audit detail drawers and summaries. |
| `/dashboard/network/floating-ips` | Compact loading card and desktop loading body below persistent columns. | Verify scope ownership and list refresh separately from allocation-dialog inventory. |
| `/dashboard/containers/clusters`, `/dashboard/database/backups`, `/dashboard/file-storage/networks`, `/dashboard/file-storage/security-services`, `/dashboard/file-storage/snapshots` | Existing body and compact placeholders no longer use the full orbit artwork. | Check compact geometry and refresh/error behavior. |
| `/dashboard/volumes/backups`, `/dashboard/volumes/snapshots` | Opened volume's table uses its body loader. | Grouped entry and policy/volume reads still gate parts of the recovery view. Decouple recovery-point inventory from policy and creator enrichment. |

## Parallel reservation branch — untouched (3)

- `/dashboard/compute/gpu-reservations`: audit settings, capacity, booking and selector reads for fan-in. Preserve the existing calendar/list/settings/availability footprint, keep settled data on refresh, and roll actual quota/count changes.
- `/dashboard/compute/gpu-reservations/resident/[id]`: review identity/settings dependencies separately from history/metrics. Preserve owner/ID checks and settled detail on refresh; animate actual metric numbers, never missing samples.
- `/dashboard/compute/gpu-reservations/resident/[id]/settings`: verify each settings area loads in place and retains settled state, while keeping authorization and mutation guards. Coordinate changes with the reservation branch.

## Local verification

- File-storage follow-up: 30 tests passed in 7 files (file-storage routes and components, StatTile).
- Earlier rollout, targeted Vitest: 221 passed in 24 files, including blocked sibling reads, retained refresh/range data and motion accommodations.
- `svelte-check` (rerun after the file-storage follow-up, 8 GB Node heap): 0 errors, 17 warnings in 11 files. Working and staged architecture checks passed.
- Localization: 0 errors/warnings, 0 hard-coded Korean lines; the experience catalog check passed. No message catalog changes were needed.
- No browser visual parity, full `test:gate`, live cloud or datastore verification; no external resources created.

## Issue #212 follow-up: project bucket inventory

- `/dashboard/object-storage/buckets`: active buckets, trash and account totals coalesce refreshes in separate owner-scoped lanes. A pending trash/account read no longer suppresses active refreshes. The active and trash regions load in their card footprint, and account tiles keep successful values during refresh errors; byte usage is passed as a number for the shared reel.
- The object tree and flat tables have six columns (selection, name, size, type, modified, actions); trash has four plus optional selection. Admin bucket rows have five (name, project, count, bytes, actions). Their placeholders cover those spans. Verify other routes and responsive geometry separately.

## Issue #212 follow-up: file storage detail

- `/dashboard/file-storage/[id]`: share and access-rule refreshes have independent queues in the same route/owner boundary. A slow share read does not hide the rules or block their next poll. Rule mutations remain fenced by the current share and update the two areas independently. Settled data remains on refresh errors, and the numeric share size uses the shared reel.
- Verified the access-rule header and cells in target, permission, status, access key, actions order (five columns). Other dynamic/child-row compositions and semantic order still require a separate review. A static AST scan found no duplicate column keys or width mismatches among the 93 fixed headers and 158 statically countable rows it could compare, out of 169 non-topology tables.

## Issue #212 follow-up: cluster detail

- `/dashboard/containers/clusters/[id]`: after metadata confirms a stack exists, the visible resources or events tab polls in its own lane. Slow tab reads do not block detail polling. Tabs, first-load content card, and table headers stay in place; failed refreshes leave settled rows intact. The resource count uses the localized reel only after a successful read. Scope/route changes cancel reads and discard late replies.
- Regression tests compare resource columns with loading and populated rows, cover a blocked sibling poll, and reject an old project response.

## Issue #212 follow-up: administrator Swift inventory

- `/admin/object-storage`: the provider returns rows, completeness, and count inputs together. Totals are derived from complete snapshots only; their tiles use numeric reels. A failed refresh retains the last same-owner snapshot with a warning. Previous-login replies cannot overwrite the current inventory. Both desktop and compact variants are covered. The two bucket detail routes share `ObjectBrowser`; their inventory/metadata polling is tracked separately below.

## Issue #212 follow-up: usage report

- `/dashboard/usage-report`: period report, quota inventory and chat usage publish and poll independently. Range changes retain the prior report with its prior date window and daily average until a new report succeeds. Auxiliary data stays on error and clears on owner change. KPI tiles and both table bodies provide local first-load states; KPI values and changing result counts use the numeric reel.
- Tested a blocked report with quota and chat already visible, independent quota polling, retained report data on range failure, and stale project replies.

## Issue #212 follow-up: instance observability

- `/dashboard/observability`: a same-scope list failure retains the picker and open chart. The shared instance metrics panel gives batched series and summary statistics separate refresh lanes. Each retains its own prior range on a delayed or failed read, marked with its actual range, and the disk capacity value joins the existing metric reels. Resource/owner changes discard previous replies.

## Issue #212 follow-up: table structure

- A Svelte AST source scan found 169 non-topology tables. It could compare 102 header branches and 191 body/placeholder row declarations, including statically countable conditional cells. No width mismatch was found in those comparisons. It could not resolve another 67 headers and 6 rows; nested components and semantic order require rendering or manual inspection.
- Desktop regressions now assert 9 administrator VM cells under 9 headers, with Created, Fixed IP and Floating IP in that order and each IP heading unique. The recovery-point backup and snapshot tables check the populated width, the order of the provenance and method columns, and an empty row spanning all nine columns. Cluster resource row/placeholder widths and Swift desktop/compact behavior were checked separately above.

## Issue #212 follow-up: project database detail

- `/dashboard/database/instances/[id]` and the project drawer: detail, the visible tab's row inventory, auto-backup policy, and enrichment no longer share a refresh barrier. The backup table keeps its own loading and last-read states; slow policy reads do not hide its populated rows. Policy and restore controls stay guarded until the inputs they need are known. Detail keeps its last same-owner record on transport failure (not on 404); storage size uses the numeric reel.
- Tested the delayed backup policy with visible backup rows, retained table conditions, and scope/targeted refresh behavior. Administrator database detail has a different controller and still needs review.

## Original remaining inventory (139) — see later follow-up for current coverage

1. Project details and drawers, then remaining inventory: cluster details, object browser/admin inventory, database instances and related panels. Prioritize actual render fan-in, and check whether independent response handlers still share a polling barrier.
2. Usage report, observability, topology and admin resource pages: replace full-content art with local bodies, keep metrics on period changes, and use numeric props instead of formatted placeholder strings.
3. Then IAM/settings, notifications, chat and outside-dashboard routes. Separate intentional standalone auth/redirect states from loading that replaces available chrome. Coordinate the admin auth gate with the layout owner rather than showing private content before authorization.

### Dashboard (44)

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
- `/dashboard/compute/instances/[id]`
- `/dashboard/compute/instances/[id]/console-log`
- `/dashboard/database/instances`
- `/dashboard/drover`
- `/dashboard/drover/[id]`
- `/dashboard/iam`
- `/dashboard/iam/api-keys`
- `/dashboard/iam/groups`
- `/dashboard/iam/projects`
- `/dashboard/iam/users`
- `/dashboard/instances/[id]`
- `/dashboard/loadbalancers/[id]`
- `/dashboard/my-resources`
- `/dashboard/network/loadbalancers/[id]`
- `/dashboard/network/loadbalancers/new`
- `/dashboard/network/networks/[id]`
- `/dashboard/network/routers/[id]`
- `/dashboard/network/topology`
- `/dashboard/network/waygate`
- `/dashboard/networks/[id]`
- `/dashboard/notifications`
- `/dashboard/object-storage/buckets/[name]`
- `/dashboard/project-settings`
- `/dashboard/routers/[id]`
- `/dashboard/security-groups`
- `/dashboard/topology`
- `/dashboard/volumes/[id]`

### Admin (75)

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

## Issue #212: header order review (source read, partial)

Header order was compared with row cells by reading the source for the tables whose column keys live elsewhere or are conditional. No order mismatch was found in the tables that could be compared. This is not a rendered check, apart from the admin instances and volume recovery tables covered by tests.

Not verified for semantic order, so treat as open:

- Palimpsest Asset Search (Hub, packages, environments) and Hub artifacts (layers, builds, exports).
- Palimpsest package inventory (the `size` header against the latest-push cell) and package versions.
- Waygate client and attachment tables.
- Object trash, recent instances (IP and flavor cells), Windows setup, admin groups (domain column), project usage, chat rate buckets.
- Any other dynamic or child-component composition not listed in the tests.

## Issues #211–#212 follow-up — dev `8cf2e9b83`

This pass follows the requested screen groups in order. It does not certify the entire route inventory or every state within these groups.

| Priority | Applied in this branch | Still open |
| --- | --- | --- |
| 1. Admin DB detail | A tab can render its inventory while detail is pending; refresh dispatches detail and the visible tab independently. Transient same-owner errors retain data; authorization loss and 404 invalidate the affected snapshots. A compact selector replaces the tab strip on phones. Backups: name, status, size, created, actions (5); databases: name, actions (2); users: name, databases, actions (3). | Validate the connection and overview states in the browser and add motion for the remaining displayed values. |
| 2. Object browser | Bucket totals, listing and trash do not gate one another. Totals now roll as numbers; filter and view options are available via disclosure instead of displacing the first rows. File names, type and actions wrap. Desktop file order: selection, name, size, type, modified, actions (6); trash: optional selection, name, deleted, size, actions. | Measure final compact toolbar with populated rows, long paths, open inspector and column resizing. Review separate trash polling and all-results search. |
| 3. Detail drawers | Project volume and snapshots load separately and retain settled data on same-owner transient failures. Snapshot desktop columns are name, status, size, actions (4). | Confirm the populated drawer at all three widths; audit instance, K3s, network and other remaining drawers separately. Existing project DB drawer is unchanged. |
| 4. IAM | Group members settle independently of candidates. Add needs both reads; remove needs a current member list, not the candidate directory. Member table order: user, email, actions (3); group list order: name, description, member count, actions (4). Both tables allow wrapping within the available width. | Recheck the list with the drawer open (especially the smallest desktop content width), long translations/identifiers, and review other project and admin IAM pages. |
| 5. Settings | Infrastructure runtime values and policies apply independently; transient same-owner errors leave values in place and lock writes to the failed section. Phone destinations use a selector. | Tighten phone content start and review other destinations and the account settings modal; the infrastructure check does not validate those surfaces. |
| 6. Notifications | Announcements and quota warnings load in separate owner-scoped lanes. Announcement history has a stable card; long titles and senders can wrap. The usage limit feature, locale request and notice rendering are unchanged. | Recheck longer localized quota notices and cold authentication/recovery; complete per-section repeat-refresh review. |
| 7. Chat | History, active runs, models, usage, agents and workspaces start independently. History appears before run recovery; a late recovery cannot override a newer user selection. | Recheck cold load across login/scope change and other chat routes; measure the additional requests relative to the prior bootstrap. |

### Browser measurements

Loopback Vite and Playwright Chromium with simulated API responses, external requests blocked. Widths 1440/1920/390 and heights 1080/1080/844 CSS px. This measures example states, not production authorization or an exhaustive UI matrix. “First” is the top of the measured content area, not its completion time. A drawer top is relative to its viewport placement. Earlier runs are explicitly identified when a follow-up layout has not been remeasured.

| Example | First content top (1440 / 1920 / 390) | Result |
| --- | --- | --- |
| Admin DB backups | 176 / 176 / 177 | Populated rows and matching desktop column order. No document or inspected local overflow after the mobile tab selector replaced the overflowing tab strip. |
| Object tree, long file name | 217 / 217 / 286 (before moving view and sort into the disclosure) | No document or local horizontal overflow; desktop order matched. Earlier mobile start exceeded 25%; post-change populated measurement required. |
| IAM group members | 73 / 73 / 16 (drawer header) | Populated three-column member table, no local overflow there; the underlying 1440px group list still overflowed by 44 px with the drawer open (down from 197 px). No document overflow. |
| Admin infrastructure settings | 224 / 224 / 267 (runtime section) | No document or local overflow. The measured section starts below the 25% target on mobile. |
| Notifications | 168 / 168 / 164 | Populated announcement card, including expanded long sender; no document or local overflow in the populated run. |
| Chat | 48 / 48 / 48 | Conversation appeared with no document or local overflow in the populated run; incomplete stub usage payload raised a widget error. No cold-load certification. |
| Volume drawer | Not measured | Controller and component regressions cover a delayed sibling; populated browser geometry remains open. |

The last browser rerun confirmed DB, IAM and infrastructure settings. It did not display the expected final fixture rows for the object browser, volume drawer, notification or chat; their earlier measurements are not final-layout acceptance.

### Checks and scope limits

- Targeted Vitest: 254 passed across 12 files. The subsequent settings/IAM rerun passed 49 tests, and the final DB/IAM/config/guide rerun passed 44 (overlapping sets). `svelte-check` after the mobile settings typing fix: 0 errors, 19 warnings. Localization check and scan passed; no new hard-coded console text. Working and staged architecture guards passed.
- Full `npm run test:gate` stops at the experience catalog on fetched dev `8cf2e9b83`. A read-only regeneration comparison identifies exactly two missing keys from the separate usage-limit notice release (`notifications.language`, `notifications.languageFailed`). The generated artifacts were not changed in this pass. Full unit, contract and functional layers did not run through the gate.
- #211: bilingual topology and opt-in instance traffic guides (disabled/absent deep links return 404); shared-storage clone guide expanded. The public server site configuration reads the existing `[network_traffic].enabled` setting as a boolean. Topology workbench and usage-limit implementation are unchanged. Live exercises, resource cleanup and unrelated existing guides are outside this request.

## Issue #212 follow-up: drawers beside lists and IAM reads (after 1.58.47)

Mock tutorial data (IAM: simulated API replies), Playwright Chromium, 1440×900, 1920×1080 and 390×844, reduced motion. English unless noted. This covers the screens listed here, not every route or state.

**Cause of the 44px overflow.** With a drawer open at 1440px the page keeps about 510px for its list. The English IAM group table needed 554px; Korean fitted, so only some languages showed it. Wider tables overflowed the same way.

**Shared rule.** `insetPanel.ts` sets `data-page-narrow` on the root while an open inset pane leaves the page under 1072px. Tables opt in with `narrow-table` and mark secondary cells `narrow-secondary`; those columns return when the drawer closes. The DOM is not swapped, so focus and the pressed row stay. `fit-table` lets many-column admin tables wrap instead of holding one line per cell.

| List with its drawer open | Overflow at 1440 before → after | Columns kept beside the drawer |
| --- | --- | --- |
| IAM groups (en, ko, vi, sw) | 44 → 0 (en) | name, members, actions |
| IAM projects (en, ko; simulated replies) | 3 left (en; ko 0) with the rule applied; 54 → 0 closed | name, status, actions |
| Instances | 514 → 0 | selection, name, status, actions |
| Admin instances | 980 → 0 | selection, name, status |
| Database instances | 394 → 0 | selection, name, status, actions |
| Networks | 243 → 0 | name, status, actions |
| Admin flavors | 211 → 0 | name, vCPU, RAM, actions |
| Volumes, admin volumes, admin roles | not measured before → 0 | identity, status or badges, actions where present |
| Routers, file storage | 0 → 0 | card lists, unchanged |

At 1920 and 390 the listed screens measured 0, and no document overflow was found. The phone tab strip of the database drawer still scrolls sideways (149px) by design. Closed at 1440: admin instances 340 → 0, admin volumes 392 → 0, admin roles 346 → 0, admin overview domain table 880 → 60.

**Independent reads.** IAM login (policy, providers), IAM invitations (invitations, project choices), IAM project members (members, role choices) and the k3s Stampede tab (node groups, events) show each part when it arrives and keep the last values when a refresh fails. A 403 clears them. Changes stay locked until the reads they depend on are current.

**First screen.** The volumes page drops its tab row when volumes are the only tab. On phones a lone filter button shares its row with the next control.

**Still open**

- The English IAM project list still overflows by 3px beside its drawer at 1440.
- The same columns rule is applied but not measured with an open drawer in: admin load balancers and admin Drover clusters. The mock data does not reach them.
- Not checked: K3s, hypervisor, image, topology and reservation drawers, the inside of every drawer tab, and languages other than those named above.
- Content still starts below 25% of the height, mock banner included: admin overview (1124 at 1440), admin users (457), admin volumes (380), hypervisors (342), admin instances (265), and most phone lists (network list, volumes). Some of these have summary cards above the table that count as content; they need a layout decision.
- Combined reads remain in account project settings, project ownership, agent and extension managers, MCP gallery, physical switches, the snapshot and backup recovery pages, and reservation screens.
- Full `npm run test:gate`, live data and Safari/Firefox were not run.
