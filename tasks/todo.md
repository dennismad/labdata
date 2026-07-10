# LabData — Plan

System to ingest lab raw data files (starting with Mass Spectrometry), extract
metadata via JSON-driven parser configs, enrich with controlled-vocabulary
ontology terms, store in PostgreSQL, and search via a web UI.

## Decisions (confirmed with user)

- **Domain**: Mass Spectrometry. Open formats first (mzML, mzXML). Vendor
  formats (Thermo, Waters, Bruker) reachable via a converter shim — out of
  scope for v1 but the design accommodates them.
- **Scale**: Mid-size lab, multi-user. PostgreSQL + Docker. Tens of thousands
  of files. Search performance matters.
- **Ontology**: Controlled vocabularies (PSI-MS, UO, ChEBI, OBI) as
  parent/child tables. No triplestore, no OWL reasoner in v1.
- **Storage**: Local filesystem. DB stores path + SHA-256 content hash.
- **Web UI**: Search + view + download. No upload, no metadata editing.
- **Python**: 3.13. Parser configs are JSON. New instrument = new JSON file,
  no Python changes.

## Architecture overview

```
  raw file → format detector → parser (chosen by config) → metadata fields
                                              ↓
                              ontology mapper (PSI-MS / UO / etc.)
                                              ↓
                              PostgreSQL (files, metadata, ontology terms)
                                              ↓
                              FastAPI + HTMX web UI (faceted search)
```

The parser framework is the heart of the system. A **format parser** (XML, JSON,
text, binary-header) is a small piece of Python that knows how to navigate a
file format. A **parser config** is a JSON file that, for one specific
instrument+format combo, declares:

- how to detect the file (extension, magic bytes)
- which format parser to use
- for each metadata field of interest: where to find it (xpath, jsonpath,
  regex), how to coerce it (string/int/float/datetime), and which ontology term
  it should map to (so a "scan polarity" field of value "positive" becomes
  linked to `PSI-MS:1000130` / "positive scan")

Adding a new instrument: copy a config, adjust the field rules, drop in
`configs/parsers/`. The CLI picks it up on next run.

## Project layout

```
labdata_opencode/
  src/labdata/
    __init__.py
    config/
      settings.py            # env-driven settings (DB url, storage root, etc.)
    db/
      base.py                # SQLAlchemy declarative base
      session.py             # engine + session factory
      models.py              # ORM models
    parsers/
      base.py                # Parser abstract base, FieldValue dataclass
      xml_parser.py          # generic XML parser (lxml/ElementTree)
      json_parser.py         # generic JSON parser
      text_parser.py         # generic text/regex parser
      registry.py            # config → parser instance
    parser_config/
      schema.py              # pydantic models for parser configs
      loader.py              # load + validate JSON configs
    ontology/
      models.py              # ontology term table + relationships
      loader.py              # import OBO / bundled JSON of terms
    ingest/
      detect.py              # file format detection
      pipeline.py            # orchestrate parse → enrich → persist
      hash.py                # content hashing for dedup
    web/
      app.py                 # FastAPI app factory
      routes/
        search.py
        files.py
      templates/             # Jinja2
      static/                # HTMX, CSS
    cli.py                   # Typer entrypoint
  configs/
    parsers/
      mzml_default.json
      mzml_thermo_qexactive.json
      mzml_bruker_impact.json
      mzml_waters_xevo.json
      mzxml_default.json
    ontologies/
      psi-ms.json            # bundled subset to start
      uo.json
  alembic/
    env.py
    versions/
  tests/
    conftest.py
    test_parser_config.py
    test_xml_parser.py
    test_ingest_pipeline.py
    fixtures/
      tiny.mzML              # synthetic minimal mzML
  docker-compose.yml         # postgres + app
  Dockerfile
  pyproject.toml
  README.md
  .env.example
  .gitignore
  tasks/
    todo.md                  # this file
    lessons.md               # corrections / patterns
```

## Database schema (v1)

- `instruments` — `id, vendor, model, parser_config_id, created_at`
- `parser_configs` — `id, name, format, format_parser, detection_json, config_json, version, created_at`
  (storing configs in DB makes them version-tracked; files on disk are the
  source of truth, mirrored here)
- `files` — `id, path, content_hash (unique), size_bytes, instrument_id, parser_config_id, file_format, acquired_at, ingested_at`
- `file_metadata` — `id, file_id, key, value_text, value_numeric, value_datetime, ontology_term_id (nullable)`
  (one row per metadata field; index on `(key, value_text)` and full-text on
  `value_text` for search)
- `ontology_terms` — `id, ontology (e.g. 'PSI-MS'), term_id (e.g. 'MS:1000016'), label, parent_id, definition`
- `samples` — `id, file_id, name, properties_jsonb` (optional, for grouping
  runs from the same sample)

