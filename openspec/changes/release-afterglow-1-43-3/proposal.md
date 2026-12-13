# Release Afterglow 1.43.3

## Why
Palimpsest users could not import Docker Hub images, build images or start Hub VMs from the dashboard; the Hub API supported it but the browser gateway did not expose those routes.

## What changes
- Palimpsest Build & Run tab: Docker Hub imports, Dockerfile and pinned Git builds, job status, two-phase Hub VM start and lifecycle controls (change `palimpsest-hub-build-run`).
- Imported images default to the `internal` audience (Hub free tier allows two private images per user).
- Requires a Palimpsest Hub whose image policy allows the requested repositories. No SQL migration or configuration change in Afterglow.
