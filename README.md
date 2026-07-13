# LabData

A system for ingesting laboratory raw data files (starting with mass
spectrometry), extracting **metadata + structured summaries** as JSON,
enriching with controlled-vocabulary ontology terms, and exposing
both in a faceted web search.

## What's in the box

- **Managed, configurable ingestion.** Raw files are verified into
  content-addressed storage under `LABDATA_STORAGE_ROOT`. Add a new instrument or format by
  dropping a JSON file in `configs/parsers/`. No Python changes.
- **11 file formats** supported out of the box: mzML, mzXML, mzData,
  imzML, MGF, mzIdentML, mzTab, JCAMP-DX, netCDF (AIA/ANDI), FCS
  3.0/3.1, mzMLb JSON sidecar. Nine extractors compute JSONB
  summaries on top.
- **Web UI** with GIN-indexed PostgreSQL full-text search, a Summary column
  showing each file's headline, a cross-file analytics dashboard, an ontology
  browser, and JSON / CSV export of computed extractions.
- **CLI** for migrations, ontology load, ingestion, and re-running
  extractors.
- **Ingestion history** with durable per-file outcomes, parser/extractor errors,
  timing, duplicate/skip counts, browser upload, and browser-based retry.
- **PostgreSQL** storage with proper FKs, a GIN index on the JSONB
  extraction data, and an Alembic migration history.
- **Automated unit, PostgreSQL integration, web, and end-to-end tests** plus
  Ruff and Docker Compose for the full
  stack.

## Quickstart (Docker)

```bash
docker compose up -d --build                       # postgres + app, migrations + ontology run on start
docker compose exec app labdata ingest run /app/tests/fixtures   # 11 files across all formats
open http://localhost:8000                         # web UI
```

## Quickstart (local)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
# point LABDATA_DATABASE_URL at a running postgres
alembic upgrade head
labdata ontology load
labdata ingest run ./tests/fixtures
uvicorn labdata.web.app:create_app --factory --reload
```

## CLI reference

```text
labdata
├── version
├── db
│   ├── upgrade [revision]       Apply migrations (default: head)
│   ├── downgrade [revision]     Roll back (default: -1)
│   ├── stamp [revision]         Stamp without running
│   └── current                  Show current revision
├── ontology
│   ├── load                     Load bundled JSON files into the database
│   └── list [--ontology X]      List loaded terms
├── ingest run PATH              Detect, hash, parse, enrich, persist
│   ├── --pattern '*.mzML'       Glob filter
│   ├── --no-recursive            Don't recurse into subdirs
│   └── --no-extract              Skip the extraction phase
└── extract
    ├── run [file_id]             Re-run extractors on one file or all
    │   ├── --all                 Every ingested file
    │   ├── --extractor NAME      Only this named extractor
    │   └── --format FMT          Limit --all to one file format
    └── list                      List registered extractors
