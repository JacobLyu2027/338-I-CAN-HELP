"""
Minimal pytest for I Can Help Feasibility Engine.

Tests ring loading, table graph, connectivity, and orchestrator output shape.
Does not require OPENAI_API_KEY; intent parsing may return stub/empty intent.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

# Ensure package root on path
_root = Path(__file__).resolve().parent
if str(_root) not in __import__("sys").path:
    __import__("sys").path.insert(0, str(_root))

from ring_index import load_all_rings, load_ring, RingIndex
from feasibility_ring import check_ring_feasibility, _tables_connected
from feasibility_satyrn import check_satyrn_feasibility, SATYRN_CATALOG
from can_help import create_engine, evaluate_passage, evaluate_statement


RINGS_DIR = _root / "Rings"


@pytest.fixture(scope="module")
def rings() -> list[RingIndex]:
    if not RINGS_DIR.is_dir():
        pytest.skip("Rings directory not found")
    return load_all_rings(RINGS_DIR)


def test_load_rings(rings: list[RingIndex]) -> None:
    assert len(rings) >= 1
    for r in rings:
        assert r.rid
        assert r.table_graph is not None
        assert r.entity_to_table is not None
        assert set(r.entity_to_table) <= set(r.entities)


def test_table_graph_undirected(rings: list[RingIndex]) -> None:
    for r in rings:
        for t, neighbors in r.table_graph.items():
            for n in neighbors:
                assert t in r.table_graph.get(n, []), f"table_graph should be undirected: {t} <-> {n}"


def test_connectivity_required_tables(rings: list[RingIndex]) -> None:
    for r in rings:
        required = set(r.entity_to_table.values())
        if len(required) <= 1:
            assert _tables_connected(r, required)
        else:
            # All entity tables should be in same connected component (through join tables)
            assert _tables_connected(r, required), f"Ring {r.rid}: entity tables should be connected"


def test_ring_feasibility_empty_intent(rings: list[RingIndex]) -> None:
    intent = {"entities": [], "attributes": [], "filters": [], "group_by": [], "aggregations": []}
    for r in rings:
        ok, reason, _path = check_ring_feasibility(intent, r)
        assert ok, reason


def test_satyrn_catalog_has_ops() -> None:
    assert "Average" in SATYRN_CATALOG
    assert "Filter" in SATYRN_CATALOG
    assert "RetrieveData" in SATYRN_CATALOG
    assert "Earliest" in SATYRN_CATALOG


def test_satyrn_feasibility_parse_error() -> None:
    intent = {"parse_error": "no API key"}
    # ring not used for this path
    class DummyRing:
        rid = "dummy"
        entities = {}
        entity_to_table = {}
        table_graph = {}
        def get_attribute_info(self, e: str, a: str): return None
    ok, reason = check_satyrn_feasibility(intent, DummyRing())
    assert not ok
    assert "parse" in reason.lower() or "api" in reason.lower()


def test_evaluate_returns_shape(rings: list[RingIndex]) -> None:
    if not rings:
        pytest.skip("No rings")
    result = evaluate_statement("some statement", rings, top_k=2)
    assert "can_help" in result
    assert "ring_id" in result
    assert "reasons" in result
    assert "intent" in result
    assert isinstance(result["can_help"], bool)
    assert result["ring_id"] is None or isinstance(result["ring_id"], str)


def test_create_engine(rings: list[RingIndex]) -> None:
    rings_list, evaluate = create_engine(str(RINGS_DIR))
    assert len(rings_list) >= 1
    out = evaluate("test query")
    assert "can_help" in out and "reasons" in out


def test_evaluate_passage_empty_returns_extract_error(rings: list[RingIndex]) -> None:
    """Empty passage yields extract_error and no facts."""
    if not rings:
        pytest.skip("No rings")
    result = evaluate_passage("", rings)
    assert "extract_error" in result
    assert result["extract_error"] is not None
    assert result["facts"] == []
    assert result["summary"]["total"] == 0
    assert result["summary"]["can_help_count"] == 0
    assert result["summary"]["i_can_help_with"] == []


def test_evaluate_passage_returns_shape(rings: list[RingIndex]) -> None:
    """evaluate_passage returns facts, summary, and i_can_help_with."""
    if not rings:
        pytest.skip("No rings")
    # Use a non-empty passage; may get extract_error if no API key, or facts if key set
    result = evaluate_passage("The average claim amount is over 100. How many students?", rings)
    assert "facts" in result
    assert "summary" in result
    assert "extract_error" in result
    assert "total" in result["summary"]
    assert "can_help_count" in result["summary"]
    assert "i_can_help_with" in result["summary"]
    assert isinstance(result["facts"], list)
    assert isinstance(result["summary"]["i_can_help_with"], list)
