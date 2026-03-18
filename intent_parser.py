"""
Semantic parsing (LLM): maps natural-language statement + RingIndex to structured Intent JSON.

Takes the statement and a RingIndex, returns a structured Intent with:
  entities, attributes (entity/attribute), filters, group_by, aggregations,
  comparisons, temporal_constraints. Uses OpenAI when OPENAI_API_KEY is set;
  on parse failure returns empty intent with parse_error reason.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

try:
    from dotenv import load_dotenv
    _env_dir = Path(__file__).resolve().parent
    load_dotenv(_env_dir / ".env")
except ImportError:
    pass

if TYPE_CHECKING:
    from ring_index import RingIndex


INTENT_SCHEMA = """
Return ONLY valid JSON with this exact structure (no markdown, no explanation):
{
  "entities": [string],
  "attributes": [{"entity": string, "attribute": string}],
  "filters": [{"entity": string, "attribute": string, "op": string, "value": any}],
  "group_by": [{"entity": string, "attribute": string}],
  "aggregations": [string],
  "comparisons": [],
  "temporal_constraints": []
}
"""


def _build_ring_context(ring: RingIndex) -> str:
    """Build text summary of ring: description, entities, attributes with nicenames and types."""
    lines = [
        f"Ring: {ring.name} (rid={ring.rid})",
        f"Description: {ring.description}",
        "Entities and attributes:",
    ]
    for ent_name, ent in ring.entities.items():
        lines.append(f"  Entity: {ent_name} (nicenames: {ent.nicenames})")
        for a in list(ent.attributes.values()) + list(ent.aggregable_attributes.values()):
            lines.append(f"    - {a.name} (nicenames: {a.nicenames}, types: {a.types}, isa: {a.isa})")
    return "\n".join(lines)


def parse_intent(statement: str, ring: RingIndex) -> dict[str, Any]:
    """
    Parse the statement in the context of the given Ring into a structured Intent.

    Uses OpenAI when OPENAI_API_KEY is set. Prompt includes statement, ring
    description, entity names, attribute names + nicenames + types. Returns
    strict JSON matching the required schema. On failure returns empty intent
    with parse_error reason.
    """
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return _empty_intent(statement, "OPENAI_API_KEY not set; cannot parse intent")

    try:
        from openai import OpenAI
    except ImportError:
        return _empty_intent(statement, "openai package not installed")

    client = OpenAI(api_key=api_key)
    context = _build_ring_context(ring)
    prompt = (
        "Given the following data source (Ring) and the user's natural-language statement, "
        "extract a structured intent: which entities and attributes are referenced, "
        "any filters (entity, attribute, op, value), group_by dimensions, aggregation ops "
        "(e.g. Average, Count, Sum), and temporal_constraints if any. "
        "Only use entity and attribute names that appear in the Ring. "
        "If the statement does not reference this Ring's data, return empty arrays.\n\n"
        f"{context}\n\n"
        f"Statement: {statement}\n\n"
        f"{INTENT_SCHEMA}"
    )
    try:
        resp = client.chat.completions.create(
            model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
        )
        content = (resp.choices[0].message.content or "").strip()
        # Strip markdown code block if present
        if "```" in content:
            match = re.search(r"```(?:json)?\s*([\s\S]*?)```", content)
            if match:
                content = match.group(1).strip()
        data = json.loads(content)
        return _validate_and_normalize_intent(statement, data)
    except json.JSONDecodeError as e:
        return _empty_intent(statement, f"Invalid JSON from LLM: {e}")
    except Exception as e:
        return _empty_intent(statement, f"Intent parse error: {e}")


def _empty_intent(statement: str, parse_error: str) -> dict[str, Any]:
    """Return minimal intent with parse_error for orchestrator to skip or report."""
    return {
        "statement": statement,
        "entities": [],
        "attributes": [],
        "filters": [],
        "group_by": [],
        "aggregations": [],
        "comparisons": [],
        "temporal_constraints": [],
        "parse_error": parse_error,
    }


def _validate_and_normalize_intent(statement: str, data: Any) -> dict[str, Any]:
    """Ensure intent has required keys and correct types; add statement and no parse_error."""
    out: dict[str, Any] = {
        "statement": statement,
        "entities": _ensure_list(data.get("entities")),
        "attributes": _ensure_attributes(data.get("attributes")),
        "filters": _ensure_list(data.get("filters")),
        "group_by": _ensure_list(data.get("group_by")),
        "aggregations": _ensure_list(data.get("aggregations")),
        "comparisons": _ensure_list(data.get("comparisons")),
        "temporal_constraints": _ensure_list(data.get("temporal_constraints")),
    }
    return out


def _ensure_list(x: Any) -> list:
    if isinstance(x, list):
        return x
    return []


def _ensure_attributes(x: Any) -> list[dict[str, str]]:
    if not isinstance(x, list):
        return []
    result: list[dict[str, str]] = []
    for item in x:
        if isinstance(item, dict) and "entity" in item and "attribute" in item:
            result.append({"entity": str(item["entity"]), "attribute": str(item["attribute"])})
    return result
