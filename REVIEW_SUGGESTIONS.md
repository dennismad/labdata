# Project review and suggested improvements

Reviewed 2026-07-13. The project has a clear package layout, typed parser
configuration, useful format fixtures, Alembic migrations, and good separation
between parsing, extraction, persistence, CLI, and web routes. The suggestions
below are ordered by expected risk and value.

## Progress checklist

### Engineering review (10/10 complete)

- [x] Isolate destructive integration tests from development data.
- [x] Enforce managed, content-addressed raw-file storage.
- [x] Make ingestion concurrency-safe with structured partial-failure results.
- [x] Secure web access and raw-file downloads.
- [x] Add indexed PostgreSQL full-text search.
- [x] Correct extraction version and recomputation semantics.
- [x] Unify application version and capability documentation.
- [x] Add reproducible CI and a hardened production image.
- [x] Consolidate query logic and add observability/readiness checks.
- [x] Enforce static typing and explicit test tiers.

### Functionality roadmap (6/12 complete)

- [x] Persistent ingestion history, per-file outcomes, and retry.
- [x] Secure browser upload into managed storage.
- [x] Multi-file browser batches with one consolidated ingestion run.
- [x] Cross-file analytics dashboard for extraction summaries.
- [x] Extraction-value range filters in search.
- [x] Metadata correction with an immutable audit trail.
- [ ] Saved searches and reusable filter links.
- [ ] Bulk selection, manifest export, and archive download.
- [ ] Watched-folder automatic ingestion.
- [ ] Managed vendor-format conversion jobs.
- [ ] Full ontology import and update workflow.
- [ ] Project workspaces with users, roles, and per-record access.

The functionality list is ordered for incremental delivery. Later items such as
vendor conversion and project-level authorization require materially larger
deployment and data-model decisions; each earlier item can ship independently.

## Implementation status

All ten review areas were implemented on 2026-07-13, in the order listed. The
result includes isolated test storage/database safeguards, managed raw-file
storage, concurrency-safe PostgreSQL upserts, secure-by-default shared-key web
access, GIN-backed full-text search, corrected extraction versions, unified
v0.6.0 metadata, CI/container/operations hardening, structured observability,
and static type plus test-tier enforcement.

The shared API key is the appropriate authorization boundary for the current
single-catalog data model. A future multi-tenant version still needs user,
organization, project-membership, and per-record policy tables. Similarly, a
distributed job queue remains a scale-triggered architectural addition rather
than a dependency imposed on this synchronous CLI-oriented release.

## 1. Make integration tests incapable of deleting development data (critical)

`tests/conftest.py` defaults `LABDATA_TEST_DATABASE_URL` to the application's
normal default database (`.../labdata`). The `clean_db` fixture then runs
`TRUNCATE ... RESTART IDENTITY CASCADE`. Running `pytest` while a developer's
normal Docker stack is available can therefore erase its catalog.

Suggested change:

- Give tests a separate database, such as `labdata_test`, in Docker Compose and
  CI.
- Refuse to run destructive fixtures unless the database name ends in `_test`
  (or an explicit opt-in variable is set).
- Create/migrate the test database automatically in a session-scoped fixture or
  a documented test command.
- Prefer transaction rollback for test isolation where possible; reserve
  truncation for tests that truly need committed cross-session state.

## 2. Decide and enforce the raw-file storage contract (high)

`Settings.storage_root` is documented as “where raw files live,” and the web
app creates it, but `ingest_file()` only stores the source path. It does not copy,
move, link, or verify that a file is under `storage_root`. As a result, records
break when an input file is moved or a temporary path disappears. In Docker,
paths provided by a client or another host may not even exist in the app
container.

Suggested change:

- Explicitly choose between a managed archive and an external-file catalog.
- For managed storage, stream/copy to a content-addressed location under
  `storage_root`, fsync and atomically rename it, then persist that managed path.
- For an external catalog, rename the setting/documentation, store a stable URI
  plus storage backend, and add availability/status checks rather than assuming
  a local `Path`.
- In either model, verify size/hash after placement and expose missing/corrupt
  status in the UI.

## 3. Make ingestion safe under concurrency and partial failure (high)

Duplicate detection is currently a query followed by an insert. Two workers can
both observe no existing hash and one will fail the unique constraint during
flush/commit. Similar get-or-create races can occur for instruments, parser
configs, and ontology terms. In addition, the broad extraction catch can leave a
SQLAlchemy session in a failed transaction if an exception originated in a
database flush, while the function still reports `ingested`.

Suggested change:

- Use PostgreSQL `INSERT ... ON CONFLICT` (or savepoints plus targeted
  `IntegrityError` handling) for content hashes and other unique identities.
- Define transaction boundaries explicitly: persist the catalog record
  atomically, then run each extractor in its own savepoint or background job.
- Return structured extraction outcomes (`succeeded`, `failed`, error detail)
  instead of logging and reporting unconditional ingestion success.
- Add concurrent-ingest and database-error tests.

## 4. Add authentication, authorization, and safe download policy (high before deployment)

The web server binds to `0.0.0.0`, has no authentication/authorization layer,
and lets anyone who can reach it browse metadata and download raw files by
integer ID. `file_download()` also serves the absolute path stored in the
database without checking it against an allowed root. This may be acceptable for
a localhost prototype, but it should be an explicit non-production constraint.

Suggested change:

- Add organization/user authentication and per-project or per-file access
  checks before exposing this beyond a trusted machine.
- Resolve download paths and require them to be within the configured managed
  root; never reveal server filesystem paths in 410 errors or exported JSON.
