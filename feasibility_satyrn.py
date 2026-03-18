"""
Satyrn feasibility checker: verify that an Intent can be realized with Satyrn operators.

Infer required operators from intent (aggregations, filters, group_by, temporal).
Verify operators exist in SATYRN_CATALOG and attribute types from Ring are compatible.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ring_index import RingIndex

# Fixed operator catalog (typed). Do not change semantics.
# Format: op_name -> (input_types..., output_type)
SATYRN_CATALOG: dict[str, tuple[tuple[str, ...], str]] = {
    # Aggregation
    "Average": (("Series",), "Numeric"),
    "Count": (("Series",), "Numeric"),
    "CountDistinct": (("Series",), "Numeric"),
    "Maximum": (("Series",), "Numeric"),
    "Minimum": (("Series",), "Numeric"),
    "Median": (("Series",), "Numeric"),
    "Mode": (("Series",), "Any"),
    "Sum": (("Series",), "Numeric"),
    "StandardDeviation": (("Series",), "Numeric"),
    # Aggregation Per Group
    "GroupAggregate": (("Series", "Series", "agg_op"), "Table"),
    # Logical
    "And": (("Boolean", "Boolean"), "Boolean"),
    "Or": (("Boolean", "Boolean"), "Boolean"),
    "Not": (("Boolean",), "Boolean"),
    # Numeric Comparisons
    "Equals": (("Any", "Any"), "Boolean"),
    "GreaterThan": (("Numeric", "Numeric"), "Boolean"),
    "GreaterThanOrEqual": (("Numeric", "Numeric"), "Boolean"),
    "LessThan": (("Numeric", "Numeric"), "Boolean"),
    "LessThanOrEqual": (("Numeric", "Numeric"), "Boolean"),
    "Between": (("Numeric", "Numeric", "Numeric"), "Boolean"),
    # Special
    "RetrieveData": (("Entity", "[Attribute]"), "Table"),
    "Filter": (("Table", "PredicateString"), "Table"),
    "Limit": (("Table", "Integer"), "Table"),
    "Sort": (("Table", "Series", "DirectionString"), "Table"),
    # Set
    "Union": (("Table", "Table"), "Table"),
    "Intersection": (("Table", "Table"), "Table"),
    "SetDifference": (("Table", "Table"), "Table"),
    # Temporal
    "Earliest": (("Series",), "Datetime"),
    "Latest": (("Series",), "Datetime"),
    "MostFrequentTime": (("Series",), "Datetime"),
    "GroupTemporalSuperlative": (("Series", "Series", "op"), "Table"),
    # Temporal Comparison
    "EqualsTime": (("Datetime", "Datetime"), "Boolean"),
    "After": (("Datetime", "Datetime"), "Boolean"),
    "OnOrAfter": (("Datetime", "Datetime"), "Boolean"),
    "Before": (("Datetime", "Datetime"), "Boolean"),
    "OnOrBefore": (("Datetime", "Datetime"), "Boolean"),
    "BetweenTime": (("Datetime", "Datetime", "Datetime"), "Boolean"),
}

# Ring attribute types that satisfy Satyrn "Numeric" (aggregation/comparison)
NUMERIC_RING_TYPES = {"Numeric", "Metric"}
# Ring attribute types that satisfy Satyrn "Datetime"
DATETIME_RING_TYPES = {"Datetime"}
# Ring attribute types that satisfy group_by (categorical dimension)
CATEGORICAL_RING_TYPES = {"Categorical"}
# Aggregation ops that require Numeric series
NUMERIC_AGG_OPS = {"Average", "Sum", "Maximum", "Minimum", "Median", "StandardDeviation"}
# Aggregation ops that accept any series (Count, CountDistinct, Mode)
ANY_AGG_OPS = {"Count", "CountDistinct", "Mode"}
# Temporal superlative ops
TEMPORAL_SUPERLATIVE_OPS = {"Earliest", "Latest", "MostFrequentTime"}
# Numeric comparison ops (require Numeric)
NUMERIC_COMPARISON_OPS = {"GreaterThan", "GreaterThanOrEqual", "LessThan", "LessThanOrEqual", "Between"}
# Temporal comparison ops (require Datetime)
TEMPORAL_COMPARISON_OPS = {"EqualsTime", "After", "OnOrAfter", "Before", "OnOrBefore", "BetweenTime"}


def _ring_types_include(ring_types: list[str], required: set[str]) -> bool:
    """True if ring attribute types (e.g. ['Numeric','Metric']) satisfy required set."""
    return bool(set(ring_types) & required)


def _get_attr_types(ring: RingIndex, entity: str, attr: str) -> list[str]:
    """Return Ring attribute type list for (entity, attribute), or empty list."""
    info = ring.get_attribute_info(entity, attr)
    if info is None:
        return []
    return list(info.types)


def _infer_required_operators(intent: dict[str, Any]) -> list[tuple[str, str | None, str | None]]:
    """
    Infer (op_name, entity, attribute) for type checking. entity/attr None when not applicable.
    """
    required: list[tuple[str, str | None, str | None]] = []
    # RetrieveData + Filter always needed if we have entities/attributes
    if intent.get("entities") or intent.get("attributes"):
        required.append(("RetrieveData", None, None))
        if intent.get("filters"):
            required.append(("Filter", None, None))

    # Aggregations: require numeric or any
    for agg in intent.get("aggregations", []):
        if not isinstance(agg, str):
            continue
        cap = agg.strip()
        if cap in NUMERIC_AGG_OPS or cap in ANY_AGG_OPS or cap in SATYRN_CATALOG:
            required.append((cap, None, None))

    # group_by -> GroupAggregate
    if intent.get("group_by"):
        required.append(("GroupAggregate", None, None))

    # filters: comparison ops from filter op field
    for f in intent.get("filters", []):
        if isinstance(f, dict):
            op = f.get("op") or f.get("operator")
            if isinstance(op, str):
                op = op.strip()
                if op in NUMERIC_COMPARISON_OPS:
                    required.append((op, f.get("entity"), f.get("attribute")))
                elif op in TEMPORAL_COMPARISON_OPS:
                    required.append((op, f.get("entity"), f.get("attribute")))
                elif op in ("Between", "between"):
                    required.append(("Between", f.get("entity"), f.get("attribute")))

    # temporal_constraints
    for tc in intent.get("temporal_constraints", []):
        if isinstance(tc, dict):
            op = tc.get("op") or tc.get("operator")
            if isinstance(op, str) and op in TEMPORAL_COMPARISON_OPS:
                required.append((op, tc.get("entity"), tc.get("attribute")))
        elif isinstance(tc, str) and tc in TEMPORAL_SUPERLATIVE_OPS:
            required.append((tc, None, None))

    # Top K / sort + limit: require Sort + Limit; sort attribute must be Numeric or Datetime
    if intent.get("limit") or intent.get("top_k") or intent.get("sort"):
        required.append(("Sort", None, None))
        required.append(("Limit", None, None))

    return required


def check_satyrn_feasibility(intent: dict[str, Any], ring: RingIndex) -> tuple[bool, str]:
    """
    Verify that the Intent can be realized with Satyrn operators by building
    a symbolic plan. Delegates to satyrn_planner.build_satyrn_plan.

    Returns:
        (feasible, reason): True and empty reason if plan built; False and reason otherwise.
    """
    from satyrn_planner import build_satyrn_plan
    ok, _plan, reason, _reasoning = build_satyrn_plan(intent, ring)
    return ok, reason


def _check_satyrn_feasibility_legacy(intent: dict[str, Any], ring: RingIndex) -> tuple[bool, str]:
    """Legacy type-check only (used internally by planner)."""
    if intent.get("parse_error"):
        return False, intent.get("parse_error", "Intent parse failed")
    if intent.get("resolve_error"):
        return False, intent.get("resolve_error", "Intent resolve failed")

    required = _infer_required_operators(intent)

    for op_name, entity, attr in required:
        if op_name not in SATYRN_CATALOG:
            return False, f"Satyrn operator '{op_name}' not in catalog"

        if op_name in NUMERIC_AGG_OPS:
            # Must have at least one Numeric/Metric attribute in the Ring to aggregate
            attrs = intent.get("attributes", [])
            has_numeric = False
            for a in attrs:
                e = a.get("entity") if isinstance(a, dict) else None
                an = a.get("attribute") if isinstance(a, dict) else (a[1] if isinstance(a, (list, tuple)) else None)
                if e is None or an is None:
                    continue
                types = _get_attr_types(ring, e, an)
                if _ring_types_include(types, NUMERIC_RING_TYPES):
                    has_numeric = True
                    break
            if not has_numeric:
                return False, f"Aggregation '{op_name}' requires a Numeric/Metric attribute in the Ring"

        if op_name in TEMPORAL_SUPERLATIVE_OPS:
            # Must have Datetime attribute for temporal superlative
            attrs = intent.get("attributes", []) + [
                x for x in intent.get("temporal_constraints", []) if isinstance(x, dict)
            ]
            has_datetime = False
            for a in attrs:
                e = a.get("entity") if isinstance(a, dict) else None
                an = a.get("attribute") if isinstance(a, dict) else None
                if e and an:
                    types = _get_attr_types(ring, e, an)
                    if _ring_types_include(types, DATETIME_RING_TYPES):
                        has_datetime = True
                        break
            if not has_datetime:
                # Check all attributes for any datetime
                for a in intent.get("attributes", []):
                    if isinstance(a, dict):
                        types = _get_attr_types(ring, a.get("entity", ""), a.get("attribute", ""))
                        if _ring_types_include(types, DATETIME_RING_TYPES):
                            has_datetime = True
                            break
            if intent.get("temporal_constraints") and not has_datetime:
                return False, f"Temporal op '{op_name}' requires a Datetime attribute in the Ring"

        if entity and attr and op_name in NUMERIC_COMPARISON_OPS:
            types = _get_attr_types(ring, entity, attr)
            if types and not _ring_types_include(types, NUMERIC_RING_TYPES):
                return False, (
                    f"Comparison '{op_name}' on entity '{entity}' attribute '{attr}' "
                    "requires Numeric/Metric type in the Ring"
                )

        if entity and attr and op_name in TEMPORAL_COMPARISON_OPS:
            types = _get_attr_types(ring, entity, attr)
            if types and not _ring_types_include(types, DATETIME_RING_TYPES):
                return False, (
                    f"Temporal comparison '{op_name}' on entity '{entity}' attribute '{attr}' "
                    "requires Datetime type in the Ring"
                )

    # group_by: require each group_by attribute to resolve and be Categorical (or not Numeric)
    for g in intent.get("group_by", []):
        if isinstance(g, dict):
            entity = g.get("entity")
            attr = g.get("attribute")
            if entity and attr:
                types = _get_attr_types(ring, entity, attr)
                if types and not _ring_types_include(types, CATEGORICAL_RING_TYPES):
                    if _ring_types_include(types, NUMERIC_RING_TYPES):
                        return False, (
                            f"group_by attribute '{attr}' on entity '{entity}' should be Categorical, not Numeric"
                        )

    # filters: each filter must reference resolvable attribute (already resolved); type-check
    for f in intent.get("filters", []):
        if not isinstance(f, dict):
            continue
        entity = f.get("entity")
        attr = f.get("attribute")
        op = (f.get("op") or f.get("operator") or "").strip()
        if not entity or not attr:
            continue
        types = _get_attr_types(ring, entity, attr)
        if op in NUMERIC_COMPARISON_OPS and types and not _ring_types_include(types, NUMERIC_RING_TYPES):
            return False, (
                f"Filter op '{op}' on entity '{entity}' attribute '{attr}' requires Numeric/Metric type"
            )
        if op in TEMPORAL_COMPARISON_OPS and types and not _ring_types_include(types, DATETIME_RING_TYPES):
            return False, (
                f"Filter op '{op}' on entity '{entity}' attribute '{attr}' requires Datetime type"
            )

    # Top K / sort + limit: sort attribute (if present) must be Numeric or Datetime
    sort_spec = intent.get("sort")
    if sort_spec and isinstance(sort_spec, dict):
        entity = sort_spec.get("entity")
        attr = sort_spec.get("attribute")
        if entity and attr:
            types = _get_attr_types(ring, entity, attr)
            if types and not _ring_types_include(types, NUMERIC_RING_TYPES) and not _ring_types_include(types, DATETIME_RING_TYPES):
                return False, (
                    f"Sort attribute '{attr}' on entity '{entity}' must be Numeric/Metric or Datetime"
                )
    # If intent has limit/top_k/sort but no sort attribute, we still require Sort+Limit (no attr type check)

    return True, ""
