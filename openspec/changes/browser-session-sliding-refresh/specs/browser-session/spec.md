## ADDED Requirements

### Requirement: Sliding refresh within an absolute lifetime
The backend SHALL issue access JWTs valid for `jwt_access_ttl` (default 3600 s) and refresh JWTs whose expiry on every issue is the minimum of `now + jwt_refresh_ttl` (default 604800 s), `started_at + session_timeout_seconds` (default and maximum 2592000 s), and the native Keystone expiry.

#### Scenario: Refresh extends an active session
- **WHEN** a valid refresh occurs well before the absolute cap
- **THEN** the new refresh expiry is later than the previous one

#### Scenario: Absolute cap
- **WHEN** a refresh is attempted after `started_at + session_timeout_seconds`
- **THEN** the request is rejected with 401 and the session record is removed

### Requirement: HttpOnly refresh credential
The backend SHALL deliver the refresh JWT only as the `afterglow_refresh` cookie (HttpOnly, SameSite=Strict, Path `/api/v1/auth`). Response bodies SHALL NOT contain it. `POST /api/v1/auth/refresh` SHALL authenticate with that cookie alone.

#### Scenario: Missing cookie
- **WHEN** `/api/v1/auth/refresh` is called without the cookie
- **THEN** it returns 401

#### Scenario: Foreign origin
- **WHEN** the cookie refresh comes from an Origin other than `frontend_base_url` or a cross-site fetch
- **THEN** it is rejected (403 or 503) without consuming or rotating the session

#### Scenario: Logout
- **WHEN** logout or logout-all succeeds
- **THEN** the response deletes the cookie

### Requirement: One browser session across tabs
The frontend SHALL share access state between same-origin tabs, serialize cookie rotation across tabs, and adopt only an equal-or-later access issue. A tab without credentials SHALL rejoin from an open peer or by one cookie refresh before route guards redirect to login.

#### Scenario: New tab
- **WHEN** a new tab opens while another tab is signed in
- **THEN** it adopts the peer's session without a login prompt

#### Scenario: Console-log popup with a missing SSR marker
- **WHEN** a console-log popup opens without the non-credential SSR marker while an existing same-origin tab holds a valid session
- **THEN** SSR serves only the console-log app shell, the popup requests peer auth, and it displays the log without redirecting to login
- **AND** other protected routes continue to require the SSR marker

#### Scenario: Refresh rejection while a peer still has an access session
- **WHEN** a credential-less tab's first peer request times out and cookie refresh returns 401, 403, or 404
- **AND** a same-origin peer responds to a second auth request with a valid session
- **THEN** the tab adopts that session without clearing the shared SSR marker or redirecting to login
- **AND** when no peer responds, the rejected marker is cleared and protected routes remain inaccessible

