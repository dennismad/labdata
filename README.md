# LabData

Ingest laboratory raw data files (starting with Mass Spectrometry), extract
metadata via JSON-driven parser configs, enrich with controlled-vocabulary
ontology terms, store in PostgreSQL, and search via a web UI.

## Goals

- **Configurable**: adding a new instrument means writing a JSON file, not
  Python code.
- **Extensible**: the parser framework supports XML, JSON, and text-based
  formats out of the box; new format parsers can be added as small Python
  modules.
- **Searchable**: faceted search over extracted metadata, with ontology terms
  linked so you can browse by controlled vocabulary.

## Quickstart (Docker)

```bash
# 1. Start the stack (postgres + app; migrations and ontology load run on start)
docker compose up -d --build

# 2. Ingest a file or directory
docker compose exec app labdata ingest run /path/to/files/

# 3. Open the UI
open http://localhost:8000
```

The included `tests/fixtures/` are mounted into the container at
`/app/tests/fixtures/` for quick experimentation across all supported
formats:

```bash
docker compose exec app labdata ingest run /app/tests/fixtures/
```

## Quickstart (local dev, no Docker)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
# edit .env: set LABDATA_DATABASE_URL to a running postgres
alembic upgrade head
labdata ontology load
labdata ingest run ./tests/fixtures
uvicorn labdata.web.app:create_app --factory --reload
```

## CLI

```text
labdata
├── version
├── db
│   ├── upgrade [revision]   Apply migrations (default: head)
│   ├── downgrade [revision] Roll back (default: -1)
│   ├── stamp [revision]     Stamp without running
│   └── current              Show current revision
├── ontology
│   ├── load                 Load bundled JSON ontology files
│   └── list [--ontology X]  List loaded terms
└── ingest run PATH          Detect, hash, parse, enrich, persist
    ├── --pattern '*.mzML'   Glob filter
    └── --no-recursive       Don't recurse into subdirs
```

## Adding a new instrument

The point of the system: no Python changes needed.

Suppose a colleague wants to ingest data from a Bruker timsTOF. The vendor's
mzML output puts the instrument model in a slightly different place than
generic mzML expects, and there's an extra field (`scan_mode`) we want to
capture.

1. Copy an existing config:

    ```bash
    cp configs/parsers/mzml_default.json configs/parsers/mzml_bruker_timstof.json
    ```

2. Edit it:

    ```json
    {
      "id": "mzml_bruker_timstof",
      "description": "Bruker timsTOF mzML — extra scan_mode field",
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
          "xpath": ".//*[local-name()='instrumentConfiguration']//*[local-name()='cvParam'][@name='instrument model']/@value",
          "type": "string",
          "ontology_term": "PSI-MS:1000031"
        },
        {
          "key": "scan_mode",
          "xpath": ".//*[local-name()='scan'][1]//*[local-name()='cvParam'][@accession='MS:1000512' or @accession='MS:1000513']/@name",
          "type": "string",
          "value_map": {
            "MS:1000512": "MS1",
            "MS:1000513": "MS2"
          }
        }
      ]
    }
    ```

3. Drop the file in `configs/parsers/`. No restart needed.

4. `labdata ingest run` picks it up on the next file it sees. The config's
   `detection` block decides which files match.

The same pattern works for entirely new formats: write a config with a new
`format_parser` value and add a parser class in `src/labdata/parsers/`.
`registry.register_parser("myformat", MyParser)` is a one-liner.

## Parser config format

Top-level fields:

| field           | type     | description                                       |
|-----------------|----------|---------------------------------------------------|
| `id`            | string   | Unique config identifier (file basename doesn't matter) |
| `format`        | string   | Free-text label (e.g. `mzML`, `mzXML`)            |
| `format_parser` | string   | One of: `xml`, `json`, `text`                     |
| `detection`     | object   | Rules for matching files to this config           |
| `fields`        | array    | What to extract (see below)                       |
| `root_xpath`    | string?  | For XML: xpath selecting the root context         |
| `namespaces`    | object?  | For XML: prefix → URI map                         |
| `strict`        | bool     | Fail loudly if required fields are missing        |

Each field in `fields`:

| field                 | type     | description                                      |
|-----------------------|----------|--------------------------------------------------|
| `key`                 | string   | The metadata key stored in the DB                |
| `type`                | enum     | `string`, `int`, `float`, `datetime`             |
| `xpath` / `jsonpath` / `regex` / `netcdf_path` / `fcs_keyword` | string | Exactly one selector — chosen by `format_parser` |
| `value_map`           | object?  | Map raw value → stored value                     |
| `ontology_term`       | string?  | e.g. `PSI-MS:1000031` — link to controlled vocab |
| `ontology_term_map`   | object?  | Map raw value → ontology term id                 |
| `multi`               | bool     | Collect all matches, not just the first          |
| `required`            | bool     | Error if missing (when `strict` is true)         |
| `default`             | any      | Fallback when no match                            |
| `datetime_format`     | string?  | strptime format for non-ISO datetimes            |

## Architecture

See `tasks/todo.md` for the full design document and phased delivery plan.

At a glance:

```
  raw file → format detector → parser (chosen by config) → metadata fields
                                              ↓
                              ontology mapper (PSI-MS / UO / etc.)
                                              ↓
                              PostgreSQL (files, metadata, ontology terms)
                                              ↓
                              FastAPI + HTMX web UI (faceted search)
```

The parser framework is the heart. A **format parser** (XML, JSON, text) is a
small piece of Python that knows how to navigate a file format. A **parser
config** is a JSON file that, for one specific instrument+format combo,
declares what to extract and how to label it. Adding a new instrument is a
JSON change; the CLI picks it up automatically.

## Development

```bash
# Tests (require a running postgres; see tests/conftest.py for the URL)
pytest

# Lint
ruff check
```

## Supported formats

`configs/parsers/` ships with a config for each of these. Adding another
instrument or a new format usually means a new JSON file in that
directory.

| Format | Domain | Parser | Notes |
|---|---|---|---|
| **mzML** | MS | xml | Generic PSI-MS standard. |
| **mzXML** | MS | xml | Legacy predecessor of mzML. |
| **mzData** | MS | xml | Original PSI-MS standard. |
| **imzML** | MS imaging | xml | mzML with per-pixel coordinates. |
| **MGF** | MS | text | Mascot Generic Format peak lists. |
| **mzIdentML** | MS identification | xml | PSI-MS peptide/protein IDs. |
| **mzTab** | MS reporting | text | PSI-MS tab-separated reporting. |
| **JCAMP-DX** | NMR / IR / UV-Vis | text | ASCII spectroscopy standard. |
| **mzMLb sidecar** | MS | json | Companion JSON for HDF5-based mzMLb. |
| **netCDF (AIA/ANDI)** | GC / LC | netcdf | Chromatography interchange. |
| **FCS 3.0 / 3.1** | Flow cytometry | fcs | Reads the TEXT segment. |

## Out of scope for v1

- Vendor raw formats (Thermo `.raw`, Waters `.raw`, Bruker `.baf`) — needs
  converters (ThermoRawFileParser, msconvert). The detection + config
  mechanism is ready; configs can declare a pre-processing converter.
- Web upload — ingestion stays CLI based.
- Metadata editing via UI.
- OWL/SPARQL reasoning over the ontology.
- Authentication / multi-tenant isolation.
- File watcher for automatic ingest.
