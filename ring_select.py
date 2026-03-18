"""
Ring selection: LLM-based ranking only.

Prompt includes statement and per ring: rid, name, description, entity names,
attribute nicenames. Returns top K ring ids ranked by likelihood to answer/verify.
If parsing fails, fallback to all rings (in order). No lexical heuristics.
"""

from __future__ import annotations

import json
import os
import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ring_index import RingIndex


def _ring_summary(ring: RingIndex) -> str:
    """Build summary: rid, name, description, entity names, attribute nicenames."""
    parts = [f"rid={ring.rid}", f"name={ring.name}", f"description={ring.description}"]
    parts.append("entities=" + ", ".join(ring.entities.keys()))
    nicenames: list[str] = []
    for ent in ring.entities.values():
        for a in list(ent.attributes.values()) + list(ent.aggregable_attributes.values()):
            nicenames.extend(a.nicenames or [a.name])
    parts.append("attribute_nicenames=" + ", ".join(nicenames[:50]))  # cap for prompt size
    return " | ".join(parts)


def _ring_selection_explanation(
    rings: list[RingIndex],
    selected: list[RingIndex],
    ranking_method: str,
    ranking_rationale: str | None = None,
) -> dict[str, Any]:
    """Build explanation.ring_selection dict (deterministic, no LLM)."""
    return {
        "rings_considered": [r.rid for r in rings],
        "ranking_method": ranking_method,
        "selected_ring_id": selected[0].rid if selected else None,
        **({"ranking_rationale": ranking_rationale} if ranking_rationale else {}),
    }


def select_rings_llm_only(
    statement: str,
    rings: list[RingIndex],
    k: int = 3,
    model: str | None = None,
    api_key: str | None = None,
) -> tuple[list[RingIndex], dict[str, Any]]:
    """
    Select top-K Rings using LLM only. Returns (selected_rings, ring_selection_explanation).
    Explanation: rings_considered, ranking_method "llm", selected_ring_id, optional ranking_rationale.
    """
    empty_expl = _ring_selection_explanation(rings, [], "fallback")
    if not rings or k <= 0:
        return [], empty_expl
    try:
        from openai import OpenAI
    except ImportError:
        return rings[:k], _ring_selection_explanation(rings, rings[:k], "fallback")
    key = api_key or os.environ.get("OPENAI_API_KEY")
    if not key:
        return rings[:k], _ring_selection_explanation(rings, rings[:k], "fallback")

    client = OpenAI(api_key=key)
    model_name = model or "gpt-4o-mini"
    ring_summaries = [_ring_summary(r) for r in rings]
    prompt = (
        "Which of these data sources (Rings) could possibly answer or verify this statement?\n"
        "Return the top K ring ids ranked by likelihood (most likely first).\n\n"
        f"Statement: {statement}\n\n"
        "Rings:\n" + "\n".join(ring_summaries) + "\n\n"
        "Return ONLY valid JSON with this exact structure:\n"
        '{"ranked_ring_ids": ["rid1", "rid2", "rid3"]}\n\n'
        "JSON:"
    )
    try:
        resp = client.chat.completions.create(
            model=model_name,
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
        )
        content = (resp.choices[0].message.content or "").strip()
        if "```" in content:
            start = content.find("{")
            end = content.rfind("}") + 1
            if start >= 0 and end > start:
                content = content[start:end]
        data = json.loads(content)
        rids = data.get("ranked_ring_ids", [])
        if not isinstance(rids, list):
            selected = rings[:k]
            return selected, _ring_selection_explanation(rings, selected, "fallback")
        rid_to_ring = {r.rid: r for r in rings}
        result: list[RingIndex] = []
        for rid in rids[:k]:
            if rid in rid_to_ring:
                result.append(rid_to_ring[rid])
        for r in rings:
            if r not in result:
                result.append(r)
        selected = result[:k]
        return selected, _ring_selection_explanation(rings, selected, "llm")
    except Exception:
        selected = rings[:k]
        return selected, _ring_selection_explanation(rings, selected, "fallback")


def select_rings(
    statement: str,
    rings: list[RingIndex],
    k: int = 3,
    use_llm: bool | None = None,
    **kwargs: Any,
) -> tuple[list[RingIndex], dict[str, Any]]:
    """
    Ring selection: returns (selected_rings, ring_selection_explanation).
    Explanation: rings_considered, ranking_method ("llm" or "fallback"), selected_ring_id.
    """
    if use_llm is None:
        use_llm = True
    if use_llm and os.environ.get("OPENAI_API_KEY"):
        return select_rings_llm_only(statement, rings, k=k, **kwargs)
    selected = rings[:k]
    return selected, _ring_selection_explanation(rings, selected, "fallback")
