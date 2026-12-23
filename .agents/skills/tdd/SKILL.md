---
name: tdd
description: Test-driven development. Use when building features or fixing bugs test-first, writing vertical red-green-refactor slices, or designing integration tests. Adapted from mattpocock/skills.
---

# Test-Driven Development

TDD is the red → green vertical-slice loop. Consult [tests.md](tests.md) for test examples and [mocking.md](mocking.md) for boundary mocking rules.

## Core Concepts
- **Seam**: The public boundary where behavior is observed without coupling to private internals (e.g., FastAPI endpoint/service contract, `CampusNLP` public methods, `ftmk_map.html` navigation entrypoints).
- **Deep module interface**: Tests belong at stable, high-leverage public seams rather than brittle internal helper functions.
- Agree on the seams under test before writing a suite of tests.

## Anti-Patterns to Avoid
- **Implementation-coupled tests**: Mocking internal collaborators or testing private methods that break on safe refactors.
- **Tautological tests**: Recomputing expected outputs using the same logic as the code under test.
- **Horizontal slicing**: Writing all tests up front for imagined internals before any slice runs. Work in **vertical slices**: one failing test → minimal passing implementation → next slice.

## Loop Rules
1. **Red before green**: Watch the new test fail first (asserting an independent expected outcome).
2. **One slice at a time**: One seam, one test, minimal implementation.
3. **Clean up & review afterward**: Structural cleanup happens once tests are green (see `../code-review/SKILL.md`).
