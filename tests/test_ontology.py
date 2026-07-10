"""Tests for the ontology loader."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from labdata.db.models import OntologyTerm
from labdata.db.session import session_scope
from labdata.ontology.loader import (
    get_or_create_term,
    get_term_by_id,
    load_ontology_file,
)


@pytest.fixture
def small_ontology(tmp_path: Path) -> Path:
    data = {
        "ontology": "TEST",
        "terms": [
            {"term_id": "T:1", "label": "root", "parent": None},
            {"term_id": "T:2", "label": "child", "parent": "T:1"},
            {"term_id": "T:3", "label": "grandchild", "parent": "T:2"},
            {"term_id": "T:4", "label": "orphan", "parent": "T:999"},
        ],
    }
    p = tmp_path / "test.json"
    p.write_text(json.dumps(data))
    return p


def test_load_ontology_creates_terms_with_parent_links(small_ontology):
    with session_scope() as s:
        count = load_ontology_file(s, small_ontology)
        assert count == 4
        s.commit()

    with session_scope() as s:
        root = get_term_by_id(s, "TEST", "T:1")
        child = get_term_by_id(s, "TEST", "T:2")
        grandchild = get_term_by_id(s, "TEST", "T:3")
        orphan = get_term_by_id(s, "TEST", "T:4")
        assert root is not None and root.parent_id is None
        assert child is not None and child.parent_id == root.id
        assert grandchild is not None and grandchild.parent_id == child.id
        assert orphan is not None and orphan.parent_id is None  # missing parent


def test_load_ontology_is_idempotent(small_ontology):
    with session_scope() as s:
        load_ontology_file(s, small_ontology)
        s.commit()
    with session_scope() as s:
        load_ontology_file(s, small_ontology)
        s.commit()
    with session_scope() as s:
        count = s.query(OntologyTerm).filter_by(ontology="TEST").count()
        assert count == 4


def test_get_or_create_term():
    with session_scope() as s:
        term = get_or_create_term(s, "FAKE", "F:1", label="first")
        s.commit()
        assert term.id is not None
    with session_scope() as s:
        same = get_or_create_term(s, "FAKE", "F:1")
        assert same.id == term.id
