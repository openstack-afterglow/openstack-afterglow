## Why

The owner finds the image studio unattractive and slow: a large creation card pushes generated images below the fold, run results and browser job history occupy separate sections, and every gallery card crops to 4:3 behind a WebGL waiting effect while the original files download.

## What Changes

- The studio opens as an edge-to-edge gallery with a one-row header and `mine` / `shared` tabs. Each image keeps its own aspect ratio in justified rows; space is reserved from stored dimensions.
- The prompt is a small bar docked at the bottom. Typing moves the same input to a centered overlay (full screen below `768px`) holding model, size, quality, count, style, advanced options, attachments and sharing. `Esc` closes it and keeps the draft.
- The current run and this browser's earlier unfinished, failed or canceled runs are tiles in the grid. The separate "work result" and "this browser's jobs" sections are removed.
- Prompt, author, options, usage and cost appear only on hover or focus and in a detail viewer with a large image first and details at the side.
- Finished images use a plain placeholder, load only near the viewport with at most four concurrent downloads, and reuse cached object URLs across tabs.
- One function (`imageRendition`) decides which file a view shows: the WebP thumbnail in the grid and the preview in the viewer when the server lists them, else the full file. Saving always reads the full file.
- The Lumen proxy forwards `If-None-Match` for image downloads and keeps the private cache headers of gallery images.

## Non-goals

- Video: the product has no video generation or video gallery storage in the image studio, so none is added.
- Backend thumbnail generation (it belongs to Lumen) and model list ordering.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `image-studio`: page layout, composer, job presentation and image loading.
