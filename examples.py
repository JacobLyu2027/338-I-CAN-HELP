"""
Demo / test script for the I Can Help Feasibility Engine.

Runs a set of statements that should pass (can_help=true when Ring + Satyrn support)
and statements that should fail (can_help=false with clear reason).

Usage:
  python examples.py [--llm] [rings_dir]
  USE_LLM_RING_SELECTOR=true OPENAI_API_KEY=... python examples.py

Without OPENAI_API_KEY, intent parsing returns empty intent (parse_error), so
feasibility will fail for most statements. With OPENAI_API_KEY set, real
intent is parsed and feasibility is meaningful.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# Ensure package root is on path
_root = Path(__file__).resolve().parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from can_help import create_engine, evaluate_statement


# Should pass: entities exist, tables connect, Satyrn supports ops, types match
SHOULD_PASS = [
    "average age of students in three credit courses",
    "fastest 100m time per event",
    "total settlement amount per policy",
]

# Should fail: wrong domain (e.g. salary in swimming), missing entity/attr, type mismatch
SHOULD_FAIL = [
    "average salary of swimmers",
    "largest building in the hospital",
    "students older than insurance policies",
]


def main() -> None:
    parser = argparse.ArgumentParser(description="I Can Help examples / demo")
    parser.add_argument("--llm", action="store_true", help="Use LLM ring selector")
    parser.add_argument("rings_dir", nargs="?", default=None, help="Path to Rings folder")
    args = parser.parse_args()
    if args.llm:
        os.environ["USE_LLM_RING_SELECTOR"] = "true"

    rings_dir = args.rings_dir
    rings, evaluate = create_engine(rings_dir)
    print(f"Loaded {len(rings)} Ring(s): {[r.rid for r in rings]}\n")

    print("=" * 60)
    print("SHOULD PASS (expect can_help=true when intent parses correctly)")
    print("=" * 60)
    for statement in SHOULD_PASS:
        result = evaluate(statement)
        ok = "PASS" if result["can_help"] else "FAIL"
        print(f"\n[{ok}] {statement}")
        print(f"  can_help={result['can_help']}, ring_id={result['ring_id']}")
        print(f"  reasons={result.get('reasons', [])}")

    print("\n" + "=" * 60)
    print("SHOULD FAIL (expect can_help=false with clear reason)")
    print("=" * 60)
    for statement in SHOULD_FAIL:
        result = evaluate(statement)
        ok = "PASS" if not result["can_help"] else "FAIL"
        print(f"\n[{ok}] {statement}")
        print(f"  can_help={result['can_help']}, ring_id={result['ring_id']}")
        print(f"  reasons={result.get('reasons', [])}")

    print("\nDone.")


if __name__ == "__main__":
    main()
