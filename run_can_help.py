#!/usr/bin/env python3
"""
CLI script for the I Can Help Feasibility Engine.

Usage:
  python run_can_help.py "What is the average claim amount?"
  python run_can_help.py "Who are the top swimmers by 100m time?" --verbose
  python run_can_help.py <statement> [rings_dir] [--verbose]

Passage mode (extract facts, then evaluate each; I can help only when we actually can):
  python run_can_help.py --passage "Your paragraph with several claims..."
  python run_can_help.py -p "..." [rings_dir] [--verbose]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# Project root (directory containing this script)
_root = Path(__file__).resolve().parent
_env_file = _root / ".env"

# Load .env so OPENAI_API_KEY is available before any engine imports
try:
    from dotenv import load_dotenv
    load_dotenv(_env_file)
except ImportError:
    pass
if not os.environ.get("OPENAI_API_KEY") and _env_file.exists():
    for line in _env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, val = line.partition("=")
            if key.strip() == "OPENAI_API_KEY" and val.strip():
                os.environ["OPENAI_API_KEY"] = val.strip()
                break

# Ensure package root is on path
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from can_help import create_engine, evaluate_passage, evaluate_statement


def main() -> None:
    parser = argparse.ArgumentParser(description="I Can Help Feasibility Engine CLI")
    parser.add_argument("statement", nargs="?", help="Natural-language statement to evaluate (or passage if --passage)")
    parser.add_argument("rings_dir", nargs="?", default=None, help="Path to Rings folder (optional)")
    parser.add_argument("-v", "--verbose", action="store_true", help="Print per-ring failure reasons")
    parser.add_argument("-p", "--passage", action="store_true", help="Input is a passage: extract facts and evaluate each; say I can help only for facts we can actually help with")
    args = parser.parse_args()

    if not args.statement:
        parser.print_usage()
        print('Example: python run_can_help.py "What is the average claim amount?"')
        print('Passage:  python run_can_help.py --passage "Your paragraph here..."')
        sys.exit(1)

    text = args.statement.strip()
    rings_dir = args.rings_dir
    verbose = args.verbose
    is_passage = args.passage

    rings, evaluate = create_engine(rings_dir)
    print(f"Loaded {len(rings)} Ring(s): {[r.rid for r in rings]}", file=sys.stderr)

    if is_passage:
        print(f"Passage mode: extracting facts from text ({len(text)} chars)", file=sys.stderr)
        result = evaluate_passage(text, rings, verbose=verbose)
        if result.get("extract_error"):
            print(json.dumps({"error": result["extract_error"], "facts": [], "summary": result["summary"]}, indent=2))
            sys.exit(1)
        summary = result["summary"]
        print(f"Extracted {summary['total']} fact(s); can help with {summary['can_help_count']}", file=sys.stderr)
        out = {
            "facts": result["facts"],
            "summary": result["summary"],
            "i_can_help_with": result["summary"]["i_can_help_with"],
        }
        print(json.dumps(out, indent=2))
        return

    print(f"Statement: {text}", file=sys.stderr)
    result = evaluate(text, verbose=verbose)

    if verbose and result.get("detailed_reasons"):
        print("\nPer-ring details:", file=sys.stderr)
        for d in result["detailed_reasons"]:
            print(f"  {d.get('ring_id', '?')}:", file=sys.stderr)
            if d.get("parse_error"):
                print(f"    parse_error: {d['parse_error']}", file=sys.stderr)
            if d.get("resolve_error"):
                print(f"    resolve_error: {d['resolve_error']}", file=sys.stderr)
            if d.get("ring_reason"):
                print(f"    ring_reason: {d['ring_reason']}", file=sys.stderr)
            if d.get("planner_reason"):
                print(f"    planner_reason: {d['planner_reason']}", file=sys.stderr)
            if d.get("satyrn_reason"):
                print(f"    satyrn_reason: {d['satyrn_reason']}", file=sys.stderr)

    # Output JSON: can_help, ring_id, intent, plan (when true), reasons (when false), explanation (Phase 6)
    out = {
        "can_help": result["can_help"],
        "ring_id": result["ring_id"],
        "intent": result.get("intent"),
        "plan": result.get("plan"),
        "reasons": result.get("reasons", []),
    }
    if result.get("explanation"):
        out["explanation"] = result["explanation"]
    if verbose and result.get("detailed_reasons"):
        out["detailed_reasons"] = result["detailed_reasons"]
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