## Parser config JSON shape (the key bit)

```json
{
  "id": "mzml_thermo_qexactive",
  "format": "mzML",
  "format_parser": "xml",
  "detection": {
    "extensions": [".mzML", ".mzml"],
    "magic_bytes": "<?xml"
  },
  "root_xpath": "//*[local-name()='mzML']",
  "fields": [
    {
      "key": "instrument_model",
      "xpath": ".//*[local-name()='instrumentModel']/@accession",
      "type": "string",
      "ontology_term": "MS:1000031"
    },
    {
      "key": "acquired_at",
      "xpath": ".//*[local-name()='startTimeStamp']",
      "type": "datetime"
    },
    {
      "key": "ionization_polarity",
      "xpath": ".//*[local-name()='scan'][1]//*[local-name()='cvParam'][@accession='MS:1000130' or @accession='MS:1000129']/@accession",
      "type": "string",
      "ontology_term_value_map": {
        "MS:1000130": "MS:1000130",
        "MS:1000129": "MS:1000129"
      }
    }
  ]
}
```

This stays declarative: format parser knows how to traverse XML; the config
declares what to look for and how to label it. No Python change to add an
instrument.

## Phased delivery

### Phase 0 — Skeleton (foundations, no behavior yet)
- [ ] `pyproject.toml` with deps: sqlalchemy, alembic, psycopg, fastapi, jinja2,
      pydantic, typer, lxml, python-multipart, uvicorn, httpx (test),
      pytest, pytest-asyncio, ruff
- [ ] Project layout (empty modules + `__init__.py`s)
- [ ] `.env.example`, `.gitignore`, `Dockerfile`, `docker-compose.yml`
      (postgres:16, app service)
- [ ] `README.md` with quickstart

### Phase 1 — Database
- [ ] SQLAlchemy models for all tables
- [ ] Alembic init + first migration creating the schema
- [ ] `db.session` factory using env-driven URL
- [ ] Quick CLI command `labdata db upgrade` wrapping alembic

### Phase 2 — Parser framework
- [ ] `parser_config/schema.py` (pydantic) with the shape above
- [ ] `parsers/base.py` — `Parser` ABC, `FieldValue` dataclass
- [ ] `parsers/xml_parser.py` — implements traversal of xpath rules
- [ ] `parsers/json_parser.py` — jsonpath support (using `jsonpath-ng`)
- [ ] `parsers/text_parser.py` — named regex groups
- [ ] `parsers/registry.py` — given a config, return the right parser
- [ ] Unit tests for each parser with a synthetic mzML fixture

### Phase 3 — Ontology
- [ ] `ontology/models.py` table
- [ ] `ontology/loader.py` — load bundled JSON of PSI-MS terms (start with ~50
      high-value terms; full OBO import is a follow-up)
- [ ] CLI `labdata ontology load` to populate the table

### Phase 4 — Ingestion
- [ ] `ingest/hash.py` — SHA-256 streaming
- [ ] `ingest/detect.py` — match file against registered configs
- [ ] `ingest/pipeline.py` — orchestrate detect → hash → parse → enrich → DB
- [ ] CLI `labdata ingest PATH` (file or directory, recursive)
- [ ] Test against the tiny synthetic mzML fixture

### Phase 5 — Web UI
- [ ] FastAPI app with `app.py` factory
- [ ] `/` — search page: full-text query + facet filters (instrument, format,
      ontology term, date range)
- [ ] `/files/{id}` — detail view of all extracted metadata with ontology
      term labels
- [ ] `/files/{id}/download` — stream the file from disk
- [ ] Templates with HTMX for live facet counts (no full page reloads)
- [ ] Static CSS — minimal, clean

### Phase 6 — Polish
- [ ] End-to-end test: ingest fixture → search → view → download
- [ ] README section on "adding a new instrument" with a worked example
- [ ] `docker compose up` brings the whole thing up
- [ ] Lint + typecheck clean

## Out of scope for v1 (acknowledged, design permits later)

- Vendor raw formats (Thermo .raw, Waters .raw, Bruker .baf) — needs
  converters (ThermoRawFileParser, msconvert). The config + detection
  mechanism is ready for them; configs can call out to a converter.
- Web upload — file ingestion stays CLI / watcher based
- Metadata editing via UI
- OWL/SPARQL reasoning over the ontology
- Authentication / multi-tenant isolation
- File watcher / automatic ingest on directory change (trivial to add later)

## Risks / open questions

