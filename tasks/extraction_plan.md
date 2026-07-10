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

## Schema additions

```sql
CREATE TABLE extractions (
    id            SERIAL PRIMARY KEY,
    file_id       INTEGER NOT NULL REFERENCES raw_files(id) ON DELETE CASCADE,
    extractor     VARCHAR(100) NOT NULL,    -- e.g. "spectrum_stats"
    version       INTEGER NOT NULL DEFAULT 1, -- bump if the shape changes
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
  base.py        # Extractor protocol + register_extractor / run_extractors
  spectrum_stats.py       # mzML/mzXML/mzData/imzML: counts, base peak, ranges
  mgf_summary.py          # MGF: peak count, charge distribution, m/z range
  peptide_id_summary.py   # mzIdentML: protein/peptide counts, modifications
  mztab_summary.py        # mzTab: PRT/SML row counts, distinct accessions
  jcamp_summary.py        # JCAMP-DX: data point count, x/y ranges
  netcdf_summary.py       # netCDF: scan count, RT range
  fcs_summary.py          # FCS: event count, parameter names
  registry.py             # maps (file_format, extractor_name) -> function
```

Each extractor is a function:

```python
def spectrum_stats(path: Path) -> dict:
    """Return a dict that will be stored as JSONB."""
    ...
```

A central registry maps a `(file_format, extractor_name)` tuple to the
function. The ingest pipeline runs every extractor registered for the
detected file's format. The CLI accepts `--extractors` to pick a subset.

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
- New "Summary" column showing the headline extracted value for each file
  (e.g. `2,134 spectra · 312 proteins identified`).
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
- Alembic migration for `extractions`.
- Extractor protocol + registry.
- Re-run command: `labdata extract <file_id>`.
- Extend `ingest run` to also run registered extractors.
- ~150 lines, ~3 tests.

### Phase 2 — Per-format extractors
- One extractor per format, listed in the table above.
- Each is a small function with a unit test against the fixture.
- ~500 lines total across all extractors, ~10 tests.

### Phase 3 — UI: search "Summary" column + facet
- HTMX endpoint that returns extractions for the current filter set.
- New facet on the search page.
- New "Extractions" section on the file detail page.
- ~200 lines, ~2 tests.

### Phase 4 — Polish
- "Files with extractions" toggle on search.
- Export extractions as JSON / CSV from the detail page.
- Documentation in README.

Total estimate: ~900 lines of code + ~17 new tests. The bulk of the work
is Phase 2 (the per-format extractors) and Phase 3 (the UI).

## Open questions

1. **Versioning.** Should `version` be required on every extraction so we
   can re-run with a new shape? I lean yes — it's free, and it makes
   "this extraction was computed with the old code" visible.
2. **Per-tenant extractors.** For a multi-lab deployment, do we want
   different extractors enabled per lab? Probably yes eventually; not for
   v1.
3. **Streaming for huge files.** mzML with 100k spectra will be slow to
   load into lxml. The same `iterparse` switch we deferred in Phase 0
   becomes pressing here. Should we make extractors streaming from day
   one? My recommendation: yes for the spectrum_stats extractor, because
   computing base peak / mass range / RT range is one pass and would be
   measurably faster as a stream.
4. **What goes in the "Summary" column on the search page?** The most
   useful per format varies. mzML: `N spectra · base peak X`. mzIdentML:
   `M proteins`. FCS: `K events`. Either pick a default per format or
   show the first key with the right unit.