```

## Web UI

- **`/`** — search. PostgreSQL web-style full-text query on original filenames,
  formats, and text metadata values; facets for
  instrument, format, date range, ontology term, "has extractions".
  Each row shows the file's primary headline in a Summary column. Extraction
  metrics can be filtered with inclusive minimum/maximum bounds; filters use
  only the latest version of the selected extractor for each file.
- **`/files/{id}`** — file detail. Path, format, size, hash,
  instrument, parser config, sample list, the full metadata table
  (with ontology pills that expand to show the definition and
  parent), and the Extractions section. JSON and CSV download
  buttons at the top of the Extractions section. Extracted metadata values can
  be corrected with a mandatory reason; typed old/new values, actor class,
  request ID, and timestamp remain visible in an append-only audit history.
- **`/ontology`** — controlled-vocabulary browser. Filter by ontology
  (`?ontology=PSI-MS`), focus a specific term (`?focus=MS:1000031`),
  navigate the parent / child hierarchy. Linked from every term pill
  in the UI.
- **`/ingestion/runs`** — upload raw data files in batches and inspect ingestion history.
  Review individual file outcomes and extraction errors, then retry failed or
  skipped items. Each file is limited by `LABDATA_UPLOAD_MAX_BYTES` (10 GiB by
  default), each batch by `LABDATA_UPLOAD_MAX_FILES` (100 by default), and
  successful files move into managed content-addressed storage.
- **`/analytics`** — catalog totals, format and instrument breakdowns, and
  database-aggregated measurements from the latest version of each extractor.
- **`/healthz` / `/readyz`** — unauthenticated liveness and database/config
  readiness probes. Normal responses include `X-Request-ID`.

### Export endpoints

- `GET /files/{id}/extractions.json` — returns all extractions for a
  file as a stable JSON document. Schema:

  ```json
  {
    "file_id": 1,
    "file_name": "run1.mzML",
    "file_format": "mzML",
    "extractions": [
      {"extractor": "spectrum_stats", "version": 1, "headline": "1,234 spectra · base peak 4.2e7",
       "computed_at": "2026-07-10T14:00:00+00:00", "data": {...}}
    ]
  }
  ```

- `GET /files/{id}/extractions.csv` — flattens the JSONB `data` to
  dotted-key rows. Schema:

  ```
  file_id,extractor,version,computed_at,headline,key,value
  1,spectrum_stats,1,2026-07-10T14:00:00+00:00,1,234 spectra,spectrum_count,1234
  1,spectrum_stats,1,2026-07-10T14:00:00+00:00,1,234 spectra,ms_level_counts.1,1000
  1,spectrum_stats,1,2026-07-10T14:00:00+00:00,1,234 spectra,ms_level_counts.2,234
  ```

## Supported formats

`configs/parsers/` ships with a config for each. The framework
supports any new format by adding a parser (xml/json/text/netcdf/fcs)
and a JSON config.

| Format | Domain | Parser | Notes |
|---|---|---|---|
| mzML | MS | xml | Generic PSI-MS standard. |
| mzXML | MS | xml | Legacy predecessor of mzML. |
| mzData | MS | xml | Original PSI-MS standard. |
| imzML | MS imaging | xml | mzML with per-pixel coordinates. |
| MGF | MS | text | Mascot Generic Format peak lists. |
| mzIdentML | MS identification | xml | PSI-MS peptide/protein IDs. |
| mzTab | MS reporting | text | PSI-MS tab-separated reporting. |
| JCAMP-DX | NMR / IR / UV-Vis | text | ASCII spectroscopy standard. |
| mzMLb sidecar | MS | json | Companion JSON for HDF5-based mzMLb. |
| netCDF (AIA/ANDI) | GC / LC | netcdf | Chromatography interchange. |
| FCS 3.0 / 3.1 | Flow cytometry | fcs | Reads the TEXT segment. |

## Per-format extractions

The framework ships 9 extractors that compute JSONB summaries at
ingest time (or on demand with `labdata extract run`).

| Format | Extractor | Computes |
|---|---|---|
| mzML, mzXML, mzData, imzML | `spectrum_stats` | spectrum count, MS-level distribution, base peak intensity, RT range (min), has chromatogram |
| mzML, mzXML, mzData, imzML | `precursor_summary` | precursor m/z range, charge state distribution, isolation window count (MS2+ only) |
| imzML | `pixel_extent` | distinct pixel count, x/y bounding box |
| MGF | `mgf_summary` | spectrum count, total peak count, charge distribution, precursor m/z range |
| mzIdentML | `peptide_id_summary` | protein/peptide counts, distinct sequences, modifications, search engine + database |
| mzTab | `mztab_summary` | protein rows, small molecule rows, distinct accessions, mode/type |
| JCAMP-DX | `jcamp_summary` | data point count, x range, observe nucleus + frequency, data type |
| netCDF (AIA/ANDI) | `netcdf_summary` | scan count, variable list, RT and intensity ranges, acquisition date |
| FCS 3.0/3.1 | `fcs_summary` | event count, parameter count + names, cytometer, acquisition date |

`spectrum_stats` and `pixel_extent` stream with `lxml.iterparse` so
multi-GB mzML files don't load the whole tree. Every extractor
declares its own `headline(data) -> str` for the search Summary
column.

## Adding a new instrument

The point of the system: no Python changes needed. Suppose a new lab
adds a Thermo Q-Exactive HF-X. Its mzML output uses standard
cvParams, so the bundled `mzml_default` config already works. If you
need extra fields:

1. Copy `configs/parsers/mzml_default.json` to
   `configs/parsers/mzml_thermo_hfx.json`.
2. Adjust the `detection` block (extensions, magic bytes) and the
   `fields` array — add new xpath rules for the new metadata you
   care about.
3. Drop the file in `configs/parsers/`. No restart needed.
4. `labdata ingest run` picks it up on the next file it sees.

A field can reference an ontology term:

```json
{
  "key": "instrument_model",
  "xpath": "...",
  "type": "string",
  "ontology_term": "PSI-MS:MS:1000031"
}
```

`PSI-MS:MS:1000031` (split on the **first** colon) → ontology
`PSI-MS`, accession `MS:1000031`. The accession can itself contain
a colon; that's intentional. See `tasks/lessons.md` for the gotcha.

## Adding a new extractor

Subclass `Extractor`, set the class-level `name`, `version`,
`file_formats`, implement `extract(path) -> dict` and optionally
`headline(data) -> str`, and decorate with `@register_extractor`.

```python
from labdata.extraction import Extractor, register_extractor

