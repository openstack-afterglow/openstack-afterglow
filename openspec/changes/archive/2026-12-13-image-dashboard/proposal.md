## Why

The image composer pushes results below the fold and blocks on forced model and capability refreshes. Users need a shorter creation flow and a way to share selected results in their organization.

## What changes

- Compact prompt, model controls, styles and advanced settings, followed by the current result and a paginated shared/owned gallery.
- Display per-run prompt, options and actual usage. Sharing is opt-in and uses Lumen's current domain and owner/project checks.
- Reuse cached catalog and capability data for the current user/project while revalidating. Never persist gallery data.
- Forward only the new gallery, gallery asset and run sharing route shapes. Exercise the Lumen-generated image part in text chat.
