---
name: implement
description: Implement a feature or fix from a written spec, plan, or set of tickets using TDD and structured review. Adapted from mattpocock/skills.
---

# Implement Spec / Plan

Execute an approved spec or plan systematically.

1. Confirm the spec/plan file path or ticket details before starting; clarify any ambiguity first.
2. Read `../tdd/SKILL.md` and follow vertical red-green slices at pre-agreed seams where automated tests apply.
3. Run fast checks after each meaningful change (targeted Python tests/scripts, Node verification scripts, syntax/lint checks) and run the full relevant suite at completion (for Android Kotlin/Gradle changes without a CLI Gradle wrapper, state clearly which checks ran vs what needs Android Studio build verification).
4. Once implementation passes, read `../code-review/SKILL.md` to review your changes along **Standards** and **Spec** axes.
5. Only commit or push git changes if the user asks.
