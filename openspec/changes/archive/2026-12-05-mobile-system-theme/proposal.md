# OpenSpec Proposal: mobile-system-theme

## Why
User request (2026-12-05): on mobile the top-right color theme button should not be shown, and the default
system-matching theme should be active there.

## What Changes
1. `stores/theme.ts`: `SYSTEM_THEME_ONLY_QUERY = (max-width: 767px)`, `themeFollowsSystemOnly`, `effectiveTheme`
   (`system` on phones, otherwise the stored preference); `resolvedTheme` derives from `effectiveTheme`. The stored
   `afterglow_theme` value is never erased.
2. `ThemeSelect` (entry bar, docs header) is hidden below 768px with CSS (no SSR flash).
3. `HeaderAccountControls` omits the profile-menu dark switch on phones, since it would have no effect there.

## Out of Scope
- Desktop/tablet theme behaviour, theme tokens, API, deployment.
