# Release Afterglow 1.43.1

## Why
Let users find and add skills from skills.sh (search or a pasted `npx skills add …` command), preview the SKILL.md and import its instructions only.

## What Changes
- Tag `1.43.1` at `484c8162` (merge of the skill directory onto 1.42.4; tag 1.43.0 at `2f91c07f` predated 1.42.4 and was not rolled out). Docker Build & Push succeeded. Digests: api `sha256:5a0971e8…`, frontend `sha256:2f6db59d…`, worker `sha256:7c932b46…`. GitHub Release 1.43.1 (ko/en).
- Not rolled out on its own: another session released 1.43.2/1.43.3 meanwhile, and 1.44.0 (which contains this change) was rolled out instead. Lumen 0.6.31 (skill directory API, migration 046) was rolled 2026-12-13 10:37:42–10:44:42Z.

## Verification limits
Lumen directory routes were verified against live skills.sh and GitHub (search, resolve, fetch of four skills). The authenticated settings screen was verified with mocks only.
