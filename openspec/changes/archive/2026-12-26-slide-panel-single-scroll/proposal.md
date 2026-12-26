# One scroll area in side panels and a readable resident wizard

## Why

The panel that creates resident instances had two or three nested scroll areas, ended 20px above the bottom of the window, hid "Start over" behind its close button, and left most of the height empty. Adding an external server was reported as "linking an existing instance", and its form was one long page.

## What changes

- `SlidePanel` has a header row and one scroll area. It ignores margins that the place where it is rendered gives to its children, and the page behind it does not scroll.
- The wizard titles are in the header row of the panel. Short step lists are not stretched.
- The progress view shows the steps once, uses the height, and has actions for the finished state.
- External servers have their own texts for title, progress and result.
- The external server step has numbered sections; the command and the account data open on demand. The host key section names the key type.
- New external servers are confirmed by their ED25519 host key when they have one. Registered servers keep the key they are pinned to.

## Out of scope

- The cards at the bottom right (`GpuOperationDock` and its store) and the create dialogs of other resources.
