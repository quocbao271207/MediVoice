"""Regression tests for single-word audio uploaded at a non-native sample rate."""
import io
from math import gcd

import numpy as np
import pytest
import soundfile as sf
from scipy.signal import resample_poly

from src.web.batch import SAMPLE_RATE, decode_wav


def _wav(x, rate):
    buf = io.BytesIO()
    sf.write(buf, x, rate, format="WAV", subtype="FLOAT")
    return buf.getvalue()


@pytest.mark.parametrize("rate", [22050, 44100, 48000])
@pytest.mark.parametrize("gain", [0.25, 1.0])
def test_overshoot_preserves_shape_and_quiet_audio(rate, gain):
    x = np.zeros(rate, dtype=np.float32)
    x[rate // 4:rate // 2] = gain
    x[rate // 2:3 * rate // 4] = -gain
    g = gcd(rate, SAMPLE_RATE)
    expected = resample_poly(x, SAMPLE_RATE // g, rate // g)
    peak = float(np.max(np.abs(expected)))
    if gain == 1.0:
        assert peak > 1.0
    mono, duration = decode_wav(_wav(x, rate))
    assert mono.dtype == np.float32 and duration == 1.0
    assert np.max(np.abs(mono)) <= 1.0
    np.testing.assert_allclose(mono, expected / max(1.0, peak), atol=1e-6)


@pytest.mark.parametrize("bad", [np.nan, np.inf, 1.1])
def test_invalid_audio_is_rejected_before_resampling(bad):
    x = np.zeros(22050, dtype=np.float32)
    x[500] = bad
    with pytest.raises(ValueError, match="finite|normalized"):
        decode_wav(_wav(x, 22050))
