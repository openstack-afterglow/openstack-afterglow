# Tutorials on real resources

## Why
Tutorials run on example data only. The owner wants a tutorial to work directly on the real resources of the signed-in person, with practice still available.

## What changes
- Starting a tutorial asks for the mode: real resources (first choice) or practice with example data. The last choice is remembered.
- Real mode runs on the current page with the real session, API, project and permissions. Example data is never loaded and nothing reloads.
- The guide only points and explains. Every create, change and delete is a click of the person after a sentence that says what it does. Steps that stop or delete something point only at a resource created in this run.
- A missing element, permission, quota, feature or answer is explained and never blocks. The guide continues by itself when the element appears, and every step can be skipped.
- A frame, a label and a badge in every guide bubble show the mode in both modes.
- A run survives a reload, ends with the session, project or domain, and lists what it created at the end. It never deletes anything.
- Administrator tours that change the platform for others stay practice-only and say why.

## Added on re-application (issue #211)
- A real run fills empty name fields with a `tutorial-` name.
- Personal and account spaces offer no guide of a feature the server refuses there.
- The booking-volume guide (added to dev meanwhile) stays practice-only.
- Short ko/en guides for instances, volumes, networks, k3s and MCP under `/services`.

## Out of scope
Tutorials on phones (below 768 px) stay off, as DESIGN.md decides.