@register_extractor
class MyExtractor(Extractor):
    name = "my_extractor"
    version = 1
    file_formats = ["mzML"]

    def extract(self, path):
        return {"something": 42}

    def headline(self, data):
        return f"42 somethings"
```

The extractor's `version` identifies its payload schema/code version. Rerunning
the same version updates its row and computation timestamp in place; bump the
class attribute only when the payload contract changes.

The extractor ships in `src/labdata/extraction/extractors/`. It gets
auto-registered on package import. `labdata extract list` will show
it; ingest will run it on every mzML file.

If you add a format that needs a new parser (e.g. a custom binary
format), add a `Parser` subclass in `src/labdata/parsers/`, register
it in `parsers/registry.py`, and add a `format_parser: "<your_name>"`
entry to your parser config.

## Architecture

See `tasks/extraction_plan.md` for the design doc behind v0.3–v0.6
(extraction framework, per-format extractors, UI). See
`tasks/todo.md` for the original 6-phase delivery plan and the v0.1 /
v0.2 milestones.

### Data model

- `parser_configs` — versioned snapshot of every parser config
  (immutable, lets us trace which version of a config ingested a
  file).
- `instruments` — unique (vendor, model) tuples.
- `ontology_terms` — controlled-vocabulary rows (PSI-MS, UO), with
  parent / child for the hierarchy.
- `raw_files` — one row per ingested file. Stores its managed path, original filename, content
  hash (SHA-256), size, format, instrument, parser_config,
  acquired_at, ingested_at. `content_hash` is unique.
- `file_metadata` — EAV table for the metadata fields. Three typed
  columns (`value_text`, `value_numeric`, `value_datetime`) so range
  queries and full-text search both work natively. Each row can
  optionally link to an `ontology_term_id`.
- `samples` — sample grouping (a single biological sample can
  produce many files).
- `extractions` — JSONB summaries produced by extractors. UNIQUE
  on `(file_id, extractor, version)`. GIN index on `data` for JSONB
  containment queries.

### Why JSONB for extractions

- Different formats produce different shapes; one table per shape
  would be a maintenance burden.
- PostgreSQL's JSONB operators (`@>`, `?`, `->>`) give containment,
  key-existence, and path queries without losing the relational
  joins.
- The GIN index on `data` makes containment queries fast enough for
  filter sidebars (e.g. "show all files with at least 100 MS2
  spectra" is `data @> '{"ms_level_counts": {"2": 100}}'` with an
  index hit).

## Configuration

Settings come from environment variables (with the `LABDATA_` prefix)
or a `.env` file. See `src/labdata/config/settings.py` for the schema.

| Variable | Default | Description |
|---|---|---|
| `LABDATA_DATABASE_URL` | `postgresql+psycopg://labdata:labdata@localhost:5433/labdata` | SQLAlchemy URL |
| `LABDATA_STORAGE_ROOT` | `/var/lib/labdata/files` | Managed content-addressed raw-file archive |
| `LABDATA_UPLOAD_MAX_BYTES` | `10737418240` | Maximum size of one browser upload (10 GiB) |
| `LABDATA_UPLOAD_MAX_FILES` | `100` | Maximum files in one browser upload batch |
| `LABDATA_CONFIGS_DIR` | `./configs` | Parser + ontology configs |
| `LABDATA_WEB_HOST` | `0.0.0.0` | Web server host |
| `LABDATA_WEB_PORT` | `8000` | Web server port |
| `LABDATA_WEB_API_KEY` | unset | Shared bearer/API key required by the web app |
| `LABDATA_ALLOW_ANONYMOUS` | `false` | Explicitly permit unauthenticated local access |
| `LABDATA_LOG_LEVEL` | `INFO` | Root log level |

