# Topology pages fill the viewport

Owner request: in lane mode the page fits the screen exactly and the content scrolls separately inside; canvas and grid fill the whole screen by default.

Scope: project and administrator topology pages only. All views use the height and width under the app header without page scrolling. Lane view scrolls inside its frame with a sticky network header row and resource column. Canvas and grid surfaces re-fit on view switch, window resize and sidebar fold, and keep the person's zoom and pan otherwise. Mobile (390px) and short windows stay usable.

Out of scope: the hierarchical workbench on `feat/topology-workbench`, API, storage, permissions, version and deployment changes.
