# AI Speech & LLM Models Directory (`models/`)

This directory stores quantized **Whisper.cpp** binary model files (`*.bin`) used by the Speech-to-Text (STT) engine in [`stt_service.py`](../module_1_back_end/backend/services/stt_service.py).

> [!NOTE]  
> **Why are `.bin` files not in this Git repository?**  
> GitHub imposes a strict **100 MB per-file limit**. Weights like `ggml-base.bin` (~148 MB) and `ggml-large-v3-turbo-q5_0.bin` (~574 MB) exceed this limit and are excluded in [`.gitignore`](../.gitignore).

---

## 1. Whisper.cpp STT Models (CPU / Fallback)

Download the pre-quantized models from the repository root (`Workshop-2/`):

### Fast Download (Recommended)
```powershell
python scripts/setup/download_models.py
```
Downloads `ggml-base.bin` (~148 MB) into `models/` for fast (~1s) local transcription. *(The backend will also attempt to auto-download `ggml-base.bin` on first startup if missing.)*

### High-Accuracy Turbo Model (Optional)
```powershell
python scripts/setup/download_models.py --all
```

### Manual Download Links
| Model | File Name | Size | Direct Download Link |
| :--- | :--- | :--- | :--- |
| **Whisper Base** *(Fast)* | `ggml-base.bin` | ~148 MB | [Download from HuggingFace](https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.bin) |
| **Whisper Large V3 Turbo** *(Heavy)* | `ggml-large-v3-turbo-q5_0.bin` | ~574 MB | [Download from HuggingFace](https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin) |

Place downloaded `.bin` files directly inside `models/`.

---

## 2. Faster-Whisper CUDA GPU Acceleration (Optional)

If your machine has an NVIDIA GPU (`nvidia-smi` detected + CUDA 12 runtime DLLs), [`stt_service.py`](../module_1_back_end/backend/services/stt_service.py) attempts to load `faster-whisper` (`small`, `float16`, `local_files_only=True`) at startup for ~0.18s transcription.

To pre-cache the `"small"` model once while online:
```powershell
python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu')"
```
If no NVIDIA GPU or local cache is present, the backend automatically uses `pywhispercpp` (`models/ggml-base.bin`).

---

## 3. Ollama LLM Model (Required for Conversational AI)

[`AI/nlp_module.py`](../AI/nlp_module.py) and [`assistant_service.py`](../module_1_back_end/backend/services/assistant_service.py) use **Ollama** with **`llama3.2:3b`** by default:

```powershell
ollama pull llama3.2:3b
ollama run llama3.2:3b
```

You can override the default model via the `OLLAMA_MODEL` environment variable before starting the backend.
