# AI Guidance Bot (Workshop 2)

## Overview
An intelligent conversational guidance and campus navigation system for **FTMK / FAIX, Universiti Teknikal Malaysia Melaka (UTeM)** combining:
- **Android Mobile Client** (`app/`): Kotlin, MVVM, OkHttp, Material Design, 3D WebView Map (`ftmk_map.html`), dual flavors (`user` chest tablet & `admin` operator phone).
- **FastAPI Backend** (`module_1_back_end/`): FastAPI, Uvicorn, Pydantic, Whisper STT, Dijkstra routing, patrol loop, and obstacle-avoidance endpoints.
- **AI / NLP Module** (`AI/`): `NLPModule` (Ollama `llama3.2:3b`), `CampusNLP` (STT phonetic repair + entity extraction), `RecommendationEngine`.
- **Robot & Simulation** (`scripts/`, `docs/`, `tests/`): `mock_daman_bridge.py` (2D simulator + 270° LiDAR on `:8088`), `pytest` / `unittest`, and Node.js map-parity tests.

## GSD Workflow
- Run `/gsd-map-codebase --fast` to generate `.planning/codebase/` docs with minimal token usage.
- Run `/gsd-quick` for small fixes or `/gsd-discuss-phase` -> `/gsd-plan-phase` -> `/gsd-execute-phase` for larger features.
