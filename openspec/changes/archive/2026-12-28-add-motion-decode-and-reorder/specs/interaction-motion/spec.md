## ADDED Requirements

### Requirement: Streaming decode effect
Characters that arrive while a chat answer streams SHALL briefly appear scrambled and resolve left to right, without changing the message DOM text or its layout.

#### Scenario: Real text stays available
- **WHEN** a delta arrives
- **THEN** selection, copy and assistive technology receive the real characters

#### Scenario: No effect
- **WHEN** the message is history, motion is reduced, or the character is in code, math, a link or a diagram
- **THEN** it is shown directly

### Requirement: Shared drag-to-reorder
Orderable lists SHALL share one interaction: lift, drop line, ripple, spring settle, cancel by Escape or outside drop, and keyboard reordering.

#### Scenario: Reduced motion
- **WHEN** reduced motion is requested
- **THEN** only the drop line is shown
