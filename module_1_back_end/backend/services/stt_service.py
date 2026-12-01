import glob
import importlib
import io
import os
import re
import shutil
import subprocess
import tempfile
import time
from typing import Dict, Any, Optional, Tuple

try:
    import speech_recognition as sr
except ImportError:
    sr = None

try:
    from pywhispercpp.model import Model as WhisperCppModel, ContextParams
except ImportError:
    WhisperCppModel = None
    ContextParams = None

try:
    whisper = importlib.import_module("whisper")
except Exception:
    whisper = None

try:
    vosk = importlib.import_module("vosk")
except Exception:
    vosk = None

try:
    import numpy as np
except ImportError:
    np = None

try:
    from faster_whisper import WhisperModel as FasterWhisperModel
except Exception:
    FasterWhisperModel = None

# Import CampusNLP preprocessor & entity resolver
try:
    from AI.campus_nlp import CampusNLP
except ImportError:
    try:
        CampusNLP = getattr(importlib.import_module("campus_nlp"), "CampusNLP", None)
    except Exception:
        CampusNLP = None


# Neutral bilingual campus hint (kept concise & English-first so auto-detect isn't biased to Malay)
CAMPUS_INITIAL_PROMPT = "UTeM, FAIX, FTMK, AI Lab, Lecture Room, Bilik Kuliah, C-ACT."

FILLER_REGEX = re.compile(
    r'\b(?:u+h+m*|u+m+|h+m+|e+r+m*|a+h+|e+h+|e+m+|a+a+)\b|'
    r'\[(?:music|applause|laughter|silence|sigh|cough|groan|bell)\]|'
    r'\((?:music|applause|laughter|silence|sigh|cough|groan|bell)\)',
    re.IGNORECASE
)

NUMBER_WORD_REPLACEMENTS = [
    # Malay compound numbers
    (re.compile(r'\bsebelas\b', re.I), '11'),
    (re.compile(r'\bdua\s*belas\b', re.I), '12'),
    (re.compile(r'\btiga\s*belas\b', re.I), '13'),
    (re.compile(r'\bempat\s*belas\b', re.I), '14'),
    (re.compile(r'\blima\s*belas\b', re.I), '15'),
    (re.compile(r'\benam\s*belas\b', re.I), '16'),
    # English compound numbers
    (re.compile(r'\beleven\b', re.I), '11'),
    (re.compile(r'\btwelve\b', re.I), '12'),
    (re.compile(r'\bthirteen\b', re.I), '13'),
    (re.compile(r'\bfourteen\b', re.I), '14'),
    (re.compile(r'\bfifteen\b', re.I), '15'),
    (re.compile(r'\bsixteen\b', re.I), '16'),
    # Single digits & ordinals
    (re.compile(r'\b(?:zero|sifar|kosong)\b', re.I), '0'),
    (re.compile(r'\b(?:one|first|satu|pertama)\b', re.I), '1'),
    (re.compile(r'\b(?:two|second|dua|kedua)\b', re.I), '2'),
    (re.compile(r'\b(?:three|third|tiga|ketiga)\b', re.I), '3'),
    (re.compile(r'\b(?:four|fourth|empat|keempat)\b', re.I), '4'),
    (re.compile(r'\b(?:five|fifth|lima|kelima)\b', re.I), '5'),
    (re.compile(r'\b(?:six|sixth|enam|keenam)\b', re.I), '6'),
    (re.compile(r'\b(?:seven|seventh|tujuh|ketujuh)\b', re.I), '7'),
    (re.compile(r'\b(?:eight|eighth|lapan|kelapan)\b', re.I), '8'),
    (re.compile(r'\b(?:nine|ninth|sembilan|kesembilan)\b', re.I), '9'),
    (re.compile(r'\b(?:ten|tenth|sepuluh|kesepuluh)\b', re.I), '10'),
]


def collapse_stt_repetitions(text: str) -> str:
    """
    Guards against Whisper decoder repetition loops and human stutter repeats
    (e.g. 'hello hello hello...' -> 'hello', 'where where is' -> 'where is').
    """
    if not text:
        return ""
    # Collapse 2+ consecutive identical alphabetic words (stutter pairs & Whisper loops)
    collapsed = re.sub(r'\b([a-zA-Z]+)[\.,!\?]*(?:\s+\1[\.,!\?]*)+', r'\1', text, flags=re.IGNORECASE)
    # Collapse 2+ consecutive identical 2-4 word phrases
    collapsed = re.sub(r'\b((?:\w+\s+){1,3}\w+)[\.,!\?]*(?:\s+\1[\.,!\?]*)+', r'\1', collapsed, flags=re.IGNORECASE)
    return re.sub(r'\s+', ' ', collapsed).strip()


