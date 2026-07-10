# Extraction plan

## Problem statement

Right now the system extracts **metadata** (instrument, sample, dates, file
format) and links a handful of fields to **controlled-vocabulary terms** from
the bundled PSI-MS / UO ontologies. That's enough to filter the search page
and to colour a term pill on the detail page, but two things are missing:

1. **Ontology terms are barely visible.** The detail page shows
   `PSI-MS:1000031` and you have to hover to see "instrument model".
   Definitions and the parent/child hierarchy aren't shown anywhere. There is
   no ontology browser. The user can't tell what a term means from the UI.

2. **Metadata is the only thing we extract.** The actual data inside the
   files — peak lists, spectra summaries, identification results, event
   counts, peptide sequences — never leaves the file. A researcher who wants
   to answer "across all our Q Exactive runs, what's the median base peak
   intensity?" or "how many proteins are routinely identified?" can't,
   because those numbers aren't in the database.

The goal of this plan is to turn labdata from a searchable file catalogue
into a small analytics layer over the data itself: extract a small,
well-defined set of **summary statistics and structured results** from each
file at ingest time, store them as JSON, and make them first-class in the
search and detail UI.

## Design principles

- **JSONB storage.** Each extraction is a typed blob keyed by an
  extractor name. Heterogeneous shapes (spectra vs. peptide IDs vs. flow
  events) don't fight the schema. PostgreSQL's JSONB operators give us
  containment, key-existence, and `@>` filtering without losing the
  relational joins we already have.
- **One extractor = one function.** Each kind of extraction
  (`spectrum_stats`, `peptide_id_summary`, `event_count`, ...) is a small
  pure function from a file path to a dict. Register by name. Easy to add,
  easy to test in isolation.
- **Run at ingest time, but optional.** The CLI takes a
  `--with-extractions` flag (default: on) and a per-file override. A
  separate `labdata extract` command re-runs extractors for one file or
  every file of a given format — useful when a new extractor ships.
- **Surface in the UI, not just store it.** An extraction that the user
  can't see isn't useful. The plan includes a new "Extractions" section on
  the detail page, a "Summary" column on the search results, and a way to
  filter by extracted values.
- **Don't try to do everything.** A full proteomics pipeline (FDR
  calculation, protein inference, quantitation) is out of scope. Each
  extractor is small, transparent, and inspectable. We extract *summaries*
  and *counts*, not the full data tables.

## Decisions (locked in)

1. **`version` is required on every extraction.** When the shape of an
   extractor's output changes, the extractor bumps its own version number.
   `UNIQUE (file_id, extractor, version)` means old and new outputs
   coexist in the table; the `extractor` registry always reads the
   *current* version when refreshing. The CLI's `labdata extract` command
   takes `--bump` to force a new version (otherwise it overwrites the
   same version in place).
2. **mzML-based extractors stream with `lxml.iterparse` from day one.**
   Real mzML files are large. The spectrum_stats extractor computes
   base peak, mass range, RT range, MS-level counts, and precursor m/z
   range in a single pass and never holds the whole tree in memory. The
   mzML *parser config* (metadata extraction) keeps the current
   load-everything behaviour — that's small — but the *extractor* does
   not. This was previously a "should we?" question; it's now a
   requirement.
3. **One default "headline" per format, declared by the extractor.**
   Each extractor returns a `headline` value (label + formatted string)
   in addition to the JSON payload, and the search page renders that
   headline in its Summary column. Examples:
   - mzML spectrum_stats: `2,134 spectra · base peak 4.2e7`
   - mzIdentML peptide_id_summary: `312 proteins · 1,805 peptides`
   - FCS fcs_summary: `10,000 events · 4 parameters`
4. **Per-tenant extractors: deferred, but architecture should not
   preclude it.** The registry stays a process-wide singleton for v1,
   but the function that picks which extractors to run takes the `file`
   (and, when we add tenants, the user) as input. We don't bake in a
   hard-coded "always run every extractor on every file" loop. A future
   "lab overrides" feature should be a 50-line addition, not a
   refactor. (Tracked below as a future work item; not in v0.3.)

## Schema additions

```sql
CREATE TABLE extractions (
    id            SERIAL PRIMARY KEY,
    file_id       INTEGER NOT NULL REFERENCES raw_files(id) ON DELETE CASCADE,
    extractor     VARCHAR(100) NOT NULL,    -- e.g. "spectrum_stats"
    version       INTEGER NOT NULL DEFAULT 1, -- bump on shape changes (Decision 1)
    headline      VARCHAR(200),              -- short label for the search page (Decision 3)
    data          JSONB NOT NULL,
    computed_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (file_id, extractor, version)
);
CREATE INDEX ix_extractions_file_id   ON extractions(file_id);
CREATE INDEX ix_extractions_extractor ON extractions(extractor);
CREATE INDEX ix_extractions_data_gin  ON extractions USING GIN (data);
```

