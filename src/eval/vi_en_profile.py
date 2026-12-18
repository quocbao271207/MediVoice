"""Windows-only VI/EN WAV profiles. No global changes to microphone or UI code."""
from __future__ import annotations

import gc
import json
import os
from pathlib import Path
import sys


def select(rows, requested: str, platform: str, available: int) -> str:
    """Use both languages only when at least one in four transitions changes direction."""
    if platform != "win32" or requested not in ("auto", "compact_retry", "resident"):
        return "stock"
    if not rows or any(r["direction"] not in ("vi2en", "en2vi")
                       or Path(r["audio"]).suffix.lower() != ".wav" for r in rows):
        return "stock"
    switches = sum(a["direction"] != b["direction"] for a, b in zip(rows, rows[1:]))
    frequent = switches > 0 and 4 * switches >= len(rows) - 1
    if available >= 3_300_000_000 and (requested == "resident" or requested == "auto" and frequent):
        return "resident"
    return "compact_retry"


def configure(client, rows, root: Path) -> str:
    requested = os.environ.get("MEDIVOICE_EVAL_PROFILE", "stock").strip().lower()
    if select(rows, requested, sys.platform, 0) == "stock":
        return "stock"
    from src.desktop.pipeline_client import _load_desktop_tts_config

    cfg = _load_desktop_tts_config()
    voices = cfg.get("en", {}).get("voices", {})
    fallback = cfg.get("vi", {}).get("fallback_model_path")
    if not fallback or not voices.get("female") or not voices.get("male"):
        return "stock"
    paths = [root / voices["female"], root / fallback]
    if not all(p.is_file() and Path(str(p) + ".json").is_file() for p in paths):
        return "stock"
    try:
        import psutil
        available = psutil.virtual_memory().available
    except (ImportError, OSError):
        available = 0
    profile = select(rows, requested, sys.platform, available)
    worker = "vi_en_resident.py" if profile == "resident" else "vi_en_worker.py"
    path = Path(__file__).with_name(worker)
    if not path.is_file():
        return "stock"
    client.worker_script = path
    client._make_tts_engine = lambda: _make_voice(profile, cfg, root)
    return profile


def _make_voice(profile, cfg, root):
    import onnxruntime as ort
    from piper.voice import PiperVoice
    from piper.config import PiperConfig
    from src.pipeline.tts_engine import StreamingVoiceTTS, piper_load_kwargs

    class EvalVoice(StreamingVoiceTTS):
        def _load_piper(self, key, path):
            if key.startswith("en:") and key != "en:" + self.gender:
                return
            config = PiperConfig.from_dict(json.loads(Path(str(path) + ".json").read_text("utf-8")))
            opts = ort.SessionOptions()
            opts.enable_cpu_mem_arena = False
            opts.enable_mem_pattern = False
            opts.intra_op_num_threads = 4
            opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
            session = ort.InferenceSession(str(path), sess_options=opts, providers=["CPUExecutionProvider"])
            self._piper[key] = PiperVoice(session=session, config=config, **piper_load_kwargs())

        def _activate(self, language):
            if language not in ("vi", "en"):
                raise ValueError("Explicit VI/EN language required")
            key = "vi:fallback" if language == "vi" else "en:" + self.gender
            if key not in self._piper:
                self._piper.clear()
                gc.collect()
                path = self.vi_fallback_model_path if language == "vi" else self.en_voice_paths[self.gender]
                self._load_piper(key, path)

        def load(self):
            if profile == "resident":
                return super().load()
            self._vi_backend = "piper"
            self._activate("vi")
            self._is_loaded = True

        def synthesize(self, text, language="vi"):
            if profile != "resident":
                self._activate(language)
            return super().synthesize(text, language)

    return EvalVoice(
        en_voices={k: str(root / v) for k, v in cfg["en"]["voices"].items()},
        vi_fallback_model_path=str(root / cfg["vi"]["fallback_model_path"]),
        default_gender="female",
        max_text_characters=cfg.get("max_text_characters", 4096),
        max_duration_seconds=float(cfg.get("max_duration_seconds", 120.0)),
        options={**(cfg.get("streaming") or {}), "cache_mb": 0},
    )
