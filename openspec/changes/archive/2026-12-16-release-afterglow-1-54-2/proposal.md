# Release Afterglow 1.54.2

## Why
Lumen rejected the Heat stack_create schema (open parameters map) and five Octavia create schemas (`\p{Cc}` patterns), failing `list_available_tools` for users with Afterglow MCP enabled.

## What changes
- Heat parameters become a closed `[{name, value}]` list; patterns use explicit control ranges.
- Registry test: every input schema closes every object and is valid Draft 2020-12.

## Impact
Restores the Lumen cloud tool catalogue.
