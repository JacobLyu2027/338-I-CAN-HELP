"""
I Can Help Feasibility Engine — orchestrator.

Given a natural-language statement and preloaded Rings, determines whether
a valid analytic plan exists (symbolic Satyrn operator chain) that could
answer or verify the statement. can_help=true only if the planner succeeds.

Pipeline:
  1. Select top-K Rings via LLM-only ranking (fallback: all rings).
  2. Parse intent for each selected Ring (LLM; on error skip ring).
  3. Resolve intent to ring-grounded (entity, attribute) pairs.
  4. Gate: non-empty intent.
  5. Ring feasibility (join connectivity, attribute existence).
  6. Build Satyrn plan via satyrn_planner; can_help=true only if plan built.
  7. Return product-grade result: can_help, ring_id, intent, plan (when true), reasons (when false).
"""

from __future__ import annotations

import os
from typing import Any

from feasibility_ring import check_ring_feasibility
from fact_extractor import extract_facts
from intent_parser import parse_intent
from intent_resolver import resolve_intent
from ring_index import RingIndex, load_all_rings
from ring_select import select_rings
from satyrn_planner import build_satyrn_plan


def _intent_is_empty(intent: dict[str, Any]) -> bool:
    """True if intent has no attributes, aggregations, comparisons, group_by, or filters."""
    attrs = intent.get("attributes", [])
    aggs = intent.get("aggregations", [])
    comps = intent.get("comparisons", [])
    group = intent.get("group_by", [])
    filts = intent.get("filters", [])
    return (
        (not attrs or len(attrs) == 0)
        and (not aggs or len(aggs) == 0)
        and (not comps or len(comps) == 0)
        and (not group or len(group) == 0)
        and (not filts or len(filts) == 0)
    )


def _build_parsed_intent_explanation(intent: dict[str, Any]) -> dict[str, Any]:
    """Build explanation.parsed_intent: simplified view (entities, attributes, filters, group_by, aggregations)."""
    entities = list(intent.get("entities", []))
    attrs_raw = intent.get("attributes", [])
    attributes: list[str] = []
    for a in attrs_raw:
        if isinstance(a, dict) and a.get("entity") and a.get("attribute"):
            attributes.append(f"{a['entity']}.{a['attribute']}")
    filters: list[str] = []
    for f in intent.get("filters", []):
        if isinstance(f, dict) and f.get("attribute"):
            entity = f.get("entity", "")
            attr = f.get("attribute")
            op = f.get("op") or f.get("operator") or "Equals"
            value = f.get("value")
            pred = f"{entity}.{attr} {op} {value}" if value is not None else f"{entity}.{attr} {op}"
            filters.append(pred)
    group_by_raw = intent.get("group_by", [])
    group_by: list[str] = []
    for g in group_by_raw:
        if isinstance(g, dict) and g.get("entity") and g.get("attribute"):
            group_by.append(f"{g['entity']}.{g['attribute']}")
    aggs_raw = intent.get("aggregations", [])
    aggregations: list[str] = []
    attr_strs = [f"{a['entity']}.{a['attribute']}" for a in attrs_raw if isinstance(a, dict) and a.get("entity") and a.get("attribute")]
    for agg in aggs_raw:
        agg_name = agg if isinstance(agg, str) else str(agg)
        attr = attr_strs[0] if attr_strs else "?"
        aggregations.append(f"{agg_name}({attr})")
    return {
        "entities": entities,
        "attributes": attributes,
        "filters": filters,
        "group_by": group_by,
        "aggregations": aggregations,
    }


def _build_final_decision(
    ring: RingIndex,
    intent: dict[str, Any],
    join_path: str | None,
    satyrn_reasoning: list[str],
) -> str:
    """One short summary sentence: ring name, entities, join path, filters, Satyrn ops, feasible."""
    name = ring.name or ring.rid
    entities = intent.get("entities", [])
    entity_str = ", ".join(entities) if entities else "relevant entities"
    path_str = join_path if join_path else "connected tables"
    filters = intent.get("filters", [])
    filter_str = " and filters apply" if filters else ""
    op_names = []
    for step in satyrn_reasoning:
        if step.startswith("Retrieve"):
            op_names.append("Retrieve")
        elif step.startswith("Filter"):
            op_names.append("Filter")
        elif step.startswith("Group"):
            op_names.append("GroupAggregate")
        elif step.startswith("Apply"):
            op_names.append("Aggregation")
        elif step.startswith("Sort"):
            op_names.append("Sort")
        elif step.startswith("Limit"):
            op_names.append("Limit")
    ops_str = ", ".join(dict.fromkeys(op_names)) if op_names else "required operators"
    return (
        f"The {name} ring contains {entity_str} and {path_str}.{filter_str} "
        f"Satyrn supports {ops_str}, so the query is feasible."
    )


