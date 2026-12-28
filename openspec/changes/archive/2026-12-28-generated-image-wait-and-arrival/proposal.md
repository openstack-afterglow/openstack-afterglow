# Generated image wait and arrival

Give every generated image one wait-and-arrival effect: a breathing dot grid while it is made, then a reveal once decoded. Covers chat messages and Image Studio (waiting box, run results, gallery, detail dialog). One pair everywhere (fBm breath, Halftone grow) with nine patterns and nine reveals selectable by configuration; the tuning panel is development-only.

Frontend only: WebGL 2 with a 2D/CSS fallback and no new library. State still comes from the run journal and Image Studio runs; no backend, API or Lumen change. Owned design values are recorded in `DESIGN.md`.
