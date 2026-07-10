# Lessons

Patterns and corrections captured during development.

## pydantic-settings env var mapping

`pydantic-settings` v2 only matches env var names against the field name
unless you set an explicit `env_prefix`. A field named `storage_root` will
match `STORAGE_ROOT` but not `LABDATA_STORAGE_ROOT`. Always set
`env_prefix="labdata_"` (or similar) so env vars follow the conventional
`UPPER_SNAKE_CASE` namespace pattern.

## Typer single-command inlining

Typer 0.26+ inlines a Typer app when it has exactly one registered
command — the subcommand becomes the top-level command and `--help`
shows its help, not a list of subcommands. To force group mode, register
an empty `@app.callback()` or add a second subcommand.

## EAV with typed columns

For faceted metadata search, splitting the value into `value_text`,
`value_numeric`, and `value_datetime` columns is worth the extra columns:
- `value_text` covers most free-form strings
- `value_numeric` lets us range-scan numeric fields (retention time,
  intensities) without casting
- `value_datetime` lets us range-scan acquisition dates natively
- Full-text search becomes a simple `ILIKE '%q%'` on `value_text`

The alternative (single JSONB column) is more flexible for ad-hoc fields
but loses both range queries and the ability to constrain the
`ontology_term` FK to a single column.

## Test isolation in DB-backed tests

A test fixture that copies fixture data to a unique tmp path is NOT
enough for content-deduplicated tables — the content_hash is unique, so
two copies of the same file content collide. Either:

- Use a `clean_db` autouse fixture that truncates test data tables
  (preserve ontology terms), OR
- Generate unique test data per test

We use the truncate approach because it lets us keep stable, hand-written
fixtures (e.g. `tiny.mzML`).

## Local Postgres on Mac

A locally-installed Postgres on macOS can occupy port 5432 by default,
shadowing the docker Postgres. Map the docker port elsewhere (we use
5433) and set `LABDATA_DATABASE_URL` accordingly to avoid surprise
connection errors.

## MzML namespace-agnostic xpath

mzML uses a namespace. xpath like `//instrumentModel` won't match.
Either register the namespace via `namespaces={"mzml": "..."}` and use
`//mzml:instrumentModel`, OR use `local-name()` everywhere
(`//*[local-name()='instrumentModel']`). The `local-name()` form is
easier to copy between instruments and doesn't need to know the URI.
