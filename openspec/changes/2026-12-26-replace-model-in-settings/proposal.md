# Replace a model in the model settings

## Why

The model settings can add, move and remove tier entries, but an administrator who wants another model in the same place has to remove one entry, add another and move it back. Nothing shows where a model is used, so retiring a deprecated model means checking four tiers, seven roles, the title model and the memory model by hand. The model cards list their functions as loose text of different weights.

## What changes

- Every tier entry can be changed in place. A model already in the tier is not offered. Unsaved changes are marked, can be undone, survive a list refresh and a token renewal, and leaving the page asks first.
- "Replace everywhere" on a model card previews every place Lumen reports for the model and what will change, then applies it after confirmation. Deactivating the old model is a separate choice, off by default. The old model is never deleted.
- Entries whose model the provider marks as deprecated or retired, or that Lumen would refuse because the model is inactive, say so and offer the replacement.
- Model cards have one row of equal buttons: edit, replace everywhere, activate or deactivate, and delete. Edit opens one dialog with name, price, kind, capabilities and title model.

## Safety

Existing Lumen 0.6.56 endpoints are enough:

1. `GET admin/models` and `GET admin/model-tiers` are read again. If they no longer match the preview, nothing is sent and the preview is shown again.
2. `PUT admin/model-tiers` replaces all tiers and role defaults in one transaction.
3. `PUT admin/title-model`, then `PUT admin/memory-model`.
4. Only when all of these succeeded and a new read shows no remaining use, `PATCH admin/models/{id}` with `is_active: false`.

The old model stays active until the last step, so stopping after any step leaves every place with an active model. Every step sets a fixed target, so continuing after a failure reads the state again, skips what is already done and sends the rest. A lost response counts as unknown, not as failed.

## Limits

- Lumen has no revision check on `PUT admin/model-tiers`. Two administrators saving within the same moment can still overwrite each other, as before.
- Lumen does not report agents and conversations that name a model directly. The dialog says so next to the deactivation choice.
- Model limits of provider accounts and keys are shown but not changed. The replacement is refused when every active key excludes the successor.
- The recommendation and default chat columns of Lumen are unused since tiers replaced them (migration 043) and are not exposed.
