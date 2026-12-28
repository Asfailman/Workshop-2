---
name: diagnosing-bugs
description: Diagnosis loop for hard bugs and performance regressions. Use when the user says "diagnose" or "debug this", or reports something broken, throwing, failing, or slow. Adapted from mattpocock/skills.
---

# Diagnosing Bugs

A disciplined loop for hard bugs. Skip phases only when explicitly justified.

When exploring the codebase, check `GLOSSARY.md` or `docs/adr/` if they exist.

## Redact secrets
Before displaying commands, outputs, or captured payloads, replace tokens/passwords/API keys with `<REDACTED>`.

## Phase 1: Build a feedback loop
Spend disproportionate effort building a **tight, deterministic, fast** pass/fail signal that goes red on *this exact bug*:
1. Failing unit/integration test at the bug's seam (e.g., `pytest`, Python check, Node harness).
2. `curl` / HTTP reproduction script against the local FastAPI server.
3. Minimal CLI/script invocation with fixed inputs.
4. Captured trace/payload replay.
5. Human-in-the-loop script using [scripts/hitl-loop.template.sh](scripts/hitl-loop.template.sh) only if human UI interaction is mandatory.

No red-capable command -> do not jump to Phase 2 guessing. If blocked from reproducing, state what you tried and ask the user for missing logs/env access.

## Phase 2: Reproduce + minimise
Run the loop, confirm it catches the exact symptom reported, then cut non-essential inputs/steps until every remaining piece is load-bearing.

## Phase 3: Hypothesise
Generate **3–5 ranked falsifiable hypotheses** (`"If <X> is the cause, then <Y> will happen"`), and briefly share the ranked list with the user if helpful before probing.

## Phase 4: Instrument
Test one variable at a time (targeted assertions/breakpoints or prefixed logs `[DEBUG-xxxx]` so cleanup is a single grep). For performance regressions, measure timings/profiles before editing.

## Phase 5: Fix + regression test
Write/add the minimal regression test at the right seam -> verify it fails -> apply the fix -> verify it passes -> re-run the Phase 1 full repro.

## Phase 6: Cleanup
Before finishing:
- Re-run the Phase 1 loop (must pass) and regression tests.
- Remove every `[DEBUG-...]` log and throwaway debug harness.
- Summarize the verified root cause concisely.
