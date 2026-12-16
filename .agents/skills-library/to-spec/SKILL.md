---
name: to-spec
description: >-
  Turn the current conversation into a formal specification saved under docs/specs/
  without interviewing the user—just synthesize agreed decisions and seams.
  Adapted from mattpocock/skills.
---

# Conversation to Spec

Synthesize the current conversation and codebase state into a written specification. Do **not** run an interview here (use `/grill-me` before this if decisions are still open).

## Process
1. Inspect the relevant repository modules (`app/`, `module_1_back_end/`, `AI/`, etc.) and read `GLOSSARY.md` / `docs/adr/` if present.
2. Identify the fewest, highest-level **seams** for testing the feature, and confirm those seams with the user.
3. Write the specification to `docs/specs/<feature-slug>.md` (or publish to an issue tracker if configured) using the template below:

```markdown
## Problem Statement
The user-facing problem in clear terms.

## Solution
The user-facing solution.

## User Stories
1. As a <role>, I want <capability>, so that <benefit>.

## Implementation Decisions
- Modules and interfaces to add or change
- API contracts / schemas / architectural decisions
(Prefer interface shapes and behavior over brittle file line numbers.)

## Testing Decisions
- Seams under test (external behavior over implementation details)
- Verification approach and prior test patterns

## Out of Scope
Explicit non-goals.
```
