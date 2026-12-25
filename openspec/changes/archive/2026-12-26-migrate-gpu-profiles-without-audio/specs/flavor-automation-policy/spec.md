## ADDED Requirements

### Requirement: Per-model audio function removal
An administrator MUST be able to remove the audio function of one GPU profile, or restore it, without changing other profiles. Policy writes MUST refuse an audio function that the saved profile does not have.

#### Scenario: Mixed policy
- **WHEN** one saved profile has no audio function and another still has one
- **THEN** both MUST remain usable and the policy MUST remain saveable

#### Scenario: Stable identity
- **WHEN** the audio function of a profile is removed or restored
- **THEN** its flavor names, IDs and access lists and its reservation fingerprints MUST stay the same

#### Scenario: Interrupted change
- **WHEN** a response is lost or the process ends during the change
- **THEN** applying it again MUST change only what is left

#### Scenario: Flavors without the managed marker
- **WHEN** a flavor of the same GPU model is not managed by Afterglow
- **THEN** it MUST be listed, MUST change only when the administrator selects it, and its earlier request MUST be recorded before the change