The GIN index is the important one — it lets us write queries like
`data @> '{"ms_level_counts": {"2": 100}}'` to find files with at least
100 MS2 spectra, and it powers the new facet filters.

## Extractor framework

`src/labdata/extraction/`

```
extraction/
  __init__.py
  base.py        # Extractor protocol, headline, register_extractor, run_extractors
  spectrum_stats.py       # mzML/mzXML/mzData/imzML: counts, base peak, ranges (streaming)
  mgf_summary.py          # MGF: peak count, charge distribution, m/z range
  peptide_id_summary.py   # mzIdentML: protein/peptide counts, modifications
  mztab_summary.py        # mzTab: PRT/SML row counts, distinct accessions
  jcamp_summary.py        # JCAMP-DX: data point count, x/y ranges
  netcdf_summary.py       # netCDF: scan count, RT range
  fcs_summary.py          # FCS: event count, parameter names
  registry.py             # maps (file_format, extractor_name) -> Extractor
```

Each extractor is a class implementing a small protocol:

```python
class Extractor(Protocol):
    name: str
    version: int               # bump on shape change (Decision 1)

    def applies_to(self, file_format: str) -> bool: ...
    def headline(self, data: dict) -> str: ...   # for the search page (Decision 3)
    def extract(self, path: Path) -> dict: ...  # returns the JSONB payload
```

The registry maps `file_format -> list[Extractor]`. The pipeline asks
"which extractors apply to this file's format?" and runs them. Per-tenant
overrides (Decision 4, deferred) will slot in here: the registry's lookup
function will eventually take a `user_or_lab` argument and apply a
filter, but the interface doesn't change.

## What to extract per format

| Format | Extractors (names) | Example output |
|---|---|---|
| **mzML, mzXML, mzData, imzML** | `spectrum_stats` | `{spectrum_count, ms_level_counts: {1: N, 2: M}, base_peak_intensity, mass_range: {min, max}, retention_time_range: {min, max}, has_chromatogram}` |
| **mzML, mzXML, mzData** | `precursor_summary` | `{precursor_count, precursor_mz_range: {min, max}, isolation_window_count}` (only if MS2 present) |
| **imzML** | `pixel_extent` | `{pixel_count, x_range: {min, max}, y_range: {min, max}}` |
| **MGF** | `mgf_summary` | `{spectrum_count, total_peak_count, charge_distribution: {"2": 5, "3": 2}, precursor_mz_range: {min, max}, title_pattern: "Sample X, scan Y, ..."}` |
| **mzIdentML** | `peptide_id_summary` | `{protein_count, peptide_count, distinct_sequences, modifications: ["Phospho"], search_engine, search_database}` |
| **mzTab** | `mztab_summary` | `{mode, protein_rows, small_molecule_rows, distinct_accessions, assays: [...]}` |
| **JCAMP-DX** | `jcamp_summary` | `{data_points, x_range: {min, max}, y_range: {min, max}, data_type, observe_nucleus}` |
| **netCDF (AIA/ANDI)** | `netcdf_summary` | `{scan_count, retention_time_range: {min, max}, total_intensity_range: {min, max}, variable_names: [...]}` |
| **FCS** | `fcs_summary` | `{event_count, parameter_count, parameter_names: [...], cytometer, acquisition_date}` |
| **mzMLb sidecar** | (none — already JSON) | n/a |

The first column after each extractor name is the kind of value the user
can **filter on**. The "median base peak across Q Exactive runs" question
becomes a SQL aggregate; the "files with >1000 proteins identified"
question becomes a JSONB containment query.

## UI changes

### Search page
- New "Summary" column showing the **headline** value (Decision 3) for
  each file, rendered as a single short string. The headline comes from
  the extractor; different formats have different headlines.
- New facet filter: "Has base peak > N" (numeric range slider against the
  JSONB value). Driven by HTMX against a new `/search/extraction-facets`
  endpoint.
- Toggle: "Files with extractions" vs. "All files" (cheap filter on
  whether the `extractions` table has any rows for the file).

### File detail page
- New "Extractions" section listing each `extractor` with a pretty-printed
  JSON tree (collapsible for long values). Numbers shown with units where
  known (e.g. intensity in counts, time in minutes).
- For `peptide_id_summary`, a small table summarising the top 5
  modifications by occurrence.
- For `spectrum_stats`, a one-line "at a glance" badge with the key
  numbers.

### New: ontology browser (`/ontology`)
- A dedicated page that lists terms in the loaded ontologies.
- Each term shows: ID, label, definition, parent, children.
- Linked from the term pills in the file detail page.

## Ontology visibility — the small fix

While we're here, the existing term pill should show the label inline
(currently only in the `title` attribute), and the page should expose the
definition on click. Concretely:

- Render `<span class="term-pill">{{ label }} <em>({{ term_id }})</em></span>` instead of the raw accession.
- Add a popover or a small inline block that shows the term's definition
  and parent when the pill is clicked/focused.
