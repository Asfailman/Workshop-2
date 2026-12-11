# Module 1 Backend (`module_1_back_end/`)

FastAPI microservice for **Conversational AI, Speech-to-Text, Indoor Routing, and Destination Recommendations** for the FTMK Campus Guidance Bot.

## Status
- **Backend API & Services:** Implemented (`FastAPI` + `Ollama` + `Whisper STT` + `Dijkstra Routing` + `RecommendationEngine`)
- **Knowledge Base:** Populated (`locations.json`, `campus_map.json`, `campus_coordinates.json`, `map_geometry.json`)
- **API Contract:** Documented in [`docs/api_contract.md`](docs/api_contract.md)
- **Robot Integration:** Documented in [`../docs/ROBOT_INTEGRATION_GUIDE.md`](../docs/ROBOT_INTEGRATION_GUIDE.md)

---

## How to Run

### Prerequisites
1. Install Python dependencies from the repository root (`Workshop-2/`):
   ```powershell
   pip install -r requirements.txt
   ```
2. Download the Whisper base model (`models/ggml-base.bin`):
   ```powershell
   python scripts/setup/download_models.py
   ```
3. Ensure **Ollama** is running with `llama3.2:3b` (`ollama pull llama3.2:3b`).

### Start the Server
- **Option 1 (Recommended — from repository root `Workshop-2/`):**
  ```powershell
  python scripts/run_backend.py
  ```
- **Option 2 (From inside `module_1_back_end/`):**
  ```powershell
  cd module_1_back_end
  python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
  ```
- **Option 3 (Windows batch launcher):**
  Run [`../scripts/run_backend.bat`](../scripts/run_backend.bat) or [`../scripts/run_all.bat`](../scripts/run_all.bat).

Interactive API docs: `http://127.0.0.1:8000/docs`

---

## Directory Structure

```text
module_1_back_end/
├── backend/
│   ├── main.py                        # FastAPI entrypoint, CORS, startup model warm-up
│   ├── core/
│   │   └── config.py                  # Robot host/port config (ROBOT_IP, ROBOT_PORT)
│   ├── api/v1/
│   │   ├── router.py                  # Registers /health, /route, /assistant, /destinations, /recommend
│   │   ├── health.py                  # GET /api/v1/health
│   │   ├── assistant.py               # /query, /chat/voice, /stt, /reset
│   │   ├── destinations.py            # GET /api/v1/destinations/ and /{destination_id}
│   │   ├── route.py                   # POST /api/v1/route/
│   │   └── recommend.py               # POST / GET /api/v1/recommend/
│   ├── schemas/
│   │   ├── assistant.py               # AssistantQueryRequest/Response, STTResponse, Reset
│   │   └── recommendation.py          # RecommendRequest/Response
│   ├── services/
│   │   ├── assistant_service.py       # Integrates NLPModule, CampusNLP, RoutingService, Recommendations
│   │   ├── destination_service.py     # Knowledge base lookup & search
│   │   ├── routing_service.py         # Dijkstra indoor routing & step instructions
│   │   └── stt_service.py             # Whisper.cpp + faster-whisper CUDA STT pipeline
│   └── knowledge_base/
│       ├── loader.py                  # Loads JSON datasets
│       ├── repository.py              # Location search & retrieval
│       └── data/
│           ├── locations.json         # Campus rooms, labs, blocks, aliases
│           ├── campus_map.json        # Topological graph nodes & edges
│           ├── campus_coordinates.json# Coordinate metadata
│           └── map_geometry.json      # Canonical 3D map geometry shared with ftmk_map.html
├── docs/
│   ├── api_contract.md                # Full REST API request/response contract
│   └── Change_Logs.txt                # Version history
├── readme.md
└── requirements.txt                   # Inherits root ../requirements.txt
```

---

## Active API Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/health` | Health status check (`{"status": "ok"}`) |
| `POST` | `/api/v1/assistant/query` | Text query → AI reply, intent, `handoff`, and `route_info` |
| `POST` | `/api/v1/assistant/chat/voice` | Voice audio upload → Whisper STT + optional guidance/route |
| `POST` | `/api/v1/assistant/stt` | Standalone Speech-to-Text transcription |
| `POST` | `/api/v1/assistant/reset` | Reset conversation context for a `session_id` |
| `GET` | `/api/v1/destinations/` | Search or list destinations (`?query=...`) |
| `GET` | `/api/v1/destinations/{destination_id}` | Get specific destination details by ID |
| `POST` | `/api/v1/route/` | Calculate shortest indoor route (`start_id`, `destination_id`) |
| `POST` / `GET` | `/api/v1/recommend/` | Ranked destination recommendations |

See [`../README.md`](../README.md) for full project setup and [`../docs/ROBOT_INTEGRATION_GUIDE.md`](../docs/ROBOT_INTEGRATION_GUIDE.md) for humanoid robot integration.
