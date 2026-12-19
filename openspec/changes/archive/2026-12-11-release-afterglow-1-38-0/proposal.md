# Release Afterglow 1.38.0

## Why
Administrators could not tell in which domain an API key was created because the key lists mixed all domains. Lumen 0.6.28 records and returns the creation domain.

## What changes
- Chat settings and admin user statistics show the creation (or owning) domain of API keys. Display only.
- Requires Lumen 0.6.28 (migration 044). No BFF or SQL change in Afterglow.