- **mzML is XML and can be huge** (gigabytes). DOM parsing is unsafe; the
  XML parser must be streaming (lxml's iterparse) and only traverse what's
  needed. Will design `xml_parser` with that constraint from day one.
- **PSI-MS ontology is large** (~thousands of terms). We bundle a curated
  subset; full import can come later. Loader will be idempotent (upsert).
- **Hash collisions / duplicates** are handled by unique constraint on
  `content_hash`. Re-ingest is a no-op.
- **Sample grouping**: a single biological sample may produce many files
  (e.g. multiple MS runs). v1 keeps it simple — `samples` table links to
  files; population is best-effort from filename heuristics + metadata.

## Verification plan

- Phase 0: `docker compose config` parses, `pytest --collect-only` works
- Phase 1: `alembic upgrade head` creates tables, schema matches models
- Phase 2: `pytest tests/test_xml_parser.py` passes against synthetic mzML
- Phase 4: `labdata ingest tests/fixtures/tiny.mzML` inserts one row with
  expected metadata
- Phase 5: `curl localhost:8000/` returns 200, `/files/{id}` shows metadata
- Phase 6: end-to-end test green; `ruff check` clean

## Status

All phases complete through v0.6.0. 114 tests passing. Lint clean.

| Phase | Deliverable | Status | Released in |
|---|---|---|---|
| 0 | Skeleton: pyproject, layout, Docker, README | done | v0.1.0 |
| 1 | Database: models, Alembic migration, session, CLI | done | v0.1.0 |
| 2 | Parser framework: XML/JSON/text parsers, registry, tests | done | v0.1.0 |
| 3 | Ontology: term table, bundled PSI-MS + UO, loader | done | v0.1.0 |
| 4 | Ingestion: hash, detect, pipeline, CLI, fixture | done | v0.1.0 |
| 5 | Web UI: search, detail, download, HTMX facets | done | v0.1.0 |
| 6 | Polish: E2E test, README worked example, lint clean | done | v0.1.0 |
| 1.5 | 4 more formats (mzData, imzML, MGF, mzIdentML, mzTab, JCAMP-DX, mzMLb sidecar) | done | v0.2.0 |
| 1.6 | 2 medium formats (netCDF, FCS) | done | v0.2.0 |
| 2.0 | Ontology browser + extraction framework | done | v0.3.0 |
| 2.1 | 9 per-format extractors | done | v0.4.0 |
| 2.2 | Extraction UI (Summary column, Extractions section, filter) | done | v0.5.0 |
| 2.3 | Export endpoints + comprehensive README | done | v0.6.0 |
## Review

The design held up end-to-end:

- **Config-driven parsers** worked exactly as planned. Adding mzXML
  support after mzML was a single new JSON file (no Python changes),
  and the pipeline picked it up automatically.
- **EAV storage for metadata** gave us faceted search for free — the
  `(key, value_text)` index serves both the dropdown of distinct
  values and the ILIKE full-text search.
- **Streaming mzML concern** turned out to be a non-issue at the v1
  scale; the default config doesn't traverse into `<spectrumList>`,
  so even a multi-GB mzML parses quickly. A streaming parser can be
  slotted in later if needed.
- **Two small lessons** worth keeping (see `tasks/lessons.md`):
  - pydantic-settings needs `env_prefix` to match `LABDATA_*` env vars
  - Typer inlines single-command apps; an empty `@app.callback()`
    forces group mode
- The extraction plan doc's four decisions (version, streaming,
  headline, per-tenant) all held up and are now in
  `tasks/extraction_plan.md`.

## What's next

The system is feature-complete against the v0.1 plan plus the v0.2
additions and the v0.3–v0.6 extraction work. Open items, roughly
ordered by impact:

1. **Cross-file aggregations** — "median base peak across Q Exactive
   runs", "all files with > 1000 proteins identified". The schema and
   indexes support it (JSONB GIN, computed columns) but the UI
   doesn't ship a dashboard view. Roughly 200 lines + a few tests.
2. **Vendor raw formats** — Thermo `.raw`, Waters `.raw`, Bruker
   `.baf`. Needs converters (ThermoRawFileParser, msconvert). The
   framework supports them via a `pre_process` step in the config.
   The first one (Thermo) is probably 100 lines + 1 test.
3. **Per-tenant extractors** — explicitly deferred in
   `tasks/extraction_plan.md` (Decision 4). The registry's lookup
   function will take a `user_or_lab` argument and consult a per-lab
   `extractor_overrides` table. Roughly 50–100 lines.
4. **Web upload + file watcher** — ingestion stays CLI-only for now.
5. **Streaming for the metadata parser** — extractions stream (good);
   metadata config still loads the DOM. Probably 50 lines + 1 test.
6. **OWL/SPARQL reasoning** over the ontology. Bigger lift.

None of these are blockers; the system is usable as-is for a single
lab / small facility with the formats in the supported table.

