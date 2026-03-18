"""
Intent resolver: map attribute references (names, nicenames, partial phrases) to
ring-grounded (entity, attribute) pairs. Outputs normalized intent with
intent["attributes"] = [{"entity": "...", "attribute": "..."}]. Sets resolve_error
if required attributes cannot be resolved.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ring_index import RingIndex


def _tokenize(text: str) -> set[str]:
    """Lowercase alphanumeric tokens (length > 1)."""
    text = (text or "").lower()
    tokens = re.findall(r"[a-z0-9]+", text)
    return set(t for t in tokens if len(t) > 1)


def _resolve_one(
    ring: RingIndex,
    entity_hint: str | None,
    attr_ref: str,
) -> tuple[str, str] | None:
    """
    Resolve a single attribute reference to (entity, attribute).
    (a) exact match on attribute name
    (b) match against attribute nicenames (case-insensitive)
    (c) fallback fuzzy token overlap across all ring attributes/nicenames
    """
    attr_ref_clean = (attr_ref or "").strip()
    if not attr_ref_clean:
        return None

    entities_to_try = [entity_hint] if entity_hint and entity_hint in ring.entities else list(ring.entities)

    # (a) exact match on attribute name
    for ent_name in entities_to_try:
        ent = ring.entities.get(ent_name)
        if not ent:
            continue
        for attr_name, info in list(ent.attributes.items()) + list(ent.aggregable_attributes.items()):
            if info.name == attr_ref_clean:
                return (ent_name, attr_name)

    # (b) match against nicenames (case-insensitive)
    attr_lower = attr_ref_clean.lower()
    for ent_name in entities_to_try:
        ent = ring.entities.get(ent_name)
        if not ent:
            continue
        for attr_name, info in list(ent.attributes.items()) + list(ent.aggregable_attributes.items()):
            for nn in info.nicenames or []:
                if (nn or "").lower() == attr_lower:
                    return (ent_name, attr_name)

    # (c) fuzzy token overlap
    ref_tokens = _tokenize(attr_ref_clean)
    if not ref_tokens:
        return None
    best: tuple[str, str, int] | None = None
    for ent_name in ring.entities:
        ent = ring.entities[ent_name]
        for attr_name, info in list(ent.attributes.items()) + list(ent.aggregable_attributes.items()):
            candidates = [info.name] + (info.nicenames or [])
            for c in candidates:
                ct = _tokenize(c)
                overlap = len(ref_tokens & ct)
                if overlap > 0 and (best is None or overlap > best[2]):
                    best = (ent_name, attr_name, overlap)
    if best is not None:
        return (best[0], best[1])
    return None


def resolve_intent(intent: dict[str, Any], ring: RingIndex) -> dict[str, Any]:
    """
    Map attribute references to ring-grounded (entity, attribute) pairs.
    Normalizes intent["attributes"] to [{"entity": "...", "attribute": "..."}].
    Normalizes filters and group_by to use resolved entity/attribute where applicable.
    Sets intent["resolve_error"] with details if any required reference cannot be resolved.
    Returns the (possibly mutated) intent.
    """
    errors: list[str] = []

    # Normalize attributes
    raw_attrs = intent.get("attributes", [])
    resolved_attrs: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in raw_attrs:
        if isinstance(item, dict):
            e_hint = item.get("entity")
            a_ref = item.get("attribute")
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            e_hint, a_ref = item[0], item[1]
        elif isinstance(item, str):
            e_hint, a_ref = None, item
        else:
            continue
        a_ref = a_ref if isinstance(a_ref, str) else str(a_ref)
        pair = _resolve_one(ring, e_hint, a_ref)
        if pair is None:
            errors.append(f"Could not resolve attribute '{a_ref}' (entity hint: {e_hint})")
            continue
        if pair not in seen:
            seen.add(pair)
            resolved_attrs.append({"entity": pair[0], "attribute": pair[1]})
    intent["attributes"] = resolved_attrs

    # Normalize filters
    raw_filters = intent.get("filters", [])
    resolved_filters: list[dict[str, Any]] = []
    for f in raw_filters:
        if not isinstance(f, dict):
            continue
        e_hint = f.get("entity")
        a_ref = f.get("attribute")
        if a_ref is None:
            continue
        a_ref = str(a_ref)
        pair = _resolve_one(ring, e_hint, a_ref)
        if pair is None:
            errors.append(f"Could not resolve filter attribute '{a_ref}' (entity hint: {e_hint})")
            continue
        resolved_filters.append({
            "entity": pair[0],
            "attribute": pair[1],
            "op": f.get("op") or f.get("operator", "Equals"),
            "value": f.get("value"),
        })
    intent["filters"] = resolved_filters

    # Normalize group_by
    raw_group = intent.get("group_by", [])
    resolved_group: list[dict[str, str]] = []
    for g in raw_group:
        if isinstance(g, dict):
            e_hint = g.get("entity")
            a_ref = g.get("attribute")
        elif isinstance(g, (list, tuple)) and len(g) >= 2:
            e_hint, a_ref = g[0], g[1]
        else:
            continue
        a_ref = a_ref if isinstance(a_ref, str) else str(a_ref)
        pair = _resolve_one(ring, e_hint, a_ref)
        if pair is None:
            errors.append(f"Could not resolve group_by attribute '{a_ref}' (entity hint: {e_hint})")
            continue
        resolved_group.append({"entity": pair[0], "attribute": pair[1]})
    intent["group_by"] = resolved_group

    if errors:
        intent["resolve_error"] = "; ".join(errors)
    elif "resolve_error" in intent:
        del intent["resolve_error"]
    return intent
