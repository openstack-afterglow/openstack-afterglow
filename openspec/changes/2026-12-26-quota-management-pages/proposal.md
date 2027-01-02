## Why

An administrator sees GPU requests and an empty domain selector on `/admin/quotas`; the project editor is behind "open exception editing". A domain manager finds no quota function at all: the working `IamQuotas` editor is only the last block of the "Monitoring and allocation" tab of the user management page, without a navigation entry, a URL or a link from project management. The API and the role check were never the cause.

## What Changes

- `/admin/quotas` has two linkable tabs: quotas (default) and GPU limit requests with the number of open requests.
- The quota tab lists every domain with limit, sum allotted to projects and real use. `?domain=<id>` opens one domain: its limits and its projects, each with limit, use and an edit panel.
- New `GET /api/v1/admin/domain-quotas`: one bounded answer for all domains. Native reads run in the background with a process-wide bound and a short cache; a domain that is not finished is `pending`, a value that cannot be read is `null`.
- New `GET /api/v1/admin/domain-quotas/{domain_id}/projects`: at most 50 projects of one domain, also for the personal domain, which has no domain limit.
- Domain managers get `/dashboard/iam/quotas` in the navigation and a quota action for every project in project management.
- Budget, conflict, partial failure and retry rules stay on the server and are unchanged. An administrator edit of one project is still recorded as `project.quota_exception`.

## Impact

No migration and no configuration. Existing routes and fields stay.
