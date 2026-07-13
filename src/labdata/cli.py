"""LabData CLI entrypoint."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import typer

from labdata import __version__

app = typer.Typer(
    name="labdata",
    help="Laboratory raw data ingestion, metadata enrichment, and search.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

db_app = typer.Typer(help="Database management commands.", no_args_is_help=True)
ingest_app = typer.Typer(help="Ingestion commands.", no_args_is_help=True)
ontology_app = typer.Typer(help="Ontology management commands.", no_args_is_help=True)
extract_app = typer.Typer(help="Extraction commands (run data extractors over files).", no_args_is_help=True)

app.add_typer(db_app, name="db")
app.add_typer(ingest_app, name="ingest")
app.add_typer(ontology_app, name="ontology")
app.add_typer(extract_app, name="extract")


@app.callback()
def _root() -> None:
    """LabData — laboratory raw data management."""


@app.command()
def version() -> None:
    """Print version and exit."""
    typer.echo(f"labdata {__version__}")


def _run_alembic(args: list[str]) -> None:
    """Run alembic as a subprocess so config loading is consistent."""
    cmd = [sys.executable, "-m", "alembic", *args]
    project_root = Path(__file__).resolve().parents[2]
    raise typer.Exit(subprocess.call(cmd, cwd=project_root))


@db_app.command("upgrade")
def db_upgrade(revision: str = "head") -> None:
    """Apply migrations (default: all the way to head)."""
    typer.echo(f"Upgrading database to {revision}...")
    _run_alembic(["upgrade", revision])


@db_app.command("downgrade")
def db_downgrade(revision: str = "-1") -> None:
    """Roll back migrations (default: one step)."""
    typer.echo(f"Downgrading database to {revision}...")
    _run_alembic(["downgrade", revision])


@db_app.command("stamp")
def db_stamp(revision: str = "head") -> None:
    """Stamp the database with a revision without running migrations."""
    _run_alembic(["stamp", revision])


@db_app.command("current")
def db_current() -> None:
    """Show the current migration revision."""
    _run_alembic(["current"])


@ontology_app.command("load")
def ontology_load() -> None:
    """Load (or refresh) all bundled ontology JSON files into the database."""
    from rich.console import Console
    from rich.table import Table

    from labdata.config.settings import get_settings
    from labdata.db.session import session_scope
    from labdata.ontology.loader import load_all

    console = Console()
    settings = get_settings()
    with session_scope() as session:
        results = load_all(session, settings.ontologies_dir)
    table = Table(title="Ontology terms loaded")
    table.add_column("File", style="cyan")
    table.add_column("Terms upserted", justify="right", style="green")
    for name, count in results.items():
        table.add_row(name, str(count))
    console.print(table)


@ontology_app.command("list")
def ontology_list(ontology: str | None = None) -> None:
    """List loaded ontology terms (optionally filtered by ontology name)."""
    from rich.console import Console
    from rich.table import Table

    from labdata.db.models import OntologyTerm
    from labdata.db.session import get_session_factory

    console = Console()
    factory = get_session_factory()
    with factory() as session:
        q = session.query(OntologyTerm)
        if ontology:
            q = q.filter(OntologyTerm.ontology == ontology)
        rows = q.order_by(OntologyTerm.ontology, OntologyTerm.term_id).all()
    table = Table(title="Ontology terms")
    table.add_column("Ontology", style="cyan")
    table.add_column("Term ID", style="yellow")
    table.add_column("Label", style="white")
    for r in rows:
        table.add_row(r.ontology, r.term_id, r.label)
    console.print(table)


@ingest_app.command("run")
def ingest_run(
    path: Path = typer.Argument(..., help="File or directory to ingest."),
    pattern: str = typer.Option("*", "--pattern", "-p", help="Glob pattern for directory mode."),
    recursive: bool = typer.Option(True, "--recursive/--no-recursive", help="Recurse into subdirectories."),
    no_extract: bool = typer.Option(False, "--no-extract", help="Skip running data extractors after ingest."),
) -> None:
    """Ingest raw data files into the database."""
    from rich.console import Console
    from rich.table import Table

    from labdata.config.settings import get_settings
    from labdata.db.session import session_scope
    from labdata.ingest.tracking import ingest_path_tracked

    settings = get_settings()
    console = Console()
    if not path.exists():
        typer.echo(f"Path does not exist: {path}", err=True)
        raise typer.Exit(code=1)

    with console.status("Ingesting..."), session_scope() as session:
        run, results = ingest_path_tracked(
            session,
            path,
            settings.parsers_dir,
            recursive=recursive,
            pattern=pattern,
            run_extractions=not no_extract,
        )

    table = Table(title=f"Ingestion run #{run.id} from {path}")
    table.add_column("Status", style="cyan")
    table.add_column("Path", style="white")
    table.add_column("File ID", justify="right", style="green")
    table.add_column("Notes", style="yellow")
    for r in results:
        notes = r.error or r.skipped_reason or ""
        table.add_row(r.status, str(r.path), str(r.file_id) if r.file_id else "-", notes)
    console.print(table)
    counts: dict[str, int] = {}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
    summary = ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
    console.print(f"[bold]Summary:[/bold] {summary or 'no files matched'}")
    console.print(f"[bold]History:[/bold] /ingestion/runs/{run.id}")


@extract_app.command("run")
def extract_run(
    file_id: int | None = typer.Argument(None, help="Specific file id to re-extract. Omit with --all."),
    all_files: bool = typer.Option(False, "--all", help="Run extractors on every ingested file."),
    extractor: str | None = typer.Option(None, "--extractor", "-e", help="Run only this named extractor."),
    file_format: str | None = typer.Option(None, "--format", "-f", help="Limit --all to one file format."),
) -> None:
    """Run data extractors on one file or every file."""
    from rich.console import Console
    from rich.table import Table

    from labdata.db.models import RawFile
    from labdata.db.session import session_scope
    from labdata.extraction import available_extractors, get_extractors
    from labdata.extraction.base import run_extractors

    if file_id is None and not all_files:
        typer.echo("Provide a file_id or pass --all.", err=True)
        raise typer.Exit(code=1)

    console = Console()
    extractors = available_extractors()
    if not extractors:
        typer.echo(
            "No extractors registered. (Concrete extractors land in v0.3 phase 2.)",
            err=True,
        )
        raise typer.Exit(code=1)

    if extractor:
        extractors = [e for e in extractors if e.name == extractor]
        if not extractors:
            typer.echo(f"No extractor named {extractor!r}.", err=True)
            raise typer.Exit(code=1)

    with session_scope() as session:
        if file_id is not None:
            raw = session.get(RawFile, file_id)
            if raw is None:
                typer.echo(f"No file with id {file_id}.", err=True)
                raise typer.Exit(code=1)
            targets = [raw]
        else:
            q = session.query(RawFile)
            if file_format:
                q = q.filter(RawFile.file_format == file_format)
            targets = q.order_by(RawFile.id).all()

        table = Table(title="Extraction run")
        table.add_column("File", style="cyan", justify="right")
        table.add_column("Format", style="white")
        table.add_column("Extractor", style="yellow")
        table.add_column("Headline", style="green")
        table.add_column("Version", justify="right")
        total = 0
        for raw in targets:
            path = Path(raw.path)
            for ex in get_extractors(raw.file_format):
                if extractor and ex.name != extractor:
                    continue
                results = run_extractors(session, raw, path, [ex])
                for r in results:
                    table.add_row(
                        str(raw.id),
                        raw.file_format,
                        r.extractor,
                        r.headline or r.error or "",
                        str(r.version),
                    )
                    if r.status == "written":
                        total += 1
        console.print(table)
        console.print(f"[bold]Wrote {total} extraction row(s).[/bold]")


@extract_app.command("list")
def extract_list() -> None:
    """List all registered extractors."""
    from rich.console import Console
    from rich.table import Table

    from labdata.extraction import available_extractors

    console = Console()
    table = Table(title="Registered extractors")
    table.add_column("Name", style="cyan")
    table.add_column("Version", justify="right")
    table.add_column("Applies to", style="yellow")
    for e in available_extractors():
        table.add_row(e.name, str(e.version), ", ".join(e.file_formats))
    console.print(table)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
