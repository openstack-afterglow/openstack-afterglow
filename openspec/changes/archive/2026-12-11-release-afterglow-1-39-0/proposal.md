# Release Afterglow 1.39.0 (superseded)

## Why
Other users' API keys were listed in a domain manager's personal chat settings; keys of individual users must only be visible to their owner, and to managers on one designated page.

## What Changes
- Tag `1.39.0` at `1c98b8d2` (manager-only API key page `/dashboard/iam/api-keys`; personal settings show only the user's own keys). Docker Build & Push and Helm Chart Release succeeded; GitHub Release published as a pre-release marked superseded.
- Never rolled out on its own: superseded the same day by 1.40.0, which contains it (requires Lumen 0.6.30, which contains 0.6.29).
- The tag name collided with another session's planned 1.39.0 (GPU SSH access); that work shipped later under other numbers.

## Verification limits
Not deployed as 1.39.0. See the 1.40.0 change for production verification.
