"""
Ring index: load and preprocess Ring JSON files into lightweight RingIndex objects.

Each Ring contains description, entities, attributes with types, join relationships,
and aggregable attributes. This module loads all Rings from a folder and exposes
them as RingIndex instances for use by ring selection and feasibility checkers.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class AttributeInfo:
    """Metadata for a single attribute on an entity."""

    name: str
    entity_name: str
    isa: str  # e.g. "integer", "string", "date", "float"
    types: list[str]  # e.g. ["Numeric", "Metric"], ["Categorical"], ["Datetime"]
    nicenames: list[str]
    source_table: str
    joins_required: list[str]  # join path from entity table to this attribute's table


@dataclass
class EntityInfo:
    """Metadata for a single entity in a Ring."""

    name: str
    nicenames: list[str]
    table_name: str  # underlying table for id
    attributes: dict[str, AttributeInfo]  # attr_name -> AttributeInfo
    aggregable_attributes: dict[str, AttributeInfo]  # attr_name -> AttributeInfo


@dataclass
class RingIndex:
    """
    Lightweight index of one Ring: rid, description, entities, attributes,
    table-level join graph, entity-to-table mapping, and text profile.
    """

    rid: str
    name: str
    description: str
    entities: dict[str, EntityInfo]  # entity_name -> EntityInfo
    # Table-level join graph: table -> list of tables it joins to (undirected)
    table_graph: dict[str, list[str]]
    # Entity name -> underlying table name (for connectivity over join tables)
    entity_to_table: dict[str, str]
    # Text profile for selection: description + entity names + nicenames + attribute nicenames
    text_profile: str

    def get_all_attribute_names(self) -> set[str]:
        """Return all attribute names (including aggregable) across entities."""
        out: set[str] = set()
        for e in self.entities.values():
            out.update(e.attributes)
            out.update(e.aggregable_attributes)
        return out

    def get_entity_names(self) -> set[str]:
        """Return all entity names."""
        return set(self.entities)

    def get_attribute_info(self, entity_name: str, attr_name: str) -> AttributeInfo | None:
        """Return AttributeInfo for an attribute on an entity, or None."""
        ent = self.entities.get(entity_name)
        if not ent:
            return None
        return ent.attributes.get(attr_name) or ent.aggregable_attributes.get(attr_name)


def _entity_to_table(ontology: dict[str, Any]) -> dict[str, str]:
    """Build mapping from entity name to table name from ontology.entities."""
    entity_to_table: dict[str, str] = {}
    for ent in ontology.get("entities", []):
        name = ent.get("name")
        source = ent.get("id", {}).get("source", {})
        table = source.get("table")
        if name and table:
            entity_to_table[name] = table
    return entity_to_table


def _build_table_graph(data_source: dict[str, Any]) -> dict[str, list[str]]:
    """
    Build table-level join graph from data_source.joins.
    Each table maps to list of tables it joins to (undirected).
    Includes join tables (e.g. Enrolled_in) so Student and Course connect through them.
    """
    graph: dict[str, list[str]] = {}
    for j in data_source.get("joins", []):
        ft = j.get("from_table")
        tt = j.get("to_table")
        if not ft or not tt:
            continue
        if ft not in graph:
            graph[ft] = []
        if tt not in graph[ft]:
            graph[ft].append(tt)
        if tt not in graph:
            graph[tt] = []
        if ft not in graph[tt]:
            graph[tt].append(ft)
    return graph


def _joins_for_attr(attr_source: dict[str, Any]) -> list[str]:
    """Get list of join names required to reach an attribute's source table."""
    return list(attr_source.get("joins", []))


def _attr_isa_and_types(attr_data: dict[str, Any]) -> tuple[str, list[str]]:
    """Extract isa and type list from attribute dict."""
    isa = attr_data.get("isa", "string")
    types = attr_data.get("type", [])
    if isinstance(types, str):
        types = [types]
    return isa, types