def evaluate_statement(
    statement: str,
    rings: list[RingIndex],
    top_k: int = 3,
    verbose: bool = False,
) -> dict[str, Any]:
    """
    Evaluate whether we can help answer or verify the statement.
    can_help=true only if a full symbolic Satyrn operator chain can be constructed.

    Returns:
        {
          "can_help": True | False,
          "ring_id": "..." | null,
          "intent": {...} | null,
          "plan": [...] | null,   # when can_help=true
          "reasons": [...],       # when can_help=false
          "detailed_reasons": [...]  # when verbose=True (ring ranking, parse/resolve/join/planner failures)
        }
    """
    result: dict[str, Any] = {
        "can_help": False,
        "ring_id": None,
        "intent": None,
        "plan": None,
        "reasons": [],
    }
    if verbose:
        result["detailed_reasons"] = []

    if not rings:
        result["reasons"].append("No Rings loaded")
        return result

    selected, ring_selection_expl = select_rings(statement, rings, k=top_k)
    if not selected:
        result["reasons"].append("No Rings selected for statement")
        result["explanation"] = {"ring_selection": ring_selection_expl}
        return result

    if verbose:
        result["detailed_reasons"].append({
            "stage": "ring_ranking",
            "ranked_ring_ids": [r.rid for r in selected],
        })

    reasons: list[str] = []
    explanation: dict[str, Any] = {"ring_selection": ring_selection_expl}
    for ring in selected:
        detail: dict[str, Any] = {"ring_id": ring.rid}
        intent = parse_intent(statement, ring)
        if intent.get("parse_error"):
            msg = f"Ring '{ring.rid}': intent parse failed — {intent['parse_error']}"
            reasons.append(msg)
            detail["parse_error"] = intent["parse_error"]
            if verbose:
                result["detailed_reasons"].append(detail)
            continue

        if _intent_is_empty(intent):
            msg = f"Ring '{ring.rid}': NOT_RELEVANT_TO_RING (empty intent)"
            reasons.append(msg)
            detail["ring_reason"] = "NOT_RELEVANT_TO_RING: empty intent"
            if verbose:
                result["detailed_reasons"].append(detail)
            continue

        intent = resolve_intent(intent, ring)
        if intent.get("resolve_error"):
            msg = f"Ring '{ring.rid}': resolve failed — {intent['resolve_error']}"
            reasons.append(msg)
            detail["resolve_error"] = intent["resolve_error"]
            if verbose:
                result["detailed_reasons"].append(detail)
            continue

        ring_ok, ring_reason, join_path = check_ring_feasibility(intent, ring)
        if not ring_ok:
            reasons.append(f"Ring '{ring.rid}': {ring_reason}")
            detail["ring_reason"] = ring_reason
            if verbose:
                result["detailed_reasons"].append(detail)
            continue

        plan_ok, plan, planner_reason, satyrn_reasoning = build_satyrn_plan(intent, ring)
        if not plan_ok:
            reasons.append(f"Ring '{ring.rid}': planner — {planner_reason}")
            detail["planner_reason"] = planner_reason
            if verbose:
                result["detailed_reasons"].append(detail)
            continue

        explanation["parsed_intent"] = _build_parsed_intent_explanation(intent)
        explanation["join_reasoning"] = join_path or ""
        explanation["satyrn_reasoning"] = satyrn_reasoning
        explanation["final_decision"] = _build_final_decision(
            ring, intent, join_path, satyrn_reasoning
        )
        result["can_help"] = True
        result["ring_id"] = ring.rid
        result["intent"] = intent
        result["plan"] = plan
        result["reasons"] = []
        result["explanation"] = explanation
        return result

    result["reasons"] = reasons if reasons else ["No Ring passed; no plan constructed"]
    result["explanation"] = explanation
    return result


def evaluate_passage(
    passage: str,
    rings: list[RingIndex],
    top_k: int = 3,
    verbose: bool = False,
) -> dict[str, Any]:
    """
    From a passage, extract checkable facts and evaluate each. Say "I can help"
    only for facts where we can actually build a plan.

    Returns:
        {
          "extract_error": str | None,   # if fact extraction failed
          "facts": [
            {
              "fact": str,
              "can_help": bool,
              "ring_id": str | None,
              "intent": ... | None,
              "plan": ... | None,
              "reasons": list,
              "explanation": ... | None,
            },
            ...
          ],
          "summary": {
            "total": int,
            "can_help_count": int,
            "i_can_help_with": [str, ...],   # fact text for which can_help is True
          },
        }
    """
    out: dict[str, Any] = {
        "extract_error": None,
        "facts": [],
        "summary": {"total": 0, "can_help_count": 0, "i_can_help_with": []},
    }
    facts_list, extract_err = extract_facts(passage)
    if extract_err:
        out["extract_error"] = extract_err
        return out
    if not facts_list:
        out["summary"]["total"] = 0
        return out

    i_can_help_with: list[str] = []
    for fact in facts_list:
        one = evaluate_statement(fact, rings, top_k=top_k, verbose=verbose)
        row: dict[str, Any] = {
            "fact": fact,
            "can_help": one["can_help"],
            "ring_id": one.get("ring_id"),
            "intent": one.get("intent"),
            "plan": one.get("plan"),
            "reasons": one.get("reasons", []),
        }
        if one.get("explanation"):
            row["explanation"] = one["explanation"]
        if verbose and one.get("detailed_reasons"):
            row["detailed_reasons"] = one["detailed_reasons"]
        out["facts"].append(row)
        if one["can_help"]:
            i_can_help_with.append(fact)

    out["summary"]["total"] = len(out["facts"])
    out["summary"]["can_help_count"] = len(i_can_help_with)
    out["summary"]["i_can_help_with"] = i_can_help_with
    return out


def create_engine(rings_dir: str | None = None) -> tuple[list[RingIndex], Any]:
    """
    Create the engine by loading all Rings from the given directory.

    Returns:
        (list of RingIndex, evaluate_fn) where evaluate_fn(statement, k=3, verbose=False) runs the pipeline.
    """
    import os as _os
    base = _os.path.dirname(_os.path.abspath(__file__))
    path = rings_dir or _os.path.join(base, "Rings")
    rings = load_all_rings(path)

    def evaluate(statement: str, k: int = 3, verbose: bool = False) -> dict[str, Any]:
        return evaluate_statement(statement, rings, top_k=k, verbose=verbose)

    return rings, evaluate
