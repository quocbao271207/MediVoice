"""CPU worker for declared Windows VI/EN file directions only."""
import gc
import os
from pathlib import Path
import sys


def run(*, resident=False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    os.environ.update(MEDIVOICE_ASR_PRELOAD="0", MEDIVOICE_MT_REPEAT_CACHE="0",
                      USE_TORCH="0", USE_TF="0")
    # Skip optional research backends during startup in this isolated CPU worker.
    sys.modules["torch"] = None
    import ctranslate2
    from src.pipeline import ct2_translator as mt
    from src.pipeline.asr import router
    from transformers import AutoTokenizer

    class EvalTranslator(mt.CT2Translator):
        def load(self):
            if sys.modules.get("torch") is None:
                sys.modules.pop("torch", None)
            if resident or self.family != "mbart_directional":
                return super().load()
            self._active = None
            self._model = None
            for direction, folder in self.model_dirs.items():
                if not (folder / "model.bin").is_file():
                    raise FileNotFoundError(folder)
                src = direction.split("_to_")[0]
                tok = folder / "tokenizer" if (folder / "tokenizer").is_dir() else folder
                self._tokenizers[direction] = AutoTokenizer.from_pretrained(
                    str(tok), local_files_only=True, src_lang=mt.LANG_CODES[self.family][src])
                self._translators[direction] = Direction(self, direction)

        def activate(self, direction):
            # One serialized request at a time, never a shared web worker.
            if self._active != direction:
                if self._model is not None:
                    self._model.unload_model()
                    self._model = self._active = None
                    gc.collect()
                self._model = ctranslate2.Translator(
                    str(self.model_dirs[direction]), device="cpu", compute_type=self.compute_type,
                    inter_threads=1, intra_threads=self.cpu_threads)
                self._active = direction
            return self._model

    class Direction:
        def __init__(self, owner, direction):
            self.owner, self.direction = owner, direction

        def translate_batch(self, *args, **kwargs):
            return self.owner.activate(self.direction).translate_batch(*args, **kwargs)

    class DeclaredRecognizer(router.PairSpeechRecognizer):
        def transcribe(self, audio, lang="auto", **kwargs):
            if lang not in ("vi", "en"):
                raise ValueError("An explicit VI/EN source language is required")
            if self._engines.pop("vi" if lang == "en" else "en", None) is not None:
                gc.collect()
            return super().transcribe(audio, lang, **kwargs)

    mt.CT2Translator = EvalTranslator
    if not resident:
        router.PairSpeechRecognizer = DeclaredRecognizer
    from medivoice_desktop_app import _run_worker
    _run_worker()


if __name__ == "__main__":
    run()
