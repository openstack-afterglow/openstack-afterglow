# One operation card for every resource type

## Why

Only GPU bookings, k3s clusters and uploads showed their progress at the bottom right, in three separate docks. Every other change ended in a message that said "requested" and left people to reload the page.

## What changes

- One tracker (`stores/operations.svelte.ts`) and one dock (`components/operations/OperationDock.svelte`). GPU, k3s and upload keep their stores and functions and use the same card.
- The API client publishes accepted changes; `lib/operations/catalog.ts` decides what a request starts and `readers.ts` how its end is recognised. Pages contain no tracking code, except the requests with their own event stream.
- "Done" needs the provider: an absent resource ends a deletion, a stable state ends the rest. A failed read is shown as such. Requests without a readable result say "accepted".
- Reading backs off from 2 to 30 seconds, asks at most five resources per round, pauses in a hidden tab and stops with the last operation.
- Operations belong to the address, session, user, domain and project. They survive a reload in the same tab and are deleted at sign-out. Bodies and answers are never stored.
- Backend: six single reads answer 503 instead of 404 when the provider is down, because the cards take a 404 as the end of a deletion. No schema change.

## Coverage

[`docs/operation-cards.md`](../../../docs/operation-cards.md) is generated from the catalogue. `catalog.test.ts` compares the catalogue with every change route of the API and every request in the frontend source; a request that is in neither table fails the test.

## Out of scope

- Changes made outside this browser session, such as by another person or by the CLI.
- Progress in percent where the provider reports none.
