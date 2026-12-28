#!/usr/bin/env python3
"""Persistent line-delimited JSON worker for Kokoro-82M (kokoro-onnx)."""

import json
import sys
import wave
from pathlib import Path

MODEL_PATH = Path("/var/lib/agora/llm/kokoro/kokoro-v1.0.onnx")
VOICES_PATH = Path("/var/lib/agora/llm/kokoro/voices-v1.0.bin")


def main() -> None:
    proto_out = sys.stdout
    sys.stdout = sys.stderr

    try:
        import numpy as np
        from kokoro_onnx import Kokoro
    except Exception as exc:
        proto_out.write(json.dumps({"ready": False, "error": f"import failed: {exc}"}) + "\n")
        proto_out.flush()
        sys.exit(1)

    if not MODEL_PATH.is_file() or not VOICES_PATH.is_file():
        proto_out.write(json.dumps({"ready": False, "error": "Kokoro model/voices files missing"}) + "\n")
        proto_out.flush()
        sys.exit(1)

    try:
        kokoro = Kokoro(str(MODEL_PATH), str(VOICES_PATH))
        available = set(kokoro.get_voices()) if hasattr(kokoro, "get_voices") else set()
    except Exception as exc:
        proto_out.write(json.dumps({"ready": False, "error": f"load failed: {exc}"}) + "\n")
        proto_out.flush()
        sys.exit(1)

    proto_out.write(json.dumps({"ready": True, "voices": sorted(available)}) + "\n")
    proto_out.flush()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue

        if req.get("cmd") == "quit":
            break

        text = str(req.get("text", "")).strip()
        voice = str(req.get("voice", "af_heart"))
        lang = str(req.get("lang", "en-us"))
        speed = float(req.get("speed", 1.0))
        out_path = str(req.get("out", ""))

        if available and voice not in available:
            fallback = next((v for v in ("af_heart", "af_bella", "am_michael", "am_adam") if v in available), sorted(available)[0])
            voice = fallback

        if not text or not out_path:
            proto_out.write(json.dumps({"ok": False, "error": "empty text or output path"}) + "\n")
            proto_out.flush()
            continue

        try:
            samples, sample_rate = kokoro.create(text, voice=voice, speed=speed, lang=lang)
            arr = np.asarray(samples, dtype=np.float32)
            if arr.size == 0:
                raise RuntimeError("synthesizer returned empty waveform")
            pcm = (np.clip(arr, -1.0, 1.0) * 32767.0).astype("<i2")
            with wave.open(out_path, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(int(sample_rate))
                wf.writeframes(pcm.tobytes())
            proto_out.write(json.dumps({"ok": True, "out": out_path}) + "\n")
        except Exception as exc:
            proto_out.write(json.dumps({"ok": False, "error": str(exc)}) + "\n")
        proto_out.flush()


if __name__ == "__main__":
    main()