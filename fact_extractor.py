"""
Extract checkable facts from a passage.

Given a paragraph or longer text, uses an LLM to identify discrete factual
claims or questions that could be checked/answered against structured data
(e.g. "The average claim amount exceeds $500", "How many students are in 3-credit courses?").
Returns a list of such facts; each can be evaluated by the feasibility engine.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

try:
    from dotenv import load_dotenv
    _env_dir = Path(__file__).resolve().parent
    load_dotenv(_env_dir / ".env")
except ImportError:
    pass

FACTS_SCHEMA = """
Return ONLY valid JSON: a single object with one key "facts" whose value is an array of strings.
Each string is one checkable fact: a clear, self-contained claim or question that could be
verified or answered using structured data (e.g. databases, tables). Examples:
- "The average claim amount is greater than $500"
- "How many students are enrolled in three-credit courses?"
- "Top 5 swimmers by 100m time"

Do NOT include:
- Purely subjective or opinion statements
- Facts that require external APIs or unstructured text (e.g. "the weather today")
- Duplicate or overlapping facts (merge them into one)

Output format (no markdown, no explanation):
{"facts": ["fact1", "fact2", ...]}
"""


def extract_facts(passage: str) -> tuple[list[str], str | None]:
    """
    Extract a list of checkable facts from a passage.

    Returns:
        (facts, error): list of fact strings, and None for error if successful
        or ([], "error message") on failure.
    """
    passage = (passage or "").strip()
    if not passage:
        return [], "Passage is empty"

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return [], "OPENAI_API_KEY not set; cannot extract facts"

    try:
        from openai import OpenAI
    except ImportError:
        return [], "openai package not installed"

    client = OpenAI(api_key=api_key)
    prompt = (
        "From the following passage, extract all checkable facts: claims or questions "
        "that could be verified or answered using structured data (tables, databases). "
        "Each fact should be a single, self-contained statement or question.\n\n"
        f"Passage:\n{passage}\n\n"
        f"{FACTS_SCHEMA}"
    )
    try:
        resp = client.chat.completions.create(
            model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
        )
        content = (resp.choices[0].message.content or "").strip()
        if "```" in content:
            match = re.search(r"```(?:json)?\s*([\s\S]*?)```", content)
            if match:
                content = match.group(1).strip()
        data = json.loads(content)
        facts_raw = data.get("facts")
        if not isinstance(facts_raw, list):
            return [], "LLM did not return a 'facts' array"
        facts = [str(f).strip() for f in facts_raw if f and str(f).strip()]
        return facts, None
    except json.JSONDecodeError as e:
        return [], f"Invalid JSON from LLM: {e}"
    except Exception as e:
        return [], f"Fact extraction error: {e}"
