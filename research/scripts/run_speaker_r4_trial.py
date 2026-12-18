"""Check R4 with the Windows app environment. --serve runs a muted local WAV demo."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parents[1]

CHECK = """
from pathlib import Path
import wave
import numpy as np
from speaker_r4 import detector  # Load the ONNX runtime before the per-turn deadline.
from src.desktop.speaker_gate import SpeakerGate
import sys

gate = SpeakerGate.from_environment()
if gate is None:
    raise SystemExit("R4 is disabled")
for wav in sorted(Path(sys.argv[1]).glob("*.wav")):
    with wave.open(str(wav), "rb") as reader:
        if (reader.getnchannels(), reader.getsampwidth(), reader.getframerate()) != (1, 2, 16000):
            raise SystemExit("Expected mono PCM16 at 16 kHz")
        x = np.frombuffer(reader.readframes(reader.getnframes()), dtype="<i2")
    result = gate.check(x.astype(np.float32) / 32768.0)
    print(wav.name, result.code, round(result.elapsed_ms, 1), "ms", flush=True)
    if result.code not in ("speaker_overlap", "speaker_change", "speaker_clear"):
        raise SystemExit("R4 did not return a usable decision")
if len(sys.argv) > 2:
    from src.web.__main__ import main
    raise SystemExit(main(["--port", sys.argv[2], "--mic-replay", sys.argv[1]]))
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, default=HERE.parent)
    parser.add_argument("--serve", action="store_true", help="start the muted localhost trial")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--candidate", action="store_true", help="Test the optional R4 refinements")
    args = parser.parse_args()
    app = args.app.resolve()
    python = app / ".venv/Scripts/python.exe"
    data = HERE / "tmp/speaker-r4"
    truth = json.loads((data / "groundtruth.json").read_bytes())["items"]
    env = dict(os.environ, PYTHONPATH=str(HERE / "src"), MEDIVOICE_SPEAKER_R4="1",
               MEDIVOICE_SPEAKER_R4_CANDIDATE="1" if args.candidate else "0",
               MEDIVOICE_MUTE_AUDIO="1", MEDIVOICE_WEB_LAN="0", MEDIVOICE_WEB_FAKE="0",
               HF_HUB_OFFLINE="1", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    with tempfile.TemporaryDirectory(dir=data) as tmp:
        for i, kind in enumerate(("S1", "T1", "T3", "L", "M", "H", "X"), 1):
            name = min(k for k, v in truth.items() if v["scenario_id"] == kind
                       and v["split"] == "PT" and v["language_mix"] == "vi"
                       and not v["is_sensitive"] and k == Path(k).name)
            blob = (data / "wavs" / name).read_bytes()
            if hashlib.sha256(blob).hexdigest() != truth[name]["sha256"]:
                raise ValueError("unexpected WAV checksum")
            (Path(tmp) / f"{i:02}-{kind}.wav").write_bytes(blob)
        command = [python, "-B", "-c", CHECK, tmp]
        if args.serve:
            command.append(str(args.port))
        return subprocess.run(command, env=env, cwd=app).returncode


if __name__ == "__main__":
    raise SystemExit(main())
