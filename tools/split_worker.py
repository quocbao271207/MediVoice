"""Split dist/vosk.js from npm vosk-browser@0.0.8 for a same-origin worker."""
from pathlib import Path
import base64
import re
import sys

dest = Path(__file__).resolve().parents[1] / "public" / "asr"
bundle = Path(sys.argv[1]).read_text(encoding="utf-8")
worker = re.search(r"var WorkerFactory = createBase64WorkerFactory\('([^']+)', null, false\);", bundle)
if not worker:
    raise ValueError("Unexpected distribution, expected vosk-browser@0.0.8")
start = bundle.index("    function decodeBase64(")
factory = """    // MediVoice: separate same-origin classic worker instead of a blob URL.
    function WorkerFactory(options) {
        return new Worker(new URL('./worker.js', import.meta.url), options);
    }"""
notice = b"// MediVoice: repackaged from vosk-browser 0.0.8, see NOTICE.txt and LICENSE.txt.\n"
(dest / "worker.js").write_bytes(notice + base64.b64decode(worker[1], validate=True))
(dest / "vosk.js").write_bytes(notice + (bundle[:start] + factory + bundle[worker.end():]).encode())