- Use opaque identifiers or signed, short-lived download URLs where appropriate.
- Add audit logging, security headers, request limits, and a documented threat
  model/data-classification policy.

## 5. Implement indexed search that matches the documentation (medium-high)

The README calls the query “full-text,” but `_apply_filters()` performs
`ILIKE '%query%'` on `file_metadata.value_text`. The existing composite B-tree
index on `(key, value_text)` cannot efficiently serve a leading-wildcard search,
so response time will degrade toward a scan as metadata grows. Search also
ignores numeric/datetime values, file names, and extraction data.

Suggested change:

- Add a PostgreSQL generated/search-vector column with a GIN index and use
  `websearch_to_tsquery`, or use a trigram GIN index if substring semantics are
  intentional.
- State the exact query semantics and escape wildcard input if retaining
  `ILIKE`.
- Consider searching file name/path-safe display name, typed metadata, ontology
  labels, and selected extraction fields.
- Add query-plan/performance tests using a realistically sized generated data
  set.

## 6. Fix extraction versioning semantics (medium)

`--bump` always writes `extractor.version + 1`; it does not find the next stored
version. Repeating the command therefore overwrites the same row, despite the CLI
help saying it will “force a new version.” Updating an existing extraction also
does not refresh `computed_at`, so its timestamp no longer represents the latest
computation.

Suggested change:

- Treat the extractor class version as a schema/code version, not a run counter.
- If run history is required, add a separate run/revision identity and retain
  immutable results. Otherwise make reruns explicit upserts and rename/remove
  `--bump`.
- Update `computed_at` on an upsert, and record extractor/package version plus
  failure state for provenance.
- Test multiple consecutive bumps/reruns.

## 7. Establish one source of truth for versions and capabilities (medium)

Git history and the README describe v0.6.0, while `pyproject.toml` and the
FastAPI application report `0.1.0`. The README also hard-codes “114 tests” and
claims full-text behavior that the implementation does not provide. These
inconsistencies make package artifacts, API docs, and diagnostics misleading.

Suggested change:

- Store the package version in one place and read it with
  `importlib.metadata.version("labdata")` in the CLI and FastAPI factory.
- Add a release check that compares tag/package version and verifies the README
  feature claims that matter.
- Avoid hard-coded test counts; describe the coverage areas instead.
- Add a changelog and documented release process.

## 8. Add reproducible CI and production-oriented container builds (medium)

There is no checked-in CI workflow or dependency lock. Dependencies have only
lower bounds, so the same commit can resolve differently over time. The Docker
image installs compilers and headers in the runtime layer, installs the project
editable, and runs as root. Database migrations are tied to every app-container
startup, which becomes unsafe when replicas start concurrently.

Suggested change:

- Add CI for Ruff, unit tests, PostgreSQL integration tests, migration upgrade
  from an empty database, and an Alembic “models vs head” drift check.
- Lock application and development dependencies (or use a constraints file) and
  automate dependency updates.
- Use a multi-stage image, build a wheel, install it non-editably, add a
  non-root user and app healthcheck, and pin the base image by digest for
  controlled releases.
- Run migrations as a separate deployment job; add backup/restore guidance and
  verify restores periodically.

## 9. Improve query structure and observability as data grows (medium)

The two search endpoints duplicate pagination/query construction, and facets
are recomputed globally on every request. There is little runtime telemetry
beyond exception logs, so slow parsing, extractor failures, pool pressure, and
missing source files will be hard to diagnose.

Suggested change:

- Extract a shared validated search-parameter model and query service for both
  full and HTMX responses. Apply the same bounds to partial-route pagination.
- Decide whether facets should reflect active filters; cache or pre-aggregate
  expensive counts when scale requires it.
- Add structured logs with ingest/run IDs, duration and bytes processed;
  metrics for outcomes/latency; and health/readiness endpoints that check the DB
  and configuration state.
- Move long extraction work out of request/CLI transactions into an idempotent
  job queue if files are expected to be large or ingestion concurrent.

## 10. Strengthen the type and test boundaries (lower priority)

The code is annotated, but there is no static type-checking configuration.
`IngestResult.status` is a free-form string, ORM relationships include a dynamic
post-class assignment, and many database behaviors are tested only against one
shared PostgreSQL instance.

Suggested change:

- Add Pyright or mypy in CI; use an enum/literal plus a dataclass or Pydantic
  model for ingestion outcomes.
- Declare all ORM relationships in typed class bodies where feasible.
- Split fast parser/extractor unit tests from marked PostgreSQL integration and
  end-to-end suites, so `pytest` can fail early with a clear prerequisite
  message instead of dozens of connection errors.
- Add property/fuzz tests for malformed parser inputs and explicit resource
  limits for XML/text/binary parsing.

## Suggested implementation order

1. Guard and isolate the test database.
2. Define managed versus external storage and secure downloads.
3. Make ingestion/extraction transactions concurrency-safe and observable.
4. Add access control before any networked multi-user deployment.
5. Replace substring scans with indexed search.
6. Correct extraction and package version semantics.
7. Add CI, dependency locking, and a hardened image/deployment path.

## Original review validation

- `ruff check .`: passed.
- `pytest -q`: 67 tests passed; 12 failed and 35 errored because this review
  environment denied local TCP access to the configured PostgreSQL instance.
  The Docker PostgreSQL container was healthy, so the database-dependent suite
  could not be fully evaluated from the sandbox. This is an environment result,
  not evidence that those tests are defective.
- No source files were changed as part of this review; this document is the only
  added file.
