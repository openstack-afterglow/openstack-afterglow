## Why

A user can see personal Lumen API keys issued in different domains from one settings tab, but the list does not identify where each key was issued.

## What Changes

- Show each personal key’s creation domain and each service key’s owning domain without changing list visibility or permissions.
- Show a short identifier when the domain name cannot be resolved. Mark unrecorded personal key origins as unknown rather than using the current domain.
- Show service key ownership separately from usage domains in administrator usage statistics.

## Impact

The browser consumes optional Lumen list metadata through the existing Afterglow proxy. No Afterglow API routing, schema, or deployment changes.
