## Why

Leaving example mode loses the launch page and can strand a signed-in user on a public screen. The login split and entry header also need correct viewport sizing.

## What Changes

- Return to the tab-scoped, same-origin launch page; re-enter normal browser session handling, never promote mock credentials.
- Keep the login split and its header viewport-wide and preserve short/mobile scrolling.

## Capabilities

### Modified Capabilities

- Tutorial exit and public entry layout; no API or permission changes.