### Web access

Web access is denied at startup unless `LABDATA_WEB_API_KEY` is configured or
anonymous mode is explicitly enabled. Clients can send the key as
`Authorization: Bearer <key>` or `X-API-Key: <key>`. The bundled Compose file
enables anonymous access for its local demo; remove that setting and inject a
secret key before exposing the service. This shared-key boundary protects the
whole catalog. A multi-tenant deployment should replace it with its identity
provider and enforce project membership at the same middleware boundary.

## Development

```bash
docker compose exec postgres createdb -U labdata labdata_test  # once for an existing volume
docker compose exec -T \
  -e LABDATA_DATABASE_URL=postgresql+psycopg://labdata:labdata@postgres:5432/labdata_test \
  app alembic upgrade head
docker compose exec -T \
  -e LABDATA_DATABASE_URL=postgresql+psycopg://labdata:labdata@postgres:5432/labdata_test \
  app labdata ontology load
pytest
pytest -m "not integration"          # fast parser/config unit tier, no PostgreSQL
ruff check
mypy
```

Use `pip install -c constraints.txt -e ".[dev]"` when reproducing the exact
tested dependency set. See `docs/operations.md` for deployment, migration, and
backup/restore guidance.

Fresh Docker volumes create `labdata_test` automatically. The test suite uses
that database by default and refuses to run its destructive cleanup fixtures
against a database whose name does not end in `_test`. Set
`LABDATA_TEST_DATABASE_URL` to override the connection. The
`LABDATA_ALLOW_UNSAFE_TEST_DATABASE=1` escape hatch is intended only for
explicitly disposable CI environments.

### Project layout

```
labdata/
  src/labdata/
    config/            # Settings (pydantic-settings)
    db/                # SQLAlchemy models + session + Alembic env
    extraction/        # Extraction framework
      base.py          # Extractor + run_extractors
      registry.py      # Process-wide registry (per-format lookup)
      extractors/      # 9 concrete extractors
    ingest/            # Hash, format detection, ingest pipeline
    ontology/          # Controlled-vocab loader (JSON files)
    parser_config/     # Pydantic schemas + JSON loader
    parsers/           # Format parsers (xml, json, text, netcdf, fcs)
    web/               # FastAPI app, Jinja2 templates, CSS
      routes/          # search, files, ontology
      static/          # CSS + HTMX
      templates/       # base, search, _results, file_detail, ontology
    cli.py             # Typer entrypoint
  configs/
    parsers/           # One JSON file per supported format
    ontologies/        # Bundled PSI-MS and UO subsets
  tests/
    fixtures/          # tiny.mzML, tiny.mzXML, etc.
    make_fixtures.py   # Generates binary fixtures (netCDF, FCS) on demand
  alembic/             # Migrations
  tasks/
    todo.md            # Original 6-phase delivery plan
    extraction_plan.md # Design doc behind v0.3–v0.6
    lessons.md         # Gotchas and patterns captured during development
```

### Test conventions

- Each test that needs the DB uses the `clean_db` fixture, which
  truncates the data tables (preserving ontology terms) before and
  after the test.
- Tests that need a clean extractor registry use the
  `_clean_registry` autouse fixture in `test_extraction.py`, which
  save / restore-snapshots the global registry (a naïve `reset()` on
  teardown would wipe the built-in extractors for any later test).
- Binary fixtures (netCDF, FCS) are generated on demand by
  `tests/make_fixtures.py` so the repo stays small. The conftest
  ensures they exist before any test runs.

## Out of scope for v1

- **Vendor raw formats** (Thermo `.raw`, Waters `.raw`, Bruker `.baf`)
  — needs converters (ThermoRawFileParser, msconvert). The detection
  + config mechanism is ready; configs can declare a pre-processing
  converter.
- **Web upload** — ingestion stays CLI / watcher based.
- **Metadata editing via UI.**
- **OWL/SPARQL reasoning** over the ontology.
- **Authentication / multi-tenant isolation.**
- **File watcher** for automatic ingest.
- **Cross-file aggregations** ("median base peak across Q Exactive
  runs"). The schema and indexes already support it; the UI doesn't
  ship a dashboard view in v1.
- **Streaming for the metadata parser.** Extractions stream (good);
  metadata config still loads the DOM (fine for the small mzML
  metadata block).
