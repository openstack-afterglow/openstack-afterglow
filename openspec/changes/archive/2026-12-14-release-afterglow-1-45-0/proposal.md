# Release Afterglow 1.45.0

## Why

Model names in the admin model list mixed styles (for example `GPT-6.3 Astra` next to `gpt-6.2-astra`), and the only way to change a display name was a direct Lumen API or database edit.

## What Changes

- The admin model list gets an **Edit name** action that patches the Lumen model's `display_name` through the existing admin model route. An empty name clears the override so the API ID is shown. Rejections keep the typed draft and never show the upstream body.
- Operator data change (2026-12-14): the GPT-family rows registered with mixed-case display names (`gpt-6.3-astra`, `gpt-image-2.6-*`, `gpt-transcribe`, `gpt-4o-mini-tts`, `gpt-realtime-2.1`, `gpt-realtime-2.1-mini`, `gpt-live-1.1`, `gpt-realtime-translate`) now display their lowercase API IDs.
