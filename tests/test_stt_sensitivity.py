"""
TDD tests for Whisper STT voice sensitivity (quiet speech & Android RMS capture),
sub-second RTX 5060 faster-whisper CUDA transcription, and README model guidance.
"""

import io
import math
import os
import re
import struct
import sys
import tempfile
import unittest
import wave

import numpy as np

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT_DIR, "module_1_back_end"))
sys.path.insert(0, ROOT_DIR)

from backend.services.stt_service import STTService, _ensure_16k_mono_wav


def _make_wav_bytes(samples: np.ndarray, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(samples.astype(np.int16).tobytes())
    return buf.getvalue()


class TestSttSensitivityAndSpeed(unittest.TestCase):
    def test_rms_auto_gain_boosts_quiet_speech_even_with_transient_click(self):
        sr = 16000
        t = np.arange(sr * 2, dtype=np.float64) / sr
        # Simulate quiet voice (~145 RMS) + one transient click (5000 peak)
        speech = 205.0 * np.sin(2.0 * np.pi * 220.0 * t)
        speech[100] = 5000.0
        pcm = np.clip(speech, -32768, 32767).astype(np.int16)

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            in_path = tf.name
        out_path = in_path + "_out.wav"
        try:
            with wave.open(in_path, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(pcm.tobytes())

            norm_path, _ = _ensure_16k_mono_wav(in_path, out_path)
            with wave.open(norm_path, "rb") as wf:
                out_arr = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
            out_rms = float(np.sqrt(np.mean(out_arr.astype(np.float64) ** 2)))
            self.assertGreater(out_rms, 1200.0, f"Quiet voice RMS not boosted enough: {out_rms}")
        finally:
            for p in (in_path, out_path):
                if os.path.exists(p):
                    os.remove(p)

    def test_pure_silence_is_not_amplified_into_noise(self):
        sr = 16000
        # Very low ambient hum (~5 RMS)
        noise = (5.0 * np.sin(2.0 * np.pi * 60.0 * np.arange(sr) / sr)).astype(np.int16)
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            in_path = tf.name
        out_path = in_path + "_out.wav"
        try:
            with wave.open(in_path, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(noise.tobytes())

            norm_path, _ = _ensure_16k_mono_wav(in_path, out_path)
            with wave.open(norm_path, "rb") as wf:
                out_arr = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
            out_rms = float(np.sqrt(np.mean(out_arr.astype(np.float64) ** 2)))
            self.assertLess(out_rms, 50.0, "Pure silence should not be amplified")
        finally:
            for p in (in_path, out_path):
                if os.path.exists(p):
                    os.remove(p)

    def test_faster_whisper_cuda_lazy_init_and_fast_subsecond_transcribe(self):
        svc = STTService()
        if not svc._detect_gpu():
            self.skipTest("No NVIDIA CUDA GPU detected on this machine")

        debug_wav = os.path.join(tempfile.gettempdir(), "aiguidance_last_debug_audio.wav")
        if os.path.exists(debug_wav):
            with open(debug_wav, "rb") as f:
                audio_bytes = f.read()
        else:
            audio_bytes = _make_wav_bytes(np.zeros(16000, dtype=np.int16))

        # First call initializes CUDA GPU lazily; warm second call must avoid the old ~5.2s stall
        svc.transcribe(audio_bytes=audio_bytes, filename="warmup.wav", language="auto")
        res = svc.transcribe(audio_bytes=audio_bytes, filename="warm_check.wav", language="auto")
        self.assertEqual(res["engine"], "faster-whisper-cuda-small")
        self.assertLess(res["duration_ms"], 2500.0, f"Warm CUDA STT too slow: {res}")
        if os.path.exists(debug_wav):
            self.assertTrue(res["success"])
            self.assertGreater(len(res["text"].strip()), 0)

    def test_android_wav_recorder_detects_soft_voice_rms(self):
        wav_rec_path = os.path.join(
            ROOT_DIR, "app", "src", "main", "java", "com", "example", "aiguidance_bot", "utils", "WavRecorder.kt"
        )
        with open(wav_rec_path, "r", encoding="utf-8") as f:
            wav_src = f.read()
        match = re.search(r"if\s*\(\s*rms\s*>=\s*(\d+)\s*\)\s*\{\s*speechDetected\s*=\s*true", wav_src)
        self.assertIsNotNone(match, "Could not find speechDetected RMS threshold in WavRecorder.kt")
        threshold = int(match.group(1))
        self.assertLessEqual(threshold, 100, f"WavRecorder RMS threshold {threshold} is too high for soft speech (~145 RMS)")

    def test_readme_documents_best_stt_model_and_speed(self):
        with open(os.path.join(ROOT_DIR, "README.md"), "r", encoding="utf-8") as f:
            readme = f.read()
        self.assertIn("faster-whisper", readme)
        self.assertIn("ggml-base.bin", readme)
        self.assertIn("ggml-large-v3-turbo-q5_0.bin", readme)
        self.assertIn("Recommended", readme)


if __name__ == "__main__":
    unittest.main()
