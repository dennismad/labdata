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

## Ontology term reference format

Parser configs reference ontology terms as `ontology_term` strings in
the form `ONTOLOGY:FULL_TERM_ID` (split on the FIRST colon). The DB
stores the ontology name and the term accession as separate columns,
so the second part can itself contain a colon (e.g. PSI-MS term
accessions look like `MS:1000031`).

Right: `"ontology_term": "PSI-MS:MS:1000031"` (split → ontology
`PSI-MS`, term_id `MS:1000031`).

Wrong: `"ontology_term": "PSI-MS:1000031"` (split → ontology
`PSI-MS`, term_id `1000031`, doesn't match the DB row whose term_id
is `MS:1000031`). The pipeline then auto-creates a duplicate row
with the wrong label — exactly the kind of data-hygiene issue that
prompted the `get_or_create_term` design.

The lesson: the parser config must use the *exact* term_id stored in
the DB. The bundled `configs/parsers/*.json` files all use
`PSI-MS:MS:...` accordingly.

## ingest `_ontology_term_for` auto-creates with bad labels

The pipeline's `_ontology_term_for` uses
`get_or_create_term(..., label=value.key)` to upsert ontology rows.
If a term with the correct (ontology, term_id) tuple already exists,
its existing label is preserved — but if the tuple doesn't match
(see the previous lesson), a new row is created with the metadata
field's key (e.g. `instrument_model`) as the label, overwriting what
the bundled ontology JSON would have provided.

`labdata ontology load` *does* upsert and overwrite labels, so the
issue is masked in the standard `docker compose up` flow (which runs
`ontology load` before any ingest). Tests that don't load the
ontology first, or that reference a term in a way the loader doesn't
recognise, will see the wrong label on the web UI. The
`tests/test_ontology_browser.py` test catches this; if you're
changing the parser config or the loader, run that test.

## rUF012 and class-level list defaults

Ruff flags mutable default values on class attributes (RUF012) because
they share state across instances. The `Extractor` base class
deliberately declares `file_formats: list[str] = []` so subclasses can
override it without an `__init__`. Add `RUF012` to the per-project
`[tool.ruff.lint] ignore` list rather than annotating with `ClassVar`
or overriding `__init__` just to satisfy the linter — the design is
intentional.

## Relative imports across subpackage boundaries

Inside `labdata.extraction`, the parent `__init__.py` does
`from . import extractors as _extractors` as a side-effect import
(registering concrete extractors on package load). Modules inside
`extractors/` that do `from .. import Extractor, register_extractor`
re-execute the parent's `__init__.py` while it's still being
initialized, which hits "cannot import name 'X' from partially
initialized module".

Fix: import from the specific submodule, not the parent:
`from ..base import Extractor` and `from ..registry import
register_extractor`. The parent's `__init__.py` is no longer
re-evaluated mid-load.

## Side-effect imports: keep `_REGISTRY` save/restore in tests

`test_extraction.py` needs the registry cleared to test the
`register` / `reset` plumbing. A naive `reset()` on teardown wipes the
built-in extractors that `test_extractors.py` (and any later test)
relies on.

The clean fix is save/restore: snapshot `_REGISTRY` at fixture setup,
clear and re-register the test extractors, then on teardown restore
the snapshot. This isolates the test module without affecting any
later test. Reloading the `extractors` subpackage with
`importlib.reload` doesn't work because the imported class objects
are already cached, so the `@register_extractor` decorators don't
re-run on the cached classes.

## JSONB integer keys come back as strings

`json.dumps({1: 1})` produces `{"1": 1}` (JSON object keys are always
strings). When the row is stored as JSONB and read back, the keys
are still strings. Tests / code that work with the Python dict
expect integers; tests should accept either form (or use string
keys throughout):

```python
# OK
assert data["ms_level_counts"] in ({1: 1}, {"1": 1})
```

If you really need integer keys, cast at the read site, or store the
counts as a list of `{level, count}` objects.

## Streaming extractors: clear elem after processing

When streaming an XML file with `lxml.iterparse`, the cursor hands
you the full element (with all its children) on the `end` event. If
you don't clear it, the next event's element is added as a sibling
and the previous one stays in memory — so processing 1M spectra
ends up holding the whole tree. The pattern that works:

```python
for _, elem in etree.iterparse(path, events=("end",)):
    if local(elem.tag) == "spectrum":
        # process
        process(elem)
        # Free memory: clear this element AND its preceding siblings.
        elem.clear()
        parent = elem.getparent()
        while elem.getprevious() is not None:
            del parent[0]
```

The `del parent[0]` loop is the bit that's easy to miss — `elem.clear()`
only drops the element's own children, not its siblings.

## JSONB extraction data: keep export flat, but stable

When you expose JSONB to users (e.g. via CSV export), the trade-off
is between "keep the shape exactly as in the DB" and "flatten for
spreadsheet analysis". The labdata CSV export flattens with dotted
keys (`ms_level_counts.1`); the JSON export keeps the full nested
shape. Both are needed — the JSON is the canonical form (preserves
lists, nested objects, types), the CSV is for one-row-per-key
analysis. Pick the export the consumer wants rather than trying to
make one serve both.
