"""Fixed Marian input and reference shared by host quantization and the board probe."""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np

from src.utils.bounded_file import read_stable_regular_file


EXPORT = Path(__file__).resolve().parents[2] / "models/aihub/mt_exports/marian_vi2en"
STEM = "marian_vi2en_encoder_seq64"
SAMPLE_SHAPE = (1, 64, 512)
MODEL_CAP = 128 * 1024 * 1024


def sample_tensor(suffix: str) -> np.ndarray:
    payload = read_stable_regular_file(
        EXPORT / f"{STEM}_sample_{suffix}.npy", maximum_bytes=256 * 1024, label="Marian fixture"
    )
    array = np.load(io.BytesIO(payload), allow_pickle=False)
    if (not isinstance(array, np.ndarray) or array.shape != SAMPLE_SHAPE
            or array.dtype != np.float32 or not np.isfinite(array).all()):
        raise ValueError("Invalid Marian fixture")
    return array
