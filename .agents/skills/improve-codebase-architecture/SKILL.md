---
name: improve-codebase-architecture
description: Scan a codebase for deepening opportunities, present them as a visual HTML report, then refine whichever candidate the user picks. Adapted from mattpocock/skills for Antigravity.
---

# Improve Codebase Architecture

Surface architectural friction and propose **deepening opportunities**: refactors that turn shallow modules into deep ones. The aim is testability and AI-navigability.

Use these exact architecture terms consistently: **module**, **interface**, **depth**, **seam**, **adapter**, **leverage**, and **locality** (apply the **deletion test**: would deleting a wrapper concentrate complexity or merely scatter it?, "the interface is the test surface", "one adapter = hypothetical seam, two = real"). Also read `GLOSSARY.md` and `docs/adr/` if they exist in the repository.

## Process

### 1. Explore

**Scope before you scan: YAGNI.** Put extra weight on parts of the codebase that recently changed:

- If the user named a direction (a module, subsystem, or pain point), start there.
- Otherwise, inspect recent commits (`git log --oneline -n 20`) to find hot spots.

Launch a `research` subagent via `invoke_subagent` with a fresh context window to inspect where friction exists:

- Where does understanding one concept require bouncing between many small modules?
- Where are modules **shallow**, with an interface nearly as complex as the implementation?
- Where were tiny helpers extracted just for mocking while real bugs hide in the call wiring (low **locality**)?
- Where do tightly coupled modules leak across their seams?
- Which parts are untested or hard to test through their current interface?

### 2. Present candidates as an HTML report

Write a self-contained HTML report to `%TEMP%` (or `/tmp` on Unix) at `<tmpdir>/architecture-review-<timestamp>.html` so nothing temporary lands in the repository, and share the clickable `file://` path with the user.

Use Tailwind via CDN and Mermaid diagrams or clean SVG/HTML layouts (see [HTML-REPORT.md](HTML-REPORT.md)). Each candidate card should show:

- **Files**: involved files/modules
- **Problem**: why the current structure causes friction
- **Solution**: plain-English deepening change
- **Benefits**: improvements to locality, leverage, and tests
- **Before / After diagram**: visual side-by-side comparison
- **Recommendation strength**: `Strong`, `Worth exploring`, or `Speculative`

End with a **Top recommendation** section. Do not propose final interfaces yet; ask the user: *"Which of these would you like to explore?"*

### 3. Design & refinement loop

Once the user picks a candidate, recommend or walk through design trade-offs (similar to Antigravity's `/grill-me`): constraints, dependencies, deepened module interface, seam placement, and regression tests. Update `GLOSSARY.md` or record an ADR under `docs/adr/` if durable decisions are agreed.
