# Release Afterglow 1.46.0

## Why

The provider key pool dialog explained every field in long paragraphs, showed per-key usage only inside expanded cards, and gave no way to see which stored key a row is.

## What Changes

- Compact pool layout: policy selector at the top, one row per key with masked key hint (Lumen `key_hint`), status, monthly usage, last use and order; up/down reorder writes contiguous `priority` values; inline weight under the weighted policy; advanced fields behind "Details" and the edit dialog. No existing action was removed.
- Requires Lumen 0.6.41 (`key_hint` on admin credential responses); older Lumen shows no hint.
