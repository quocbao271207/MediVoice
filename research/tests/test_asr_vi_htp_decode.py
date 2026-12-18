import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from scripts.field_testing import asr_vi_htp_decode as decode


def test_second_context_reuses_registered_qnn_plugin(monkeypatch):
    # Registering the external EP makes it visible to get_available_providers.
    # This does not turn it into the built-in provider.
    providers = ["CPUExecutionProvider"]
    plugin = SimpleNamespace(get_ep_name=lambda: "QNNExecutionProvider",
                             get_library_path=lambda: "plugin.so", get_qnn_htp_path=lambda: "htp.so")
    device = SimpleNamespace(ep_name=plugin.get_ep_name(), device=SimpleNamespace(type="npu"))
    options = [Mock(), Mock()]
    ort = SimpleNamespace(
        get_available_providers=lambda: providers, OrtHardwareDeviceType=SimpleNamespace(NPU="npu"),
        register_execution_provider_library=Mock(side_effect=lambda name, path: providers.append(name)),
        get_ep_devices=lambda: [device], SessionOptions=Mock(side_effect=options),
        InferenceSession=Mock(return_value=SimpleNamespace(get_providers=lambda: providers)),
    )
    monkeypatch.setitem(sys.modules, "onnxruntime", ort)
    monkeypatch.setitem(sys.modules, "onnxruntime_qnn", plugin)
    monkeypatch.setattr(decode.encoder, "_PLUGIN", None)
    for width in (408, 600):
        decode.encoder.session(f"encoder_f{width}.a8w8.htp_ctx.onnx", True, 1, None)
    ort.register_execution_provider_library.assert_called_once_with("QNNExecutionProvider", "plugin.so")
    for opt in options:
        opt.add_session_config_entry.assert_called_once_with("session.disable_cpu_ep_fallback", "1")
        opt.add_provider_for_devices.assert_called_once()
        assert opt.add_provider_for_devices.call_args.args[0] == [device]
        assert opt.add_provider_for_devices.call_args.args[1]["backend_path"] == "htp.so"


def test_context_graph_preserves_completed_matches_and_refunds_partial_ones():
    graph = decode.ContextGraph([[3, 4], [4, 5], [5], [3, 4]])

    def score(tokens):
        total = state = 0
        for token in tokens:
            state, bonus = graph.advance(state, token)
            total += bonus
        return total - graph.credit[state]

    assert score([3]) == score([3, 7]) == 0
    assert score([3, 4]) == 2 * decode.BONUS
    assert score([3, 4, 5, 7, 3]) == 5 * decode.BONUS


def test_completed_hotword_is_paid_once_before_next_frame_pruning():
    graph = decode.ContextGraph([[3, 4], [3, 4, 5]])
    first, first_delta = graph.advance(0, 3)
    complete, end_delta = graph.advance(first, 4)
    _, miss_delta = graph.advance(complete, 7)
    assert first_delta + end_delta == 2 * decode.BONUS
    assert miss_delta == 0.0


def test_beam_hotwords_choose_a_lower_probability_path_across_blank_frames():
    scores = np.full((3, 7), -30.0)
    scores[0, 3:5] = [6.0, 5.5]
    scores[1, 0] = 6.0
    scores[2, 5] = 6.0

    def logits(frame, paths):
        return np.tile(frame, (len(paths), 1))

    def search(phrases):
        return decode.modified_beam_search(scores, logits, decode.ContextGraph(phrases))

    assert search([]) == (3, 5)
    assert search([[4, 5]]) == (4, 5)
    assert search([[4, 5, 6]]) == (3, 5)


def test_beam_sums_alternative_alignments_of_the_same_prefix():
    # "3, blank" and "blank, 3" are individually less likely than "4, blank".
    def logits(frame, paths):
        if frame == 0:
            return np.log([[0.34, 1e-8, 1e-8, 0.30, 0.36]])
        return np.log([[1e-8, 1e-8, 1e-8, 1.0, 1e-8] if p == decode.START else
                       [1.0, 1e-8, 1e-8, 1e-8, 1e-8] for p in paths])

    assert decode.modified_beam_search([0, 1], logits, decode.ContextGraph([])) == (3,)


def test_only_one_cached_context_per_width():
    a = Path("encoder_f408.a8w8_pc.htp_ctx.onnx")
    b = Path("encoder_f600.a8w8.htp_ctx.onnx")
    assert decode.parse_contexts([b, a]) == {408: a, 600: b}
    with pytest.raises(ValueError):
        decode.parse_contexts([a, Path("encoder_f408.a8w8.htp_ctx.onnx")])
    with pytest.raises(ValueError):
        decode.parse_contexts([Path("encoder_f408.a8w8.qdq.onnx")])


@pytest.mark.parametrize("providers,error", [
    (["CPUExecutionProvider"], RuntimeError),
    (["QNNExecutionProvider"], ValueError),
])
def test_candidate_rejects_cpu_only_session_or_mislabeled_cache(monkeypatch, providers, error):
    args = SimpleNamespace(model_dir=Path("."), cpu_control=False, qnn_backend=None,
                           contexts=[Path("encoder_f408.a8w8.htp_ctx.onnx")])
    session = SimpleNamespace(get_providers=lambda: providers,
                              get_inputs=lambda: [SimpleNamespace(name="x", shape=[1, 600, 80])])
    monkeypatch.setattr(decode, "BeamDecoder", Mock())
    monkeypatch.setattr(decode.encoder, "session", Mock(return_value=session))
    with pytest.raises(error):
        decode.Candidate(args, Path("hotwords.txt"), None)


def test_choose_smallest_fitting_window_without_truncation():
    assert [decode.bucket(n, [600, 1000, 408]) for n in (408, 409, 600, 601, 1000, 1001)] == [
        408, 600, 600, 1000, 1000, None,
    ]


def test_long_clip_uses_sherpa_with_full_audio(monkeypatch):
    audio = np.ones(160160, dtype=np.float32)
    monkeypatch.setattr(decode.encoder, "fbank", lambda samples: np.empty((1001, 80)))
    candidate = decode.Candidate.__new__(decode.Candidate)
    candidate.control = False
    candidate.sessions = {1000: None}
    candidate.cpu = lambda samples: str(len(samples))
    assert candidate(audio) == ("160160", "sherpa_fallback", 1001, None)


def test_wer_counts_reference_words_across_clips_and_includes_fallback():
    rows = [
        dict(ref="Uống một viên.", cpu="uống một viên", candidate="uống viên",
             cpu_ms=100, candidate_ms=40, route="htp_f408"),
        dict(ref="Không!", cpu="không", candidate="không",
             cpu_ms=300, candidate_ms=300, route="sherpa_fallback"),
    ]
    summary = decode.summarize(rows)
    assert summary["cpu"]["wer"] == 0
    assert summary["candidate"]["wer"] == 0.25
    assert summary["same_transcript"] == 1
    assert summary["p50_saved_ms"] == 30
    assert summary["routes"] == {"htp_f408": 1, "sherpa_fallback": 1}
