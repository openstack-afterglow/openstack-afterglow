# Release Afterglow 1.47.0: unified voice studio

## Why
GPT voice models now run through the realtime API, but the dashboard kept them on a separate "실시간 음성·전사" page apart from the Audio Studio. Users had to know which page served which voice model.

## What Changes
- Audio Studio shows all voice models on one page: `텍스트 → 음성`, `음성 → 텍스트` and a new `실시간 음성` tab for realtime-API models (conversation, live transcription, translation).
- `/dashboard/chat/realtime` redirects (308) to `/dashboard/chat/audio?mode=realtime`; the realtime component renders only as the studio panel.
- Tabs stay fixed while a realtime session or microphone recording is active.
- No backend, API or authorization change.
