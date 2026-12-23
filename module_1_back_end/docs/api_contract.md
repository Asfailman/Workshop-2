# Module 1 & Robot Integration API Contract

Base prefix: `/api/v1` (Interactive Swagger UI available at `http://127.0.0.1:8000/docs`).

---

## Endpoint Summary

| Method | Path | Purpose | Source |
|---|---|---|---|
| `GET` | `/api/v1/health` | Service health check | [`health.py`](../backend/api/v1/health.py) |
| `POST` | `/api/v1/assistant/query` | Text query → intent, reply, `handoff`, `route_info` | [`assistant.py`](../backend/api/v1/assistant.py) |
| `POST` | `/api/v1/assistant/chat/voice` | Multipart audio → Whisper STT + optional query | [`assistant.py`](../backend/api/v1/assistant.py) |
| `POST` | `/api/v1/assistant/stt` | Standalone audio-to-text transcription | [`assistant.py`](../backend/api/v1/assistant.py) |
| `POST` | `/api/v1/assistant/reset` | Clear session memory | [`assistant.py`](../backend/api/v1/assistant.py) |
| `GET` | `/api/v1/destinations/` | List/search campus locations (`?query=`) | [`destinations.py`](../backend/api/v1/destinations.py) |
| `GET` | `/api/v1/destinations/{destination_id}` | Fetch single destination | [`destinations.py`](../backend/api/v1/destinations.py) |
| `POST` | `/api/v1/route/` | Shortest indoor route & steps | [`route.py`](../backend/api/v1/route.py) |
| `POST` / `GET` | `/api/v1/recommend/` | Destination recommendations | [`recommend.py`](../backend/api/v1/recommend.py) |

---

## 1. `POST /api/v1/assistant/query`

### Request (`AssistantQueryRequest`)
```json
{
  "session_id": "android_session",
  "message": "Bring me to AI Lab 1",
  "current_location_id": "MAIN_ENTRANCE"
}
```

### Response (`AssistantQueryResponse`)
```json
{
  "reply": "Walking Directions to AI Lab 1...",
  "intent": "GUIDANCE_REQUEST",
  "destination_id": "B_B_L2_AI_LAB_1",
  "confidence": 1.0,
  "entities": {
    "destination": "AI Lab 1",
    "category": "lab",
    "building": "Block B"
  },
  "handoff": {
    "type": "NAVIGATION",
    "start_id": "MAIN_ENTRANCE",
    "destination_id": "B_B_L2_AI_LAB_1",
    "destination_name": "AI Lab 1",
    "route": {
      "status": "success",
      "start": "Main Entrance / Lobi Utama",
      "destination": "AI Lab 1",
      "total_distance": 45,
      "estimated_minutes": 1,
      "path_ids": ["MAIN_ENTRANCE", "..."],
      "instructions": ["..."],
      "steps": [
        {
          "step_number": 1,
          "node_id": "...",
          "type": "START",
          "title": "...",
          "instruction": "...",
          "building": "Block A",
          "floor": 1,
          "distance_meters": 5,
          "landmark": "...",
          "image": "....jpg"
        }
      ]
    }
  },
  "route_info": { "...same as handoff.route..." },
  "recommendations": null,
  "session_id": "android_session",
  "error": null,
  "transcribed_text": null,
  "raw_transcript": null,
  "stt_duration_ms": null,
  "stt_engine": null
}
```

> **Robot Integration Note:** When `intent == "GUIDANCE_REQUEST"` and `handoff.type == "NAVIGATION"`, `handoff` and `route_info` contain the full waypoint path (`path_ids`, `steps`, `total_distance`). See [`../../docs/ROBOT_INTEGRATION_GUIDE.md`](../../docs/ROBOT_INTEGRATION_GUIDE.md).

---

## 2. `POST /api/v1/assistant/chat/voice` (Multipart Form)

- `file`: Audio recording (`WAV`, `MP3`, `M4A`, etc.)
- `session_id`: string (default `"default"`)
- `current_location_id`: string (default `""`)
- `language`: `"auto"` | `"en"` | `"ms"` (default `"auto"`)
- `transcribe_only`: boolean (default `false`; when `true`, returns `intent: "STT_TRANSCRIPTION"` and `transcribed_text` so the client can chain into `/query`)
- `is_preview`: boolean (default `false`)

Returns `AssistantQueryResponse` populated with `transcribed_text`, `raw_transcript`, `stt_duration_ms`, and `stt_engine`.

---

## 3. `POST /api/v1/assistant/stt` (Multipart Form)

- `file`: Audio recording
- `language`: `"en"` | `"ms"` (default `"en"`)

Returns `STTResponse`:
```json
{
  "text": "bring me to ai lab 1",
  "engine": "whisper.cpp",
  "duration_ms": 420.5,
  "language": "en"
}
```

---

## 4. `POST /api/v1/assistant/reset`

```json
{
  "session_id": "android_session"
}
```

---

## 5. `POST /api/v1/route/`

### Request
```json
{
  "start_id": "MAIN_ENTRANCE",
  "destination_id": "B_B_L2_AI_LAB_1"
}
```

Returns `status`, `start`, `destination`, `total_distance`, `estimated_minutes`, `path_ids`, `instructions`, and `steps`.

---

## 6. `POST /api/v1/recommend/` & `GET /api/v1/recommend/`

Accepts `query`, `category`, `destination`, and `building` (JSON body for `POST`, query parameters for `GET`) and returns `recommendations`, `top_match`, `total_found`, and `query_info`.
