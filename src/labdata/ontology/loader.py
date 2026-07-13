"""Ontology term loader.

Reads JSON files in ``configs/ontologies/`` and upserts them into the
``ontology_terms`` table. Idempotent: running it twice is a no-op.

JSON file shape::

    {
      "ontology": "PSI-MS",
      "source": "https://www.ebi.ac.uk/ols/ontologies/ms",
      "terms": [
        {
          "term_id": "MS:1000031",
          "label": "instrument model",
          "parent": "MS:1000030",
          "definition": "The mass spectrometer used in the experiment."
        }
      ]
    }
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from labdata.db.models import OntologyTerm


def load_ontology_file(session: Session, path: Path) -> int:
    """Load one ontology JSON file into the database. Returns # of terms upserted."""
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    ontology = data["ontology"]
    terms = data.get("terms", [])

    # Two passes: first create terms without parent links, then resolve parents.
    # (Parents may not yet exist in the DB.)
    # Strategy: for each term, upsert by (ontology, term_id) without parent.
    # Then a second pass sets parent_id.

    count = 0
    for term in terms:
        term_id = term["term_id"]
        values = {
            "ontology": ontology,
            "term_id": term_id,
            "label": term["label"],
            "definition": term.get("definition"),
        }
        updates: dict[str, Any] = {"label": term["label"]}
        if "definition" in term:
            updates["definition"] = term["definition"]
        statement = (
            insert(OntologyTerm)
            .values(**values)
            .on_conflict_do_update(
                constraint="uq_ontology_terms_ontology_term",
                set_=updates,
            )
        )
        session.execute(statement)
        count += 1
    session.flush()

    for term in terms:
        parent = term.get("parent")
        if not parent:
            continue
        child = (
            session.query(OntologyTerm)
            .filter_by(ontology=ontology, term_id=term["term_id"])
            .one()
        )
        parent_row = (
            session.query(OntologyTerm)
            .filter_by(ontology=ontology, term_id=parent)
            .one_or_none()
        )
        child.parent_id = parent_row.id if parent_row else None
    return count


def load_all(session: Session, directory: Path) -> dict[str, int]:
    """Load all ontology JSON files in a directory.

    Returns a dict mapping filename to the count of terms upserted.
    """
    results: dict[str, int] = {}
    if not directory.exists():
        return results
    for path in sorted(directory.glob("*.json")):
        results[path.name] = load_ontology_file(session, path)
    return results


def term_to_dict(term: OntologyTerm) -> dict[str, Any]:
    return {
        "id": term.id,
        "ontology": term.ontology,
        "term_id": term.term_id,
        "label": term.label,
        "parent_id": term.parent_id,
        "definition": term.definition,
    }


def get_term_by_id(session: Session, ontology: str, term_id: str) -> OntologyTerm | None:
    """Look up a term by (ontology, term_id). Returns None if not found."""
    return (
        session.query(OntologyTerm)
        .filter_by(ontology=ontology, term_id=term_id)
        .one_or_none()
    )


def get_or_create_term(
    session: Session, ontology: str, term_id: str, label: str | None = None
) -> OntologyTerm:
    """Look up a term, creating it with the given label if missing.

    Useful when parser configs reference terms that may not be loaded yet.
    """
    statement = (
        insert(OntologyTerm)
        .values(ontology=ontology, term_id=term_id, label=label or term_id)
        .on_conflict_do_nothing(constraint="uq_ontology_terms_ontology_term")
        .returning(OntologyTerm.id)
    )
    row_id = session.execute(statement).scalar_one_or_none()
    if row_id is not None:
        term = session.get(OntologyTerm, row_id)
        if term is not None:
            return term
    return session.query(OntologyTerm).filter_by(ontology=ontology, term_id=term_id).one()
