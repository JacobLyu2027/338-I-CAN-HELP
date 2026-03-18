"""
Satyrn planner: build a symbolic operator chain from a resolved intent and ring.

The plan is NOT executable; it is a list of steps (RetrieveData, Filter, etc.)
that could answer or verify the statement. If any step cannot be constructed
or is not in the catalog, the planner fails with a reason.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from feasibility_ring import check_ring_feasibility
from feasibility_satyrn import (
    NUMERIC_AGG_OPS,
    NUMERIC_RING_TYPES,
    SATYRN_CATALOG,
    TEMPORAL_SUPERLATIVE_OPS,
    _get_attr_types,
    _ring_types_include,
)

if TYPE_CHECKING:
    from ring_index import RingIndex


def build_satyrn_plan(intent: dict[str, Any], ring: RingIndex) -> tuple[bool, list[dict[str, Any]] | None, str, list[str]]:
    """
    Build a symbolic Satyrn operator chain for the intent on the given ring.
    Accumulates natural-language step reasons into satyrn_reasoning.

    Returns:
        (ok, plan, error_reason, satyrn_reasoning): If ok, plan and satyrn_reasoning are set; else plan is None and error_reason is set.
    """
    empty_reasoning: list[str] = []
    if intent.get("parse_error"):
        return False, None, intent.get("parse_error", "Intent parse failed"), empty_reasoning
    if intent.get("resolve_error"):
        return False, None, intent.get("resolve_error", "Intent resolve failed"), empty_reasoning

    # 1) Join connectivity and attribute existence (reuse feasibility_ring)
    ring_ok, ring_reason, _join_path = check_ring_feasibility(intent, ring)
    if not ring_ok:
        return False, None, ring_reason, empty_reasoning

    plan: list[dict[str, Any]] = []
    satyrn_reasoning: list[str] = []
    entities = list(intent.get("entities", []))
    attributes = intent.get("attributes", [])
    # Derive entities from attributes if not listed
    for a in attributes:
        if isinstance(a, dict) and a.get("entity") and a["entity"] not in entities:
            entities.append(a["entity"])
    if not entities:
        entities = list({a.get("entity") for a in attributes if isinstance(a, dict) and a.get("entity")})
    if not entities:
        return False, None, "No entities or attributes in intent", empty_reasoning

    # 2) RetrieveData: primary entity + attribute list
    attr_names = []
    for a in attributes:
        if isinstance(a, dict) and a.get("entity") and a.get("attribute"):
            attr_names.append(f"{a['entity']}.{a['attribute']}")
    primary_entity = entities[0] if entities else None
    if not primary_entity:
        return False, None, "No primary entity for RetrieveData", empty_reasoning
    if "RetrieveData" not in SATYRN_CATALOG:
        return False, None, "RetrieveData not in catalog", empty_reasoning
    attr_list = list({a.get("attribute") for a in attributes if isinstance(a, dict) and a.get("attribute")})
    if not attr_list:
        attr_list = [a.get("attribute") for a in attributes if isinstance(a, dict) and a.get("attribute")]
    attr_parts = [f"{a.get('entity', primary_entity)}.{a.get('attribute')}" for a in attributes if isinstance(a, dict) and a.get("attribute")]
    attr_display = ", ".join(attr_parts) if attr_parts else "attributes"
    plan.append({
        "op": "RetrieveData",
        "entity": primary_entity,
        "attributes": attr_list or ["*"],
    })
    satyrn_reasoning.append(f"Retrieve {attr_display} from {primary_entity}")

    # 3) Filter steps for each intent filter
    for f in intent.get("filters", []):
        if not isinstance(f, dict) or not f.get("attribute"):
            continue
        entity = f.get("entity")
        attr = f.get("attribute")
        op = f.get("op") or f.get("operator") or "Equals"
        value = f.get("value")
        if "Filter" not in SATYRN_CATALOG:
            return False, None, "Filter not in catalog", satyrn_reasoning
        pred = f"{entity}.{attr} {op} {value}" if value is not None else f"{entity}.{attr} {op}"
        plan.append({"op": "Filter", "predicate": pred})
        satyrn_reasoning.append(f"Filter {pred}")

    # 4) GroupAggregate if group_by exists
    group_by = intent.get("group_by", [])
    if group_by:
        if "GroupAggregate" not in SATYRN_CATALOG:
            return False, None, "GroupAggregate not in catalog", satyrn_reasoning
        agg_op = "Average"
        for agg in intent.get("aggregations", []):
            if isinstance(agg, str) and agg in SATYRN_CATALOG:
                agg_op = agg
                break
        gb_str = ", ".join(f"{g.get('entity')}.{g.get('attribute')}" for g in group_by if isinstance(g, dict))
        plan.append({
            "op": "GroupAggregate",
            "group_by": [{"entity": g.get("entity"), "attribute": g.get("attribute")} for g in group_by if isinstance(g, dict)],
            "agg_op": agg_op,
        })
        satyrn_reasoning.append(f"Group by {gb_str} and apply {agg_op}")

    # 5) Sort + Limit if top_k / limit / sort
    if intent.get("limit") or intent.get("top_k") or intent.get("sort"):
        sort_spec = intent.get("sort")
        if isinstance(sort_spec, dict) and sort_spec.get("entity") and sort_spec.get("attribute"):
            if "Sort" not in SATYRN_CATALOG:
                return False, None, "Sort not in catalog", satyrn_reasoning
            sort_attr = f"{sort_spec['entity']}.{sort_spec['attribute']}"
            plan.append({
                "op": "Sort",
                "attribute": sort_attr,
                "direction": "asc",
            })
            satyrn_reasoning.append(f"Sort by {sort_attr}")
        if "Limit" not in SATYRN_CATALOG:
            return False, None, "Limit not in catalog", satyrn_reasoning
        limit_n = intent.get("limit") or intent.get("top_k") or 10
        plan.append({"op": "Limit", "n": limit_n})
        satyrn_reasoning.append(f"Limit to {limit_n}")

    # 6) Final aggregation (if not already GroupAggregate)
    aggregations = intent.get("aggregations", [])
    if aggregations and not group_by:
        agg = aggregations[0] if isinstance(aggregations[0], str) else str(aggregations[0])
        if agg not in SATYRN_CATALOG:
            return False, None, f"Aggregation '{agg}' not in catalog", satyrn_reasoning
        if agg in NUMERIC_AGG_OPS:
            agg_attr = None
            for a in attributes:
                if isinstance(a, dict) and a.get("entity") and a.get("attribute"):
                    types = _get_attr_types(ring, a["entity"], a["attribute"])
                    if _ring_types_include(types, NUMERIC_RING_TYPES):
                        agg_attr = f"{a['entity']}.{a['attribute']}"
                        break
            if not agg_attr:
                return False, None, f"Aggregation '{agg}' requires a Numeric/Metric attribute", satyrn_reasoning
            plan.append({"op": agg, "attribute": agg_attr})
            satyrn_reasoning.append(f"Apply {agg} to {agg_attr}")
        else:
            attr = None
            for a in attributes:
                if isinstance(a, dict) and a.get("attribute"):
                    attr = f"{a.get('entity', '')}.{a['attribute']}"
                    break
            if not attr and attributes:
                a = attributes[0]
                if isinstance(a, dict):
                    attr = f"{a.get('entity', '')}.{a.get('attribute', '')}"
            plan.append({"op": agg, "attribute": attr or "count"})
            satyrn_reasoning.append(f"Apply {agg} to {attr or 'count'}")

    # 7) Temporal superlative if requested
    for tc in intent.get("temporal_constraints", []):
        if isinstance(tc, str) and tc in TEMPORAL_SUPERLATIVE_OPS:
            if tc not in SATYRN_CATALOG:
                return False, None, f"Temporal op '{tc}' not in catalog", satyrn_reasoning
            plan.append({"op": tc})
            satyrn_reasoning.append(f"Apply {tc}")

    return True, plan, "", satyrn_reasoning
