# Implementation

- [x] Accept a validated firmware type and P2V source on the existing upload endpoint; require private visibility.
- [x] Check RAW/qcow2 headers before Glance and record the minimum boot volume size.
- [x] Refuse public/community visibility for imported images on user and administrator routes.
- [x] Add the localized import dialog and preselect the image in the VM wizard.
- [x] Cover the API, real SDK requests, dialog and wizard handoff with automated tests.

Not verified: a real Glance upload and VM boot on a live cloud.
- [x] Port `464f9af9`..`69d1f93c` to dev `c3b53925`; the CLI example of the guide now sets the marker that the publication guard reads.
