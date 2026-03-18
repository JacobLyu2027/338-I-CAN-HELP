#!/usr/bin/env python3
"""
Minimal web UI for the I Can Help Feasibility Engine.

FastAPI server:
  GET /  → HTML page (statement/passage input, mode toggle, verbose, output panel)
  POST /analyze → JSON { statement, verbose } → single statement
  POST /analyze_passage → JSON { passage, verbose } → extract facts, evaluate each; I can help only when we can

Run:
  pip install fastapi uvicorn
  uvicorn ui_server:app --host 127.0.0.1 --port 8000
Then open http://localhost:8000
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Project root and .env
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

from typing import Any

from fastapi import FastAPI, Body
from fastapi.responses import HTMLResponse, JSONResponse

from can_help import create_engine, evaluate_passage, evaluate_statement

# Load rings once at startup
_rings, _evaluate = create_engine()

app = FastAPI(title="I Can Help Feasibility Engine", version="1.0")


# Clear results UI: transcript mode shows "I can help with" list; statement mode shows yes/no + reason.
HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>I Can Help</title>
  <style>
    * { box-sizing: border-box; }
    body { font-family: system-ui, sans-serif; max-width: 720px; margin: 2rem auto; padding: 0 1rem; }
    h1 { font-size: 1.5rem; margin-bottom: 1rem; }
    label { display: block; margin-top: 0.75rem; font-weight: 500; }
    textarea { width: 100%; min-height: 220px; padding: 0.5rem; margin-top: 0.25rem; resize: vertical; }
    .mode { margin-bottom: 0.5rem; }
    .mode input { margin-right: 0.5rem; }
    button { margin-top: 1rem; padding: 0.5rem 1rem; background: #2563eb; color: white; border: none; border-radius: 6px; cursor: pointer; }
    button:hover { background: #1d4ed8; }
    .output { margin-top: 1.5rem; padding: 1.25rem; border-radius: 8px; display: none; }
    .output.success { border: 1px solid #22c55e; background: #f0fdf4; }
    .output.failure { border: 1px solid #e5e7eb; background: #f9fafb; }
    .output.error { border: 1px solid #ef4444; background: #fef2f2; }
    .results-title { font-weight: 600; font-size: 1.1rem; margin-bottom: 0.75rem; color: #166534; }
    .results-title.none { color: #6b7280; }
    .results-list { list-style: none; padding: 0; margin: 0; }
    .results-list li { padding: 0.6rem 0.75rem; margin-bottom: 0.5rem; background: #fff; border-radius: 6px; border-left: 4px solid #22c55e; box-shadow: 0 1px 2px rgba(0,0,0,0.05); }
    .statement-result { padding: 0.75rem; background: #fff; border-radius: 6px; border-left: 4px solid #22c55e; }
    .statement-result.no { border-left-color: #e5e7eb; }
    .statement-result .verdict { font-weight: 600; margin-bottom: 0.35rem; }
    .statement-result .verdict.yes { color: #166534; }
    .statement-result .verdict.no { color: #6b7280; }
    .statement-result .reason { font-size: 0.9rem; color: #4b5563; margin-top: 0.25rem; }
    .raw-json { margin-top: 1rem; padding: 0.75rem; background: #1f2937; color: #e5e7eb; border-radius: 6px; white-space: pre-wrap; font-size: 0.8rem; max-height: 200px; overflow: auto; }
    .summary-line { font-size: 0.9rem; color: #4b5563; margin-bottom: 0.5rem; }
    .cannot-help-section { margin-top: 1rem; }
    .cannot-help-section h4 { font-size: 0.95rem; color: #6b7280; margin-bottom: 0.5rem; }
    .cannot-help-section ul { list-style: none; padding: 0; margin: 0; }
    .cannot-help-section li { padding: 0.4rem 0.5rem; margin-bottom: 0.25rem; background: #fff; border-radius: 4px; border-left: 4px solid #e5e7eb; font-size: 0.9rem; }
  </style>
</head>
<body>
  <h1>I Can Help — Feasibility Engine</h1>
  <form id="form">
    <div class="mode">
      <label><input type="radio" name="mode" value="statement" checked> Single statement</label>
      <label><input type="radio" name="mode" value="passage"> Meeting transcript (extract facts, show which I can help with)</label>
    </div>
    <label for="statement">Input</label>
    <textarea id="statement" name="statement" placeholder="Statement: e.g. average age of students in three credit courses. Meeting transcript: paste a paragraph with several claims to check."></textarea>
    <label><input type="checkbox" id="verbose" name="verbose"> Verbose / show raw JSON</label>
    <button type="submit">Analyze</button>
  </form>
  <div id="output" class="output"></div>
  <script>
    function renderPassageResults(data) {
      var summary = data && data.summary;
      var canHelpWith = summary && summary.i_can_help_with ? summary.i_can_help_with : [];
      var total = summary ? summary.total : 0;
      var canHelpCount = summary ? summary.can_help_count : 0;
      var facts = data && data.facts ? data.facts : [];
      var cannotHelp = facts.filter(function(f) { return f && !f.can_help; }).map(function(f) { return f.fact; });

      var html = '';
      if (data.error) {
        html += '<p class="summary-line">' + escapeHtml(data.error) + '</p>';
      } else {
        html += '<p class="summary-line">Found ' + total + ' statement(s). I can help with ' + canHelpCount + ' of them.</p>';
        html += '<div class="results-title' + (canHelpWith.length === 0 ? ' none' : '') + '">I can help with:</div>';
        if (canHelpWith.length === 0) {
          html += '<p class="summary-line" style="margin-top:0.25rem">None of the extracted statements can be answered with the current data.</p>';
        } else {
          html += '<ul class="results-list">';
          for (var i = 0; i < canHelpWith.length; i++) {
            html += '<li>' + escapeHtml(canHelpWith[i]) + '</li>';
          }
          html += '</ul>';
        }
        if (cannotHelp.length > 0) {
          html += '<div class="cannot-help-section"><h4>Cannot help with (' + cannotHelp.length + '):</h4><ul>';
          for (var j = 0; j < cannotHelp.length; j++) {
            html += '<li>' + escapeHtml(cannotHelp[j]) + '</li>';
          }
          html += '</ul></div>';
        }
      }
      return html;
    }
    function renderStatementResult(data) {
      var canHelp = data && data.can_help;
      var verdict = canHelp ? 'Yes, I can help' : "No, I can't help with this";
      var reasons = data && data.reasons && data.reasons.length ? data.reasons : (canHelp ? [] : ['No plan could be built for this statement.']);
      var reasonText = reasons.length ? reasons[0] : '';
      var html = '<div class="statement-result ' + (canHelp ? '' : 'no') + '">';
      html += '<div class="verdict ' + (canHelp ? 'yes' : 'no') + '">' + escapeHtml(verdict) + '</div>';
      if (reasonText) html += '<div class="reason">' + escapeHtml(reasonText) + '</div>';
      html += '</div>';
      return html;
    }
    function escapeHtml(s) {
      if (s == null) return '';
      var div = document.createElement('div');
      div.textContent = s;
      return div.innerHTML;
    }
    document.getElementById("form").addEventListener("submit", function(e) {
      e.preventDefault();
      var text = document.getElementById("statement").value.trim();
      var verbose = document.getElementById("verbose").checked;
      var isPassage = document.querySelector('input[name="mode"]:checked').value === "passage";
      var outEl = document.getElementById("output");
      outEl.style.display = "block";
      outEl.innerHTML = isPassage ? "Extracting facts and analyzing…" : "Analyzing…";
      outEl.className = "output";
      var url = isPassage ? "/analyze_passage" : "/analyze";
      var body = isPassage ? { passage: text, verbose: verbose } : { statement: text, verbose: verbose };
      fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      }).then(function(res) {
        return res.json().then(function(data) {
          var ok = false;
          if (isPassage) {
            ok = data && !data.error && data.summary && data.summary.can_help_count > 0;
            outEl.innerHTML = renderPassageResults(data);
          } else {
            ok = data && data.can_help;
            outEl.innerHTML = renderStatementResult(data);
          }
          if (data && data.error && res.status >= 400) {
            outEl.className = "output error";
          } else {
            outEl.className = "output " + (ok ? "success" : "failure");
          }
          if (verbose) {
            var raw = document.createElement("pre");
            raw.className = "raw-json";
            raw.textContent = JSON.stringify(data, null, 2);
            outEl.appendChild(raw);
          }
        });
      }).catch(function(err) {
        outEl.innerHTML = "Error: " + escapeHtml(err.message);
        outEl.className = "output error";
      });
    });
  </script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    """Render the main page with statement textbox, verbose checkbox, submit, output panel."""
    return HTMLResponse(
        HTML_PAGE,
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@app.post("/analyze")
def analyze(body: dict[str, Any] = Body(default={"statement": "", "verbose": False})) -> JSONResponse:
    """Accept JSON { statement, verbose }, run can_help pipeline, return JSON."""
    statement = (body.get("statement") or "").strip()
    verbose = bool(body.get("verbose"))
    print("[analyze] POST /analyze received, statement=%r" % (statement[:50] + "..." if len(statement) > 50 else statement))
    if not statement:
        print("[analyze] returning 400 Missing statement")
        return JSONResponse(
            {"can_help": False, "reasons": ["Missing statement"], "plan": None, "intent": None},
            status_code=400,
        )
    try:
        result = evaluate_statement(statement, _rings, top_k=3, verbose=verbose)
    except Exception as e:
        print("[analyze] evaluate_statement failed: %s" % e)
        raise
    out = {
        "can_help": result["can_help"],
        "ring_id": result.get("ring_id"),
        "intent": result.get("intent"),
        "plan": result.get("plan"),
        "reasons": result.get("reasons", []),
    }
    if verbose and result.get("detailed_reasons"):
        out["detailed_reasons"] = result["detailed_reasons"]
    if result.get("explanation"):
        out["explanation"] = result["explanation"]
    print("[analyze] returning can_help=%s ring_id=%s" % (result["can_help"], result.get("ring_id")))
    return JSONResponse(out)


@app.post("/analyze_passage")
def analyze_passage(body: dict[str, Any] = Body(default={"passage": "", "verbose": False})) -> JSONResponse:
    """Accept JSON { passage, verbose }; extract facts, evaluate each; return I can help only for facts we can actually help with."""
    passage = (body.get("passage") or "").strip()
    verbose = bool(body.get("verbose"))
    print("[analyze_passage] POST /analyze_passage received, len(passage)=%d" % len(passage))
    if not passage:
        return JSONResponse(
            {"error": "Missing passage", "facts": [], "summary": {"total": 0, "can_help_count": 0, "i_can_help_with": []}},
            status_code=400,
        )
    try:
        result = evaluate_passage(passage, _rings, top_k=3, verbose=verbose)
    except Exception as e:
        print("[analyze_passage] evaluate_passage failed: %s" % e)
        raise
    out = {
        "facts": result["facts"],
        "summary": result["summary"],
        "i_can_help_with": result["summary"]["i_can_help_with"],
    }
    if result.get("extract_error"):
        out["error"] = result["extract_error"]
    print("[analyze_passage] returning total=%d can_help_count=%d" % (
        result["summary"]["total"], result["summary"]["can_help_count"]))
    return JSONResponse(out)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
