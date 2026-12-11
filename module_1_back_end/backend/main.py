import asyncio
import sys
from pathlib import Path

# Ensure module_1_back_end and repository root are in sys.path
BASE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BASE_DIR.parent

for p in [str(BASE_DIR), str(REPO_ROOT)]:
    if p not in sys.path:
        sys.path.insert(0, p)

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from backend.api.v1.router import api_router
from backend.services.assistant_service import assistant_service
from backend.services.stt_service import stt_service

app = FastAPI(title="Module 1 Backend", version="0.0.0")


def _warm_up_ollama():
    """Pre-load the Ollama model into memory in the background to eliminate first-chat cold-start delay."""
    try:
        nlp = assistant_service.get_or_create_session("__warmup__")
        nlp.client.chat(
            model=nlp.model,
            messages=[{"role": "user", "content": "hi"}],
            options={"num_predict": 1, "num_ctx": 2048},
            keep_alive="30m",
        )
        assistant_service.reset_session("__warmup__")
        print(f"[Startup] Ollama model '{nlp.model}' warmed up and kept alive!")
    except Exception as e:
        print(f"[Startup] Note on Ollama model pre-warm: {e}")


@app.on_event("startup")
async def startup_event():
    # Pre-warm whisper.cpp base (instant ~0.1s CPU fallback) and faster-whisper CUDA GPU (~0.17s STT)
    try:
        print("[Startup] Pre-loading Whisper models into memory...")
        await asyncio.to_thread(stt_service._get_model, "base")
        print("[Startup] Whisper.cpp CPU fallback ready!")
    except Exception as e:
        print(f"[Startup] Note on Whisper.cpp pre-load: {e}")

    # Warm up faster-whisper CUDA GPU + Ollama asynchronously without blocking server startup
    asyncio.create_task(asyncio.to_thread(stt_service._init_faster_whisper_gpu))
    asyncio.create_task(asyncio.to_thread(_warm_up_ollama))

# Enable CORS for frontend / Android connection
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/", include_in_schema=False)
async def root():
    """Automatically redirect root visitors to interactive Swagger documentation."""
    return RedirectResponse(url="/docs")

app.include_router(api_router, prefix="/api/v1")
