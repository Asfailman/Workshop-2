---
name: code-review
description: >-
  Review changes since a fixed point (commit, branch, tag, or merge-base) along
  two axes: Standards (documented coding standards plus code smells) and Spec
  (alignment with the originating spec or plan). Runs both reviews in parallel
  sub-agents and reports them side by side. Adapted from mattpocock/skills.
---

# Two-Axis Code Review

Review the diff between `HEAD` (or working tree) and a fixed point along two separate axes:

- **Standards**: Does the code conform to documented repo standards and avoid code smells?
- **Spec**: Does the code faithfully implement the originating spec/plan without missing requirements or scope creep?

Run both axes in **parallel `research` sub-agents** (`invoke_subagent`) so neither axis biases the other.

## Process

### 1. Pin the fixed point
Capture the comparison baseline (`git diff <fixed-point>...HEAD` and `git log <fixed-point>..HEAD --oneline`, or `git diff` if reviewing uncommitted changes). Verify the ref resolves (`git rev-parse <fixed-point>`) and the diff is non-empty first.

### 2. Identify the spec source
Look for the originating spec in this order:
1. A path or issue/artifact link provided by the user.
2. A matching spec file under `docs/specs/`, `docs/`, or an approved plan artifact.
3. Commit/branch references if applicable.

If no spec exists, skip the Spec sub-agent and note `"no spec available"` in the final report.

### 3. Identify standards sources & smell baseline
Check for repo style docs (`README.md`, `CONTRIBUTING.md`, `CODING_STANDARDS.md`, `.editorconfig`, linters) and combine with Fowler's smell baseline (treat smells as judgement calls; documented repo standards always override):

- **Mysterious Name** → rename to reveal intent
- **Duplicated Code** → extract shared helper
- **Feature Envy** → move logic onto the data it uses
- **Data Clumps** → group recurring parameter tuples into a type
- **Primitive Obsession** → promote domain concepts from raw strings/ints
- **Repeated Switches** → replace with a lookup map or polymorphism
- **Shotgun Surgery** → gather coupled edits into one module
- **Divergent Change** → split files changed for unrelated reasons
- **Speculative Generality** → delete unused hooks/parameters
- **Message Chains** → expose a focused method instead of deep chains
- **Middle Man** → remove pure pass-through wrappers
- **Refused Bequest** → prefer composition over partial inheritance

### 4. Spawn both sub-agents in parallel
Launch two `research` subagents via `invoke_subagent`:
- **Standards sub-agent**: Give the diff command/summary, repo standards files, and the smell baseline above. Ask for findings under 400 words distinguishing documented rule breaches from smell judgement calls.
- **Spec sub-agent**: Give the diff command and spec text/path. Ask for (a) missing/partial requirements, (b) unrequested scope creep, and (c) incorrect behavior vs spec, under 400 words.

### 5. Aggregate
Present findings under `## Standards` and `## Spec` headings without merging or reranking across axes. End with finding counts and the main issue within each axis.
