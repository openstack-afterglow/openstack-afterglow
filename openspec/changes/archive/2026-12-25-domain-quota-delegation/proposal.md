## Why

An administrator cannot raise the Cinder backup count anywhere in the console, and the quota page starts from one project although the owner decided that administrators normally set only the limit of a domain while its manager distributes that limit to projects.

Domain ceilings for native quotas already exist (SQL 092, `domain_quotas.py`): they bound the sum of project limits under the shared graph lease. They lack a backup count, real use, a way to set a limit below the current allocation, reductions while another project is unlimited, and a manager-side way out of a failed native call.

## What Changes

- Add `backups` to the shared Cinder quota fields (project, new-project default, domain limit, personal policy) and `per_volume_gigabytes` as a project-only field. Backup capacity stays derived (3 x volume capacity) and is shown read-only.
- Per-volume-type limits (`gigabytes_<type>` and similar) stay out: their names depend on the deployment, they default to unlimited, and no Afterglow workflow uses them.
- Block only growth above a domain limit. Reductions and unchanged values always pass. A limit below the current allocation needs `confirm_over_allocation`; nothing native is changed by it.
- Reject an unlimited project value under a finite domain limit with its own error code, including the native default a new project would receive.
- Record a definite native rejection (HTTP 4xx) as `failed` without fencing the domain, continue with the other services, and let the manager or administrator retry the unfinished services of the latest operation.
- Snapshot adds use, per-project limits, over-allocation and derived backup capacity.
- The administrator quota page starts from the domains. A single project is edited behind an explicit exception action, and every administrator edit is recorded in the activity log with old and new values.

## Impact

No migration: SQL 136 is not used. Existing routes and response fields stay. The GPU pool keeps its own contract: the domain limit bounds real use at admission, project caps are upper bounds and are not summed.
A manager request for a higher domain limit of the native quotas is not included because it needs a new durable table; the GPU request flow is unchanged.