def clean_vocal_fillers_and_numbers(text: str) -> str:
    """Removes filler noises (uh, um, hmm, er) and converts spoken numbers to digits."""
    if not text:
        return ""
    # 1. Strip fillers
    cleaned = FILLER_REGEX.sub(' ', text)
    cleaned = re.sub(r'[\.\,]+', ' ', cleaned)

    # 2. Convert number words to digits
    for pattern, replacement in NUMBER_WORD_REPLACEMENTS:
        cleaned = pattern.sub(replacement, cleaned)

    return re.sub(r'\s+', ' ', cleaned).strip()


def _ensure_16k_mono_wav(input_wav_path: str, output_wav_path: str) -> Tuple[str, float]:
    """
    Ensures the audio file is 16kHz mono 16-bit PCM and applies auto-gain if audio is quiet.
    Returns (output_file_path, duration_seconds).
    """
    duration_sec = 0.0
    try:
        import wave

        if np is None:
            return input_wav_path, duration_sec

        with wave.open(input_wav_path, "rb") as wf:
            n_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            n_frames = wf.getnframes()
            audio_bytes = wf.readframes(n_frames)
            duration_sec = n_frames / float(framerate) if framerate > 0 else 0.0

        if sampwidth == 2:
            dtype = np.int16
        elif sampwidth == 1:
            dtype = np.uint8
        elif sampwidth == 4:
            dtype = np.int32
        else:
            return input_wav_path, duration_sec

        audio = np.frombuffer(audio_bytes, dtype=dtype)
        if n_channels > 1:
            audio = audio.reshape(-1, n_channels).mean(axis=1).astype(dtype)

        # Resample to 16000 if necessary
        if framerate != 16000 and framerate > 0:
            new_length = int(len(audio) * 16000 / framerate)
            audio = np.interp(
                np.linspace(0, len(audio), new_length, endpoint=False),
                np.arange(len(audio)),
                audio
            ).astype(np.int16)
        else:
            audio = audio.astype(np.int16)

        # Only trim excessive silence on longer clips (>= 3.5s) with generous 300ms padding
        # so short words like 'hello' never lose their soft /h/ onset.
        if duration_sec >= 3.5 and len(audio) > 8000:
            rms_global = float(np.sqrt(np.mean(audio.astype(np.float64) ** 2)))
            if rms_global >= 30.0:
                silence_thresh = max(40, int(rms_global * 0.20))
                active_idx = np.where(np.abs(audio) >= silence_thresh)[0]
                if len(active_idx) > 0:
                    pad = int(0.30 * 16000)
                    start_i = max(0, int(active_idx[0]) - pad)
                    end_i = min(len(audio), int(active_idx[-1]) + pad)
                    if end_i - start_i >= 4000:
                        audio = audio[start_i:end_i]
                        duration_sec = len(audio) / 16000.0

        # RMS-aware Auto-Gain: boosts genuine quiet speech (~100-300 RMS) even if a mic tap spiked peak,
        # while ignoring pure ambient silence (< 25 RMS) so background hiss is never amplified.
        if len(audio) > 0:
            rms_val = float(np.sqrt(np.mean(audio.astype(np.float64) ** 2)))
            p99_val = float(np.percentile(np.abs(audio), 99))
            if 25.0 <= rms_val < 2200.0:
                target_gain = 3000.0 / rms_val
                safe_cap = (24000.0 / p99_val) if p99_val > 1.0 else 16.0
                gain = min(16.0, target_gain, safe_cap)
                if gain > 1.15:
                    audio = np.clip(audio.astype(np.float64) * gain, -32768, 32767).astype(np.int16)
                    print(f"[STTService] Applied RMS Auto-Gain {gain:.2f}x (rms={rms_val:.1f}, p99={p99_val:.0f})")

        with wave.open(output_wav_path, "wb") as out_wf:
            out_wf.setnchannels(1)
            out_wf.setsampwidth(2)
            out_wf.setframerate(16000)
            out_wf.writeframes(audio.tobytes())

        return output_wav_path, duration_sec
    except Exception as e:
        print(f"[STTService] Audio normalization note: {e}")
        return input_wav_path, duration_sec


