#!/usr/bin/env python3
"""
Deterministic test script for the I Can Help Feasibility Engine.
No pytest dependency. Loads rings, runs connectivity test, plan-exists/fails tests, and statement tests.
When OPENAI_API_KEY is set and openai installed, expects can_help/plan per case; when missing,
expects can_help=false with parse_error in reasons.

Usage:
  python3 manual_tests.py [rings_dir]
  OPENAI_API_KEY=... python3 manual_tests.py [rings_dir]
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Load .env from project directory (same as run_can_help)
_root = Path(__file__).resolve().parent
_env_file = _root / ".env"
if _env_file.exists():
    try:
        from dotenv import load_dotenv
        load_dotenv(_env_file)
    except ImportError:
        pass
    if not os.environ.get("OPENAI_API_KEY"):
        for line in _env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, val = line.partition("=")
                if key.strip() == "OPENAI_API_KEY" and val.strip():
                    os.environ["OPENAI_API_KEY"] = val.strip()
                    break

if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from ring_index import load_all_rings
from feasibility_ring import _tables_connected
from can_help import create_engine, evaluate_statement


# --- Connectivity test: Student -> Enrolled_in -> Course (college_3) ---
def test_connectivity_through_join_tables(rings_dir: str | Path | None) -> bool:
    """Assert that in college_3, Student and Course tables are connected via join table (e.g. Enrolled_in)."""
    rings = load_all_rings(rings_dir or _root / "Rings")
    college = next((r for r in rings if r.rid == "college_3"), None)
    if not college:
        print("SKIP: college_3 Ring not found (connectivity test)")
        return True
    entity_to_table = college.entity_to_table
    if "Student" not in entity_to_table or "Course" not in entity_to_table:
        print("FAIL: college_3 missing Student or Course entity")
        return False
    required_tables = {entity_to_table["Student"], entity_to_table["Course"]}
    if not _tables_connected(college, required_tables):
        print("FAIL: Student and Course tables not connected via join graph (expected path through Enrolled_in)")
        return False
    print("OK:   connectivity (Student–Enrolled_in–Course) on college_3")
    return True


# Plan must exist (can_help=true and plan non-empty)
PLAN_EXISTS = [
    "average age of students in three credit courses",
    "top swimmers by 100m time",
]

# Plan must fail (can_help=false or no plan)
PLAN_FAILS = [
    "average age of students in three credit hospitals",
    "largest building across all datasets",
]

# (statement, expected_can_help when API key is set and intent parses correctly)
TEST_CASES = [
    ("average age of students in three credit courses", True),
    ("top swimmers by 100m time", True),
    ("average claim amount", True),
    ("total settlement amount per policy", True),
    ("fastest 100m time per event", True),
    ("average salary of swimmers", False),
    ("largest building in the hospital", False),
    ("students older than insurance policies", False),
    ("what is the capital of the moon", False),
    ("how many events were held", True),
]


def main() -> int:
    rings_dir = sys.argv[1] if len(sys.argv) > 1 else None
    rings, evaluate = create_engine(rings_dir)
    if not rings:
        print("ERROR: No Rings loaded. Check rings_dir.", file=sys.stderr)
        return 1

    failed = 0

    # 1) Connectivity test (no API key needed)
    if not test_connectivity_through_join_tables(rings_dir):
        failed += 1

    # 2) Plan-exists / plan-fails tests (when can_parse)
    has_key = bool(os.environ.get("OPENAI_API_KEY"))
    try:
        import openai  # noqa: F401
        has_openai = True
    except ImportError:
        has_openai = False
    can_parse = has_key and has_openai

    if can_parse:
        for statement in PLAN_EXISTS:
            result = evaluate(statement, verbose=True)
            if not result.get("can_help"):
                failed += 1
                print(f"FAIL: plan must exist for \"{statement}\"; can_help=false, reasons={result.get('reasons', [])}")
            elif not result.get("plan"):
                failed += 1
                print(f"FAIL: plan must exist for \"{statement}\"; plan is empty")
            else:
                # Phase 6: when can_help true, explanation must exist with required fields
                expl = result.get("explanation")
                if not expl:
                    failed += 1
                    print(f"FAIL: \"{statement}\"; can_help=true but explanation missing")
                elif not expl.get("parsed_intent"):
                    failed += 1
                    print(f"FAIL: \"{statement}\"; explanation.parsed_intent is empty")
                elif not expl.get("join_reasoning"):
                    failed += 1
                    print(f"FAIL: \"{statement}\"; explanation.join_reasoning missing")
                elif not expl.get("satyrn_reasoning") or len(expl["satyrn_reasoning"]) == 0:
                    failed += 1
                    print(f"FAIL: \"{statement}\"; explanation.satyrn_reasoning length must be > 0")
                else:
                    print(f"OK:   plan exists for \"{statement}\" (ring={result.get('ring_id')})")

        for statement in PLAN_FAILS:
            result = evaluate(statement, verbose=True)
            if result.get("can_help") and result.get("plan"):
                failed += 1
                print(f"FAIL: plan must fail for \"{statement}\"; got can_help=true with plan")
            else:
                print(f"OK:   plan fails for \"{statement}\" (can_help={result.get('can_help')})")
    else:
        print("SKIP: plan-exists/plan-fails tests (OPENAI_API_KEY or openai missing)")

    # 3) Statement tests
    if not can_parse:
        print("WARNING: OPENAI_API_KEY or openai package missing; intent parsing will fail (parse_error). Expect can_help=false for all.", file=sys.stderr)

    for statement, expected in TEST_CASES:
        result = evaluate(statement, verbose=True)
        got = result["can_help"]
        reasons = result.get("reasons", [])
        reason_str = "; ".join(reasons) if isinstance(reasons, list) else str(reasons)
        if can_parse:
            if got != expected:
                failed += 1
                print(f"FAIL: \"{statement}\" expected can_help={expected}, got {got}; reasons={reasons}")
            elif got:
                expl = result.get("explanation")
                if not expl or not expl.get("parsed_intent") or not expl.get("join_reasoning") or not (expl.get("satyrn_reasoning") and len(expl["satyrn_reasoning"]) > 0):
                    failed += 1
                    print(f"FAIL: \"{statement}\" can_help=true but explanation incomplete: {expl}")
                else:
                    print(f"OK:   \"{statement}\" can_help={got}")
            else:
                print(f"OK:   \"{statement}\" can_help={got}")
        else:
            if got:
                failed += 1
                print(f"FAIL: \"{statement}\" expected can_help=false when cannot parse, got {got}")
            elif "parse" in reason_str.lower() or "openai" in reason_str.lower() or "OPENAI" in reason_str:
                print(f"OK:   \"{statement}\" can_help=false (parse_error reported)")
            else:
                failed += 1
                print(f"FAIL: \"{statement}\" can_help=false but reasons do not mention parse_error: {reason_str[:100]}")

    if failed:
        print(f"\n{failed} test(s) failed.", file=sys.stderr)
        return 1
    print("\nAll tests passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
