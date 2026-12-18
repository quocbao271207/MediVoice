"""Client for scripts/vieneu_tts_server.py (VieNeu-TTS v3 Turbo in ``.venv-tts``).

The server streams float32 chunks; ``stream()`` yields them as they arrive so
playback can start on the first chunk instead of after the whole sentence.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
from pathlib import Path
from typing import Iterator, Optional

import numpy as np

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PYTHON = ROOT / ".venv-tts" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
DEFAULT_SERVER = ROOT / "scripts" / "vieneu_tts_server.py"
DEFAULT_HF_HOME = ROOT / "models" / "tts" / "vieneu_hf"


class VieNeuClient:
    def __init__(
        self,
        python: Path = DEFAULT_PYTHON,
        server: Path = DEFAULT_SERVER,
        hf_home: Path = DEFAULT_HF_HOME,
        startup_timeout_s: float = 180.0,
    ):
        self.python = Path(python)
        self.server = Path(server)
        self.hf_home = Path(hf_home)
        self.startup_timeout_s = startup_timeout_s
        self.proc: Optional[subprocess.Popen] = None
        self.sample_rate: Optional[int] = None
        self.voices: list[str] = []
        self._lock = threading.Lock()
        self._next_id = 0

    @property
    def is_ready(self) -> bool:
        return self.proc is not None and self.proc.poll() is None and self.sample_rate is not None

    def start(self) -> None:
        if self.is_ready:
            return
        for path, label in ((self.python, ".venv-tts interpreter"), (self.server, "VieNeu server")):
            if not path.is_file():
                raise FileNotFoundError(f"Missing {label}: {path}")
        if not self.hf_home.is_dir():
            raise FileNotFoundError(f"Missing VieNeu model bundle: {self.hf_home}")
        env = dict(os.environ, HF_HUB_OFFLINE="1", PYTHONIOENCODING="utf-8")
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self.proc = subprocess.Popen(
            [str(self.python), str(self.server), "--hf-home", str(self.hf_home)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            creationflags=creationflags,
        )
        ready = self._read_header()
        if ready.get("type") != "ready":
            raise RuntimeError(f"VieNeu server failed to start: {ready}")
        self.sample_rate = int(ready["sample_rate"])
        self.voices = list(ready.get("voices", []))
        logger.info("VieNeu TTS server ready (%d Hz, %d voices)", self.sample_rate, len(self.voices))

    def _read_header(self) -> dict:
        assert self.proc is not None and self.proc.stdout is not None
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError("VieNeu server exited")
        return json.loads(line.decode("ascii"))

    def stream(self, text: str, voice: Optional[str] = None) -> Iterator[np.ndarray]:
        """Yield float32 audio chunks at ``self.sample_rate`` for one utterance."""
        if not self.is_ready:
            raise RuntimeError("VieNeu TTS server is not running")
        with self._lock:
            self._next_id += 1
            req_id = self._next_id
            assert self.proc is not None and self.proc.stdin is not None and self.proc.stdout is not None
            request = json.dumps({"id": req_id, "text": text, "voice": voice}, ensure_ascii=True)
            self.proc.stdin.write((request + "\n").encode("ascii"))
            self.proc.stdin.flush()
            while True:
                header = self._read_header()
                kind = header.get("type")
                if kind == "chunk":
                    data = self.proc.stdout.read(int(header["samples"]) * 4)
                    yield np.frombuffer(data, dtype="<f4").astype(np.float32)
                elif kind == "end":
                    return
                elif kind == "error":
                    raise RuntimeError(f"VieNeu TTS failed: {header.get('message')}")
                else:
                    raise RuntimeError(f"Unexpected VieNeu packet: {header}")

    def close(self) -> None:
        if self.proc is None:
            return
        try:
            if self.proc.stdin is not None:
                self.proc.stdin.write(b'{"cmd": "quit"}\n')
                self.proc.stdin.flush()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()
        self.proc = None
