"""
Ring feasibility checker: deterministically verify that an Intent is feasible on a Ring.

Checks:
  a) All referenced attributes exist in the Ring (via get_attribute_info on normalized intent)
  b) Attribute types match required operations (deferred to Satyrn checker)
  c) All required entities' tables are connected via the table-level join graph
     (required_entities from intent; map to required_tables via entity_to_table;
      BFS on table_graph allowing paths through join tables like Enrolled_in)

Does NOT execute joins or queries.
"""

from __future__ import annotations

from collections import deque
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ring_index import RingIndex


def normalize_intent_references(intent: dict[str, Any]) -> dict[str, Any]:
    """
    Normalize intent entity/attribute references to a consistent format.
    Supports both legacy (list-of-tuples, bare strings) and new dict format.
    Returns a dict with:
      "attributes": list of {"entity": str, "attribute": str}
      "filters": list of {"entity": str, "attribute": str, "op": str, "value": any}
      "group_by": list of {"entity": str, "attribute": str}
    Pairs with missing entity are left as entity=None (caller may need to resolve).
    """
    out_attrs: list[dict[str, Any]] = []
    for item in intent.get("attributes", []):
        if isinstance(item, dict) and "attribute" in item:
            out_attrs.append({"entity": item.get("entity"), "attribute": item.get("attribute")})
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            out_attrs.append({"entity": item[0], "attribute": item[1]})
        elif isinstance(item, str):
            out_attrs.append({"entity": None, "attribute": item})
    out_filters: list[dict[str, Any]] = []
    for f in intent.get("filters", []):
        if not isinstance(f, dict):
            continue
        e = f.get("entity")
        a = f.get("attribute")
        if a is None:
            continue
        out_filters.append({
            "entity": e,
            "attribute": a,
            "op": f.get("op") or f.get("operator", "Equals"),
            "value": f.get("value"),
        })
    out_group: list[dict[str, Any]] = []
    for g in intent.get("group_by", []):
        if isinstance(g, dict) and "attribute" in g:
            out_group.append({"entity": g.get("entity"), "attribute": g.get("attribute")})
        elif isinstance(g, (list, tuple)) and len(g) >= 2:
            out_group.append({"entity": g[0], "attribute": g[1]})
    return {"attributes": out_attrs, "filters": out_filters, "group_by": out_group}


def _normalize_attributes(intent: dict[str, Any]) -> list[tuple[str | None, str]]:
    """Normalize intent 'attributes' to list of (entity_name or None, attr_name)."""
    refs = normalize_intent_references(intent)
    out: list[tuple[str | None, str]] = []
    for a in refs["attributes"]:
        out.append((a.get("entity"), a.get("attribute")))
    return out


def _tables_connected(
    ring: RingIndex,
    required_tables: set[str],
) -> bool:
    """
    Return True iff all required tables are in the Ring and form a connected
    component in the table-level join graph. BFS traverses ALL tables (including
    intermediate join tables); we do NOT restrict traversal to required tables only.
    """
    if not required_tables:
        return True
    graph = ring.table_graph
    if not graph:
        return len(required_tables) <= 1
    start = next(iter(required_tables))
    if start not in graph:
        return len(required_tables) == 1 and start in ring.entity_to_table.values()
    reached: set[str] = {start}
    q: deque[str] = deque([start])
    while q:
        t = q.popleft()
        for neighbor in graph.get(t, []):
            if neighbor not in reached:
                reached.add(neighbor)
                q.append(neighbor)
    return required_tables <= reached


def _join_path_string(ring: RingIndex, required_tables: set[str]) -> str:
    """
    When BFS connectivity succeeds, compute the actual join path (e.g. Student → Enrolled_in → Course).
    Uses BFS with parent tracking, then backtracks from one required table to another to get path.
    Maps table names to entity names where possible (join tables stay as table names).
    """
    if not required_tables or len(required_tables) <= 1:
        if required_tables:
            t = next(iter(required_tables))
            entity = _table_to_entity_name(ring, t)
            return entity or t
        return ""
    graph = ring.table_graph
    if not graph:
        return " → ".join(required_tables)
    start = next(iter(required_tables))
    if start not in graph:
        return " → ".join(_table_to_entity_name(ring, t) or t for t in sorted(required_tables))
    # BFS with parent tracking
    parent: dict[str, str] = {}
    reached: set[str] = {start}
    q: deque[str] = deque([start])
    end: str | None = None
    while q:
        t = q.popleft()
        for neighbor in graph.get(t, []):
            if neighbor not in reached:
                reached.add(neighbor)
                parent[neighbor] = t
                q.append(neighbor)
                if neighbor in required_tables and end is None and neighbor != start:
                    end = neighbor
    if end is None:
        end = next((t for t in required_tables if t != start), None)
    if end is None:
        return _table_to_entity_name(ring, start) or start
    # Backtrack from end to start to get path
    path: list[str] = []
    cur = end
    while cur:
        path.append(cur)
        cur = parent.get(cur)
    path.reverse()
    # Map table names to entity names where possible
    table_to_entity = {v: k for k, v in ring.entity_to_table.items()}
    return " → ".join(table_to_entity.get(t, t) for t in path)


def _table_to_entity_name(ring: RingIndex, table: str) -> str | None:
    """Return entity name for a table if it is an entity table; else None."""
    for ent_name, t in ring.entity_to_table.items():
        if t == table:
            return ent_name
    return None


def check_ring_feasibility(intent: dict[str, Any], ring: RingIndex) -> tuple[bool, str, str | None]:
    """
    Verify that the Intent is feasible on the given Ring.

    Returns:
        (feasible, reason, join_path): When feasible, join_path is the path string (e.g. "Student → Enrolled_in → Course"); else None.
    """
    entities = set(intent.get("entities", []))
    attributes = _normalize_attributes(intent)
    # Derive entities from attributes and group_by when not explicitly listed
    for _e, _ in attributes:
        if _e:
            entities.add(_e)
    for g in intent.get("group_by", []):
        if isinstance(g, dict) and g.get("entity"):
            entities.add(g["entity"])
        elif isinstance(g, (list, tuple)) and len(g) >= 1:
            entities.add(g[0])
    for f in intent.get("filters", []):
        if isinstance(f, dict) and f.get("entity"):
            entities.add(f["entity"])

    # a) All referenced attributes exist in the Ring
    for entity_name, attr_name in attributes:
        if entity_name is not None:
            info = ring.get_attribute_info(entity_name, attr_name)
            if info is None:
                return False, f"Attribute '{attr_name}' on entity '{entity_name}' not found in Ring", None
        else:
            found = False
            for e in ring.entities:
                if ring.get_attribute_info(e, attr_name) is not None:
                    found = True
                    break
            if not found:
                return False, f"Attribute '{attr_name}' not found in Ring", None

    # b) Attribute types match required operations — deferred to Satyrn checker

    # c) All required entities' tables connected via table-level join graph
    entity_to_table = ring.entity_to_table
    required_tables: set[str] = set()
    for e in entities:
        if e not in ring.entities:
            return False, f"Entity '{e}' not found in Ring", None
        t = entity_to_table.get(e)
        if t:
            required_tables.add(t)
    if required_tables and not _tables_connected(ring, required_tables):
        return False, (
            "Required entities' tables are not connected via the join graph "
            "(intermediate join tables must be traversable)"
        ), None

    join_path = _join_path_string(ring, required_tables)
    return True, "", join_path
