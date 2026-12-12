# Correct GPU installer delivery contract

## Why

The production URL was observed redirecting to `/login`, but a frontend hook allowlist cannot make a missing static file available. The adapter-node handler serves `build/client` before prerendered and SSR handlers. An unpatched build containing the canonical asset also serves it anonymously, so the prior hook exception did not cause the successful static response. The production redirect's cause remains unverified without the deployed image or ingress chain.

## What Changes

- Remove the ineffective GPU installer exception from the SSR authentication allowlist.
- Keep missing-asset SSR fallthrough and unrelated, unexempted script paths behind authentication.
- Specify that the canonical installer must be included in the production client assets; adapter-node serves it before SSR hooks.
- Replace the hook test that implied it served the static installer with a test for authenticated SSR fallthrough.
- Correct architecture and release notes so they do not attribute the production redirect to the hook.

## Non-goals

- Do not inspect or probe production endpoints, deploy images, or alter ingress.
- Do not create or mutate GPU VMs; live guest verification remains blocked by unavailable GPU capacity.