- Add the `/ontology` page above.

This is a half-day of UI work; it's listed as Phase 0 of the implementation
plan because the rest of the work is much larger and the visibility issue
shouldn't wait.

## What is **not** in this plan (deliberate)

- **Full peak lists, full spectra, full event tables.** We extract
  *summaries* and *counts*. The raw data stays in the file on disk; the
  detail page can already download the original. Storing GB of m/z /
  intensity arrays in the DB would dominate everything else.
- **Identification rescoring, FDR, protein inference.** The
  `peptide_id_summary` extractor reports what's already in the file
  (Mascot/SEQUEST/... output). Re-deriving identifications is a different
  project.
- **Cross-file joins on extracted data.** v1 lets you *filter* by
  extracted values and see them on the detail page. Cross-file analyses
  (median base peak by instrument, etc.) are an obvious next step — the
  schema supports them but the UI doesn't ship them in v1.
- **Vendor raw formats.** Same as before — needs converters first.

## Implementation phases

### Phase 0 — Ontology visibility (small, ships first)
- Update term pill rendering to show label + ID.
- Add an inline definition popover.
- New `/ontology` page listing terms with hierarchy.
- ~50 lines of templates + 1 new route. 1 test.

### Phase 1 — Extraction table and registry
- Alembic migration for `extractions` (with `version`, `headline` columns).
- `Extractor` protocol with `name`, `version`, `applies_to`, `headline`, `extract`.
- Registry + `labdata extract` command (with `--bump` to force a new version).
- Extend `ingest run` to also run registered extractors.
- ~150 lines, ~3 tests.

### Phase 2 — Per-format extractors
- One extractor per format, listed in the table above.
- **`spectrum_stats` for mzML/mzXML/mzData/imzML streams with `lxml.iterparse`** (Decision 2) — single pass, no full DOM load.
- Each is a small class with a unit test against the fixture.
- ~500 lines total across all extractors, ~10 tests.

### Phase 3 — UI: search "Summary" column + facet
- HTMX endpoint that returns extractions for the current filter set.
- New facet on the search page.
- New "Extractions" section on the file detail page.
- Each extractor's `headline()` is rendered in the search Summary column (Decision 3).
- ~200 lines, ~2 tests.

### Phase 4 — Polish
- "Files with extractions" toggle on search.
- Export extractions as JSON / CSV from the detail page.
- Documentation in README.

Total estimate: ~900 lines of code + ~17 new tests. The bulk of the work
is Phase 2 (the per-format extractors) and Phase 3 (the UI).

## Status

**All four phases shipped (v0.3 → v0.6).**

| Phase | Deliverable | Status | Released in |
|---|---|---|---|
| 0 | Ontology visibility (term pills, /ontology page) | done | v0.3.0 |
| 1 | Extraction framework (table, Extractor protocol, registry, runner, CLI) | done | v0.3.0 |
| 2 | Per-format extractors (9 extractors across 11 formats, iterparse for mzML family) | done | v0.4.0 |
| 3 | UI: Summary column on search, Extractions section on file detail, has_extractions filter | done | v0.5.0 |
| 4 | Export endpoints (JSON / CSV), comprehensive README | done | v0.6.0 |

Numbers at v0.6.0: 114 tests, ruff clean, Docker compose runs end-to-end.

## Open / deferred questions

These were considered during planning. Decisions are captured in
[Decisions (locked in)](#decisions-locked-in) above; the items below
remain open or were deferred to a later version.

| # | Question | Status |
|---|---|---|
| 1 | Required `version` on every extraction, bump on shape change | **Decided: yes** |
| 2 | Stream mzML extractors with `lxml.iterparse` from day one | **Decided: yes** |
| 3 | Per-format "headline" for the search Summary column | **Decided: declared per extractor, rendered in the column** |
| 4 | Per-tenant / per-lab extractor enablement | **Deferred.** Not in v0.3. The registry's lookup function will be a single point we can extend later; the rest of the code shouldn't need to change. Tracked as a future work item below. |

### Future work (not in v0.3)

- **Per-tenant extractors** (deferred per #4). When the user base grows
  past one lab, the registry lookup will take a `lab_id` and consult a
  per-lab `extractor_overrides` table. Tracked for a future minor
  release; estimate: 50–100 lines + a migration + a small admin UI.
- **Cross-file aggregations.** The schema and indexes already support
  "median base peak across Q Exactive runs" via SQL aggregates, but
  the v0.3 UI doesn't ship a dashboard view. Likely a separate work
  item (read-only analytics view).
- **Streaming for the metadata parser too.** We keep the load-everything
  XML parser for `parser_config` because mzML metadata is small. If
  someone runs into a 5GB mzML whose metadata block is also large, the
  same `iterparse` switch is available; not in v0.3 scope.
- **Rescoring / FDR / protein inference.** Explicitly out of scope.
  Extractors report what's in the file; they don't re-derive.
