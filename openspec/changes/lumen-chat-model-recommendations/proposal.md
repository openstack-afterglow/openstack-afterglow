# Lumen chat model recommendations and work-log scrolling

## Goal

Let administrators configure ranked chat recommendations, the default model, and equivalent-tier fallback groups. Default reasoning effort remains `auto`. Keep model selection and fallback authoritative in Lumen; keep the dashboard work log readable for long runs.

## User-visible behavior

- The chat picker uses the administrator's recommendation order and selects the configured default when no valid saved selection exists.
- The requested order is fable 5.2, opus 5.5, 6.2 terra, and 6 luna, with 6.2 terra as default. The owner supplied candidate `model_name` values `claude/fable 5.2`, `claude/opus 5.5`, `openai/gpt 6.2 terra`, and `openai/gpt 6 luna`; the deployed catalog has not been checked. Confirm exact catalog rows in the admin UI before saving; do not guess IDs.
- Provider failures may fall back only to active, eligible models in the same administrator-defined group, before assistant output begins. The journal records the model switch.
- Expanded execution history shows roughly ten rows at a time and scrolls internally for longer runs.

## Boundaries

- Lumen owns catalog fields, admin API, durable execution, billing attribution, and migration.
- Afterglow owns the admin presentation, picker, event rendering, and execution-history layout.
- No provider credentials or execution authority move into the browser.
- No production deployment or catalog mutation is included.

## Validation

Scoped Lumen tests cover configuration validation, fallback eligibility, pre-output boundary, exhaustion, attribution, and replay. Scoped Afterglow tests cover recommendation ordering/default selection and work-log rendering. Both repositories update architecture/API docs and run their required scoped gates.