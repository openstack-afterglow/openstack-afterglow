## Implementation

- [x] Keep the existing user bubble and render flat assistant replies through streaming completion.
- [x] Keep tool disclosures, message actions and the latest-message control usable. Bound wide Markdown output to per-block scrolling.
- [x] Update chat unit coverage, UI guidance and architecture notes.
- [x] Verify targeted Vitest and Svelte Check; inspect 1440px and 390px light/dark screenshots with the real transcript and composer components.
- [x] Verify keyboard table scrolling, disclosures, copy, regenerate, latest-message navigation and the inline error in the synthetic browser fixture. Remove the fixture.

The browser exercise uses synthetic data. It does not verify authentication, paid inference, or deployment.
