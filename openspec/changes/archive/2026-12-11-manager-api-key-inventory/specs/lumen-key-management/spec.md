## ADDED Requirements

### Requirement: Personal settings isolate key owners

The chat settings API keys tab SHALL show only the signed-in user's personal keys. Domain managers SHALL retain their domain credit-pool card on this tab.

#### Scenario: A manager opens personal settings

- **WHEN** a manager opens the chat settings API keys tab
- **THEN** it shows their own keys and requests neither the service-key list nor the member inventory

### Requirement: Domain manager key inventory

The dashboard SHALL expose API key management under User & access management only to current domain managers. Lumen SHALL define the inventory scope and Afterglow SHALL verify manager authority before forwarding the exact GET member inventory route.

#### Scenario: A manager reviews the current domain inventory

- **WHEN** a current domain manager opens API key management in a scoped workspace
- **THEN** the service-key list identifies creators and supports issuing and revoking service keys
- **AND** the member personal-key list identifies owners in the current home domain and shows only read-only metadata, never secrets

#### Scenario: Authority or method is not allowed

- **WHEN** a non-manager requests the inventory, or a caller attempts a member-key write
- **THEN** Afterglow rejects the request without contacting Lumen
