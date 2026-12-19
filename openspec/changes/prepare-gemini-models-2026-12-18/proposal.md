## Why

The December 2026 Gemini catalog updates should work through Lumen without duplicating its production catalog in Afterglow. The browser currently rejects advertised 16 kHz transcription, and the admin registry does not show a model's deprecated catalog status.

## What Changes

- Accept advertised realtime transcription PCM rates (including 8/16 kHz) on the existing Lumen WebSocket contract and keep the capability/session rate match.
- Display deprecated catalog status in the admin inventory and discovery flow. Refresh only the synthetic tutorial catalog with Helium, Carbon and Argon examples.
- Verify Helium effort labels and pass-through; retain Lumen's names, pricing, capabilities and routing as the source of truth.

## Out of Scope

Lumen changes, provider transports, Lyria music, Omni video and any operational rollout; retain the existing decision and audio studio contracts. Publish a PR to dev only.