class STTService:
    """
    High-Performance Speech-To-Text (STT) Service with Auto-Language Detection,
    Vocal Filler Suppression, Number Conversion, and Automatic GPU/CPU Load Balancing.
    """

    def __init__(
        self,
        fallback_model_size: str = "base",
        n_threads: Optional[int] = None
    ):
        self.fallback_model_size = fallback_model_size
        self.n_threads = n_threads or min(10, os.cpu_count() or 4)

        # Models in cache / memory
        self._models = {}  # { "base": Model, "turbo": Model }
        self._fw_gpu_model = None
        self._fw_gpu_ready = False
        self._gpu_available = self._detect_gpu()
        self._recognizer = sr.Recognizer() if sr else None

    def _init_faster_whisper_gpu(self) -> bool:
        """
        Initializes and warms up faster-whisper (small, float16) on CUDA GPU (~0.18s latency).
        Reuses Ollama's bundled cuda_v12 runtime DLLs on Windows if CUDA Toolkit isn't on PATH.
        """
        if self._fw_gpu_ready and self._fw_gpu_model is not None:
            return True
        if FasterWhisperModel is None or not self._gpu_available or np is None:
            return False

        try:
            # Ensure CUDA 12 runtime DLLs (cublas64_12.dll, etc.) are discoverable on Windows
            cuda_candidates = [
                os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "lib", "ollama", "cuda_v12"),
                r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12.4\bin",
                r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12.1\bin",
            ]
            for cdir in cuda_candidates:
                if cdir and os.path.isdir(cdir):
                    try:
                        os.add_dll_directory(cdir)
                    except Exception:
                        pass
                    if cdir not in os.environ.get("PATH", ""):
                        os.environ["PATH"] = cdir + os.pathsep + os.environ.get("PATH", "")

            print("[STTService] Initializing faster-whisper 'small' on CUDA GPU...")
            fw = FasterWhisperModel("small", device="cuda", compute_type="float16", local_files_only=True)
            # Run a 1s silent warm-up so CUDA PTX JIT finishes during server startup
            list(fw.transcribe(np.zeros(16000, dtype=np.float32), beam_size=1)[0])
            self._fw_gpu_model = fw
            self._fw_gpu_ready = True
            print("[STTService] faster-whisper CUDA GPU warmed up and ready (~0.18s STT)!")
            return True
        except Exception as e:
            print(f"[STTService] faster-whisper CUDA GPU unavailable ({e}), using whisper.cpp fallback.")
            self._fw_gpu_model = None
            self._fw_gpu_ready = False
            return False

    def _detect_gpu(self) -> bool:
        """Automatically detects if an active NVIDIA GPU (e.g. RTX 5060) is available."""
        try:
            if shutil.which("nvidia-smi"):
                res = subprocess.run(
                    ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                    capture_output=True,
                    text=True,
                    timeout=2
                )
                if res.returncode == 0 and res.stdout.strip():
                    gpu_name = res.stdout.strip().splitlines()[0]
                    print(f"[STTService] GPU Auto-Detected: {gpu_name}")
                    return True
        except Exception:
            pass
        return False

    def _resolve_model_path(self, model_key: str = "base") -> Optional[str]:
        """Finds the model file in the models/ directory."""
        current_dir = os.path.dirname(os.path.abspath(__file__))
        candidate_dirs = [
            os.path.abspath(os.path.join(current_dir, "../../../models")),
            os.path.abspath(os.path.join(current_dir, "../../models")),
            os.path.abspath("models"),
            os.path.abspath("../models"),
        ]

        target_file = "ggml-base.bin" if model_key == "base" else "ggml-large-v3-turbo-q5_0.bin"

        for d in candidate_dirs:
            exact = os.path.join(d, target_file)
            if os.path.exists(exact):
                return exact

        for d in candidate_dirs:
            matches = glob.glob(os.path.join(d, "ggml*.bin"))
            if matches:
                return matches[0]

        # Auto-download base model on first startup if missing
        if model_key == "base":
            try:
                from scripts.setup.download_models import download_file_with_progress, MODELS
                dest = os.path.join(candidate_dirs[0], target_file)
                os.makedirs(candidate_dirs[0], exist_ok=True)
                print(f"[STTService] '{target_file}' not found. Auto-downloading fast Whisper base model (~148MB)...")
                if download_file_with_progress(MODELS["base"]["url"], dest, MODELS["base"]["size_mb"]):
                    return dest
            except Exception as e:
                print(f"[STTService] Auto-download note: {e}. Run 'python scripts/setup/download_models.py' to download speech models.")

        return None

    def _get_model(self, model_key: str = "base"):
        """Loads and caches the requested Whisper.cpp model with GPU acceleration if supported."""
        if model_key in self._models:
            return self._models[model_key]

        if WhisperCppModel is None:
            return None

        model_path = self._resolve_model_path(model_key)
        if not model_path or not os.path.exists(model_path):
            return None

        try:
            print(f"[STTService] Initializing model ({model_key}): {os.path.basename(model_path)} (threads={self.n_threads}, GPU={self._gpu_available})...")

            context_params = None
            if self._gpu_available and ContextParams is not None:
                try:
                    context_params = ContextParams(
                        use_gpu=True,
                        flash_attn=True,
                        gpu_device=0
                    )
                except Exception:
                    context_params = None

            model_kwargs = {
                "n_threads": self.n_threads,
                "print_realtime": False,
                "print_progress": False
            }
            if context_params is not None:
                model_kwargs["context_params"] = context_params

            loaded_model = WhisperCppModel(model_path, **model_kwargs)
            self._models[model_key] = loaded_model
            print(f"[STTService] Model ({model_key}) loaded successfully.")
            return loaded_model
        except Exception as e:
            print(f"[STTService] Failed to load model ({model_key}): {e}")
            return None

    def transcribe(
        self,
        audio_bytes: bytes,
        filename: str = "audio.wav",
        language: Optional[str] = "auto",
        prefer_local: bool = True
    ) -> Dict[str, Any]:
        """
        Transcribes speech audio bytes with:
        - Auto Language Detection (Malay & English)
        - Sub-second execution for interactive queries
        - Automatic Heavy-load offloading for long speech
        - Vocal filler removal ('uhmm', 'hmm', 'uh', 'err')
        - Spoken numbers converted to digits (one/satu -> 1)
        """
        start_time = time.time()

        if not audio_bytes or len(audio_bytes) < 100:
            return {
                "text": "",
                "engine": "none",
                "duration_ms": 0.0,
                "language": language or "auto",
                "success": False,
                "error": "Empty or invalid audio data received"
            }

        suffix = os.path.splitext(filename)[1] or ".wav"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp_file:
            tmp_path = tmp_file.name
            tmp_file.write(audio_bytes)

        conv_path = tmp_path + "_16k.wav"

        try:
            # 1. 16kHz conversion + auto gain boost
            wav_to_transcribe, audio_duration = _ensure_16k_mono_wav(tmp_path, conv_path)

            # 2. CPU fallback model selection (used only if faster-whisper GPU isn't ready):
            # ggml-base.bin runs in ~0.1-0.3s on CPU; turbo is available via WHISPER_MODEL=turbo.
            env_mode = os.environ.get("WHISPER_MODEL", "").lower()
            if "turbo" in env_mode or "large" in env_mode:
                model_key = "turbo"
            else:
                model_key = "base"

            raw_text = ""
            engine_used = f"whisper-cpp-ggml-{model_key}"

            # 3A. Ultra-fast CUDA GPU path (faster-whisper small, ~0.10-0.19s) — lazily initialize if needed
            detected_lang = language or "auto"
            if prefer_local and not self._fw_gpu_ready and self._gpu_available:
                self._init_faster_whisper_gpu()

            if prefer_local and self._fw_gpu_ready and self._fw_gpu_model is not None and np is not None:
                try:
                    import wave
                    with wave.open(wav_to_transcribe, "rb") as wf:
                        audio_f32 = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
                    fw_lang = None
                    if language and language.lower() not in ["auto", "", "detect", "none"]:
                        fw_lang = language.split("-")[0].lower()

                    sensitive_vad_params = {
                        "threshold": 0.30,
                        "min_speech_duration_ms": 120,
                        "min_silence_duration_ms": 400,
                        "speech_pad_ms": 250,
                    }

                    def _run_fw(lang_code: Optional[str], prompt: Optional[str] = None, use_vad: bool = True):
                        kwargs = {
                            "beam_size": 1,
                            "language": lang_code,
                            "task": "transcribe",
                            "initial_prompt": prompt,
                            "condition_on_previous_text": False,
                            "no_speech_threshold": 0.75,
                            "log_prob_threshold": -1.2,
                            "vad_filter": use_vad,
                        }
                        if use_vad:
                            kwargs["vad_parameters"] = sensitive_vad_params
                        segs_iter, inf = self._fw_gpu_model.transcribe(audio_f32, **kwargs)
                        segs = list(segs_iter)
                        text_out = " ".join(s.text for s in segs).strip()
                        avg_lp = (sum(s.avg_logprob for s in segs) / len(segs)) if segs else -99.0
                        return text_out, inf, avg_lp

                    # Primary fast pass with sensitive Silero VAD (~0.10-0.19s on RTX 5060)
                    raw_text, info, auto_lp = _run_fw(fw_lang, CAMPUS_INITIAL_PROMPT if fw_lang else None, use_vad=True)
                    detected_lang = info.language

                    # Retry without VAD if VAD filtered out ultra-soft speech
                    if not raw_text:
                        raw_text, info, auto_lp = _run_fw(
                            fw_lang or "en", CAMPUS_INITIAL_PROMPT, use_vad=False
                        )
                        detected_lang = info.language

                    # Verify against 'en' if auto-detect picked a non-'en' language with low confidence
                    if fw_lang is None and info.language != "en":
                        if info.language not in ("ms", "id") or info.language_probability < 0.92 or auto_lp < -0.75:
                            en_text, en_info, en_lp = _run_fw("en", CAMPUS_INITIAL_PROMPT, use_vad=True)
                            if en_text and (
                                info.language not in ("ms", "id")
                                or en_lp >= auto_lp - 0.05
                                or not raw_text
                            ):
                                raw_text = en_text
                                detected_lang = "en"
                                auto_lp = en_lp

                    engine_used = "faster-whisper-cuda-small"
                    print(
                        f"[STTService] GPU Whisper output: '{raw_text}' "
                        f"({audio_duration:.2f}s audio, lang={detected_lang}, lp={auto_lp:.2f})"
                    )
                except Exception as e:
                    print(f"[STTService] GPU Whisper error ({e}), falling back to whisper.cpp...")

            # 3B. Fallback STT: Whisper.cpp (base / turbo)
            if prefer_local and not raw_text:
                model = self._get_model(model_key)
                if not model and model_key == "turbo":
                    model = self._get_model("base")
                    model_key = "base"
                    engine_used = "whisper-cpp-ggml-base"

                if model:
                    try:
                        params = {
                            "temperature": 0.0,
                            "temperature_inc": 0.0,
                            "n_threads": self.n_threads,
                            "max_tokens": 48,
                            "greedy": {"best_of": 1},
                        }

                        # Scale audio_ctx only on base model (large-v3-turbo q5_0 corrupts tokens if audio_ctx is shrunk)
                        if model_key == "base" and 0.0 < audio_duration < 22.0:
                            scaled_ctx = ((int((audio_duration + 0.8) * 50) + 63) // 64) * 64
                            params["audio_ctx"] = max(128, min(1500, scaled_ctx))

                        if language and language.lower() not in ["auto", "", "detect", "none"]:
                            params["language"] = language.split("-")[0].lower()
                        else:
                            params["language"] = "en"  # Safe default on CPU base; use 'ms' when explicitly set

                        segments = model.transcribe(wav_to_transcribe, **params)
                        raw_text = " ".join(seg.text for seg in segments).strip()
                        detected_lang = params["language"] or "auto"
                        print(f"[STTService] Whisper raw output: '{raw_text}' ({audio_duration:.2f}s audio, lang={detected_lang})")
                    except Exception as e:
                        print(f"[STTService] Whisper.cpp error ({e}), trying fallback...")

            # 4. Fallback to Google Speech Recognition if Whisper detected no words
            if not raw_text and self._recognizer and sr:
                try:
                    with sr.AudioFile(wav_to_transcribe) as source:
                        audio_data = self._recognizer.record(source)
                    target_lang = "ms-MY" if language == "ms" else "en-US"
                    raw_text = self._recognizer.recognize_google(audio_data, language=target_lang).strip()
                    engine_used = "google-speech-fallback"
                    print(f"[STTService] Google Speech fallback transcribed: '{raw_text}'")
                except Exception:
                    pass

            # 5. Collapse decoder repetition loops & stutters, clean fillers & convert number words
            spoken_preview_text = re.sub(r'\b(\w+)[\.,!\?]*?(?:\s+\1[\.,!\?]*){3,}', r'\1', raw_text, flags=re.IGNORECASE).strip()
            clean_text = clean_vocal_fillers_and_numbers(collapse_stt_repetitions(raw_text))
            clean_text = collapse_stt_repetitions(clean_text)
            if clean_text and not re.search(r'[a-zA-Z0-9]', clean_text):
                clean_text = ""

            # 6. Apply campus entity & phonetic correction
            if CampusNLP and clean_text:
                clean_text = CampusNLP.correct_speech_transcript(clean_text)

            elapsed = round((time.time() - start_time) * 1000, 2)

            return {
                "text": clean_text,
                "raw_transcript": spoken_preview_text,
                "engine": engine_used,
                "duration_ms": elapsed,
                "language": detected_lang,
                "success": bool(clean_text),
                "error": None if clean_text else "Could not transcribe audio"
            }

        finally:
            for p in (tmp_path, conv_path):
                try:
                    if os.path.exists(p):
                        os.remove(p)
                except Exception:
                    pass


stt_service = STTService()
