"""CTranslate2 int8 translation backend for the MT engine.

Supports two model layouts, both exported by ``scripts/convert_ct2_models.py``:

- ``mbart_directional`` (VinAI Translate v2): one model per direction. The
  tokenizer appends ``</s> <src_lang>`` to the source and the decoder starts
  from the target language code.
- ``nllb``: one bidirectional model; source and target use FLORES codes.

Only hypotheses that end with EOS are returned, mirroring
``require_completed_generation`` on the Transformers path.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

LANG_CODES = {
    "mbart_directional": {"vi": "vi_VN", "en": "en_XX"},
    "nllb": {"vi": "vie_Latn", "en": "eng_Latn"},
}
SUPPORTED_FAMILIES = tuple(LANG_CODES)


@dataclass
class CT2Hypothesis:
    text: str
    tokens: int


class CT2Translator:
    """Load one CTranslate2 model per direction and decode segments."""

    def __init__(
        self,
        family: str,
        models: Dict[str, str],
        cpu_threads: int = 0,
        compute_type: str = "int8",
    ):
        if family not in SUPPORTED_FAMILIES:
            raise ValueError(f"Unsupported CT2 model family: {family}")
        if not models or any(d not in ("vi_to_en", "en_to_vi") for d in models):
            raise ValueError("models must map vi_to_en/en_to_vi to model directories")
        self.family = family
        self.model_dirs = {direction: Path(path) for direction, path in models.items()}
        self.cpu_threads = int(cpu_threads)
        self.compute_type = compute_type
        self._translators: Dict[str, object] = {}
        self._tokenizers: Dict[str, object] = {}

    @property
    def is_ready(self) -> bool:
        return set(self._translators) == set(self.model_dirs) == set(self._tokenizers)

    def load(self) -> None:
        import ctranslate2
        from transformers import AutoTokenizer

        translators: Dict[str, object] = {}
        tokenizers: Dict[str, object] = {}
        loaded: Dict[Path, object] = {}
        for direction, model_dir in self.model_dirs.items():
            if not (model_dir / "model.bin").is_file():
                raise FileNotFoundError(f"Missing CTranslate2 model: {model_dir / 'model.bin'}")
            if model_dir not in loaded:
                loaded[model_dir] = ctranslate2.Translator(
                    str(model_dir),
                    device="cpu",
                    compute_type=self.compute_type,
                    inter_threads=1,
                    intra_threads=self.cpu_threads,
                )
            translators[direction] = loaded[model_dir]
            tok_dir = model_dir / "tokenizer" if (model_dir / "tokenizer").is_dir() else model_dir
            src_lang = LANG_CODES[self.family][direction.split("_to_")[0]]
            tokenizers[direction] = AutoTokenizer.from_pretrained(str(tok_dir), src_lang=src_lang)
        self._translators = translators
        self._tokenizers = tokenizers
        logger.info(
            "Loaded CTranslate2 %s models: %s",
            self.family,
            {direction: str(path) for direction, path in self.model_dirs.items()},
        )

    def supports(self, direction: str) -> bool:
        return direction in self._translators

    def source_tokens(self, text: str, direction: str) -> List[str]:
        tokenizer = self._tokenizers[direction]
        tokenizer.src_lang = LANG_CODES[self.family][direction.split("_to_")[0]]
        return tokenizer.convert_ids_to_tokens(tokenizer.encode(text))

    def translate(
        self,
        text: str,
        direction: str,
        beam_size: int = 1,
        num_hypotheses: int = 1,
        max_decoding_length: int = 256,
        source_tokens: Optional[List[str]] = None,
    ) -> List[CT2Hypothesis]:
        if direction not in self._translators:
            raise ValueError(f"No CTranslate2 model loaded for {direction}")
        tokenizer = self._tokenizers[direction]
        target_code = LANG_CODES[self.family][direction.split("_to_")[1]]
        tokens = source_tokens if source_tokens is not None else self.source_tokens(text, direction)
        result = self._translators[direction].translate_batch(
            [tokens],
            target_prefix=[[target_code]],
            beam_size=max(beam_size, num_hypotheses),
            num_hypotheses=num_hypotheses,
            max_decoding_length=max_decoding_length,
            return_end_token=True,
        )[0]
        hypotheses: List[CT2Hypothesis] = []
        for hyp in result.hypotheses:
            if not hyp or hyp[-1] != tokenizer.eos_token:
                # Hit max_decoding_length without EOS: never return truncated clinical text.
                continue
            body = [token for token in hyp[:-1] if token != target_code]
            text_out = tokenizer.decode(
                tokenizer.convert_tokens_to_ids(body), skip_special_tokens=True
            ).strip()
            hypotheses.append(CT2Hypothesis(text=text_out, tokens=len(hyp)))
        return hypotheses