def _build_entity_info(entity: dict[str, Any], table_name: str) -> EntityInfo:
    """Build EntityInfo from ontology entity dict."""
    name = entity.get("name", "")
    nicenames = list(entity.get("nicename", []))
    if isinstance(nicenames, str):
        nicenames = [nicenames]

    attributes: dict[str, AttributeInfo] = {}
    for attr_name, attr_data in entity.get("attributes", {}).items():
        source = attr_data.get("source", {})
        isa, types = _attr_isa_and_types(attr_data)
        nn = attr_data.get("nicename", [])
        if isinstance(nn, str):
            nn = [nn]
        attributes[attr_name] = AttributeInfo(
            name=attr_name,
            entity_name=name,
            isa=isa,
            types=types,
            nicenames=nn,
            source_table=source.get("table", ""),
            joins_required=_joins_for_attr(source),
        )

    aggregable_attributes: dict[str, AttributeInfo] = {}
    for attr_name, attr_data in entity.get("aggregable_attributes", {}).items():
        source = attr_data.get("source", {})
        isa, types = _attr_isa_and_types(attr_data)
        nn = attr_data.get("nicename", [])
        if isinstance(nn, str):
            nn = [nn]
        aggregable_attributes[attr_name] = AttributeInfo(
            name=attr_name,
            entity_name=name,
            isa=isa,
            types=types,
            nicenames=nn,
            source_table=source.get("table", ""),
            joins_required=_joins_for_attr(source),
        )

    return EntityInfo(
        name=name,
        nicenames=nicenames,
        table_name=table_name,
        attributes=attributes,
        aggregable_attributes=aggregable_attributes,
    )


def _build_text_profile(ring: dict[str, Any], entities: dict[str, EntityInfo]) -> str:
    """Build a single text profile for similarity scoring."""
    parts = [
        ring.get("description", ""),
        ring.get("name", ""),
    ]
    for e in entities.values():
        parts.append(e.name)
        parts.extend(e.nicenames)
        for a in list(e.attributes.values()) + list(e.aggregable_attributes.values()):
            parts.append(a.name)
            parts.extend(a.nicenames)
    return " ".join(p for p in parts if p).lower()


def load_ring(path: Path) -> RingIndex:
    """Load a single Ring JSON file and return a RingIndex."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    rid = data.get("rid", path.stem)
    name = data.get("name", rid)
    description = data.get("description", "")
    ontology = data.get("ontology", {})
    data_source = data.get("data_source", {})

    entity_to_table = _entity_to_table(ontology)
    table_graph = _build_table_graph(data_source)

    entities: dict[str, EntityInfo] = {}
    for ent in ontology.get("entities", []):
        ent_name = ent.get("name")
        if not ent_name:
            continue
        table_name = ent.get("id", {}).get("source", {}).get("table", "")
        entities[ent_name] = _build_entity_info(ent, table_name)

    # Build text profile after entities exist
    text_profile = _build_text_profile(data, entities)

    return RingIndex(
        rid=rid,
        name=name,
        description=description,
        entities=entities,
        table_graph=table_graph,
        entity_to_table=entity_to_table,
        text_profile=text_profile,
    )


def load_all_rings(rings_dir: str | Path) -> list[RingIndex]:
    """
    Load all Ring JSON files from a directory.
    Tries both 'Rings' and 'rings' if the given path does not exist.
    """
    path = Path(rings_dir)
    if not path.is_dir():
        # Try alternate casing
        alt = path.parent / ("rings" if path.name == "Rings" else "Rings")
        if alt.is_dir():
            path = alt
        else:
            return []

    indices: list[RingIndex] = []
    for f in sorted(path.glob("*.json")):
        try:
            indices.append(load_ring(f))
        except (json.JSONDecodeError, KeyError) as e:
            # Log and skip broken files
            import warnings
            warnings.warn(f"Skip {f}: {e}")
    return indices
