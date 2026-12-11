# Tasks: mobile-system-theme

Base: dev 4e2c880f.

- [x] Theme store phone rule and `effectiveTheme`; ThemeSelect hidden below 768px; profile-menu switch omitted on phones.
- [x] Store tests: per-query matchMedia mock; stored choice ignored on phones but kept; live switch across the phone width.
- [x] DESIGN.md, ARCHITECTURE.md, CHANGELOG [Unreleased].
- [x] Chromium check (system light, stored dark): 390×844 landing and login are light with no theme button; 1280×800 keeps the stored dark and shows the button.
- [ ] NOT RUN locally: Docker-backed contract/functional gates (CI covers).
