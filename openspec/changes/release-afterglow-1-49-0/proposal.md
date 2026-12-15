# Release Afterglow 1.49.0: one voice-model picker in Audio Studio

## Why
1.47.0 added realtime voice models to Audio Studio as a third tab, so speech, transcription and realtime models still lived behind separate tabs with separate pickers. Users want one list of voice models where the chosen model decides what the page does.

## What Changes
- Audio Studio loads TTS, STT and realtime model lists and shows them in one provider → voice-model picker; each option is suffixed with its kind.
- The selected model's kind shows the TTS, STT or realtime workspace; the mode tabs and per-workspace pickers are removed.
- `RealtimeVoice` takes the studio's selected `model` instead of loading and picking its own list.
- The picker locks while recording or during a live realtime session; when the default kind has no models, the first kind that has models opens.
- i18n: `audioStudio.voiceModel`, `audioStudio.modelLocked` added; obsolete picker/tab keys removed in 9 locales.

## Impact
Frontend only (`AudioStudio.svelte`, `RealtimeVoice.svelte`, chat-studio catalogs, tests, DESIGN/ARCHITECTURE). No API change.
