"""Short-turn latency. No microphone, model downloads or real patient input."""
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from src.desktop import pipeline_client as pc
from src.pipeline.ct2_translator import CT2Translator
from src.web.backend import WebBackend


def test_warm_up_matches_both_real_decode_paths(monkeypatch):
    monkeypatch.setattr(pc, "VINAI_NUM_BEAMS", 5)
    tr = Mock()
    tokens = ["t1", "t2", "t3"]
    tr.source_tokens.return_value = tokens
    pc._warm_vinai(tr)
    assert tr.translate.call_args_list == [
        call(text, direction, beam_size=5, num_hypotheses=5,
             max_decoding_length=pc.max_new_tokens_for([tokens]), source_tokens=tokens)
        for text, direction in (("Xin chào.", "vi_to_en"), ("Hello.", "en_to_vi"))
    ]


def test_only_restore_after_trim_and_when_ram_recovers():
    state = pc._VinaiWorkingSet()
    assert not state.should_refresh(2250, 3500, 0)
    assert not state.should_refresh(2200, 3500, 5)
    assert not state.should_refresh(580, 980, 10)
    assert state.should_refresh(580, 3000, 15)
    assert not state.should_refresh(580, 3000, 20)
    assert not state.should_refresh(1010, 3000, 25)
    assert not state.should_refresh(510, 3100, 35)
    assert state.should_refresh(510, 3100, 76)
    assert not state.should_refresh(510, 3100, 150)


@pytest.mark.parametrize("direction, prefix", [("vi_to_en", "en_XX"), ("en_to_vi", "vi_VN")])
def test_restore_executes_decoder_even_on_repeat_without_polluting_cache(direction, prefix):
    ct = CT2Translator("mbart_directional", {direction: "unused"})
    ct.source_tokens = Mock(return_value=["test"])
    model = Mock()
    ct._translators[direction] = model
    ct.touch_weights(direction, beam_size=5)
    ct.touch_weights(direction, beam_size=5)
    assert model.translate_batch.call_count == 2
    model.translate_batch.assert_called_with([["test"]], target_prefix=[[prefix]], beam_size=5,
                                            num_hypotheses=1, max_decoding_length=3)
    assert not ct._repeat and not ct.repeat_hits


def test_residency_check_never_loads_an_inactive_model():
    client = pc.SubprocessPipelineClient()
    client._write_stdin = Mock(return_value=True)
    assert not client.check_vinai_residency("vi_to_en")
    client.model_states["vinai_ct2"] = "READY"
    client.language_pair = ("vi", "ko")
    assert not client.check_vinai_residency("vi_to_ko")
    client.language_pair = ("vi", "en")
    client._active_request_id = 1
    assert not client.check_vinai_residency("vi_to_en")
    client._active_request_id = None
    assert client.check_vinai_residency("en_to_vi")
    client._write_stdin.assert_called_once_with({"cmd": "check_vinai_residency", "direction": "en_to_vi"})


def test_no_background_decoding_during_capture_or_playback():
    c = Mock()
    c.state = SimpleNamespace(stage="IDLE", direction="vi_to_en", effective_mt_tier="vinai_ct2")
    c.speaking.is_set.return_value = False
    backend = SimpleNamespace(controller=c, wants_fast_ticks=Mock(return_value=True),
                              guard=SimpleNamespace(owner=None))
    WebBackend._check_idle_translator(backend)
    backend.wants_fast_ticks.return_value = False
    c.speaking.is_set.return_value = True
    WebBackend._check_idle_translator(backend)
    c.speaking.is_set.return_value = False
    c.state.stage = "TRANSLATING_MT"
    WebBackend._check_idle_translator(backend)
    c.state.stage = "IDLE"
    backend.guard.owner = "batch"
    WebBackend._check_idle_translator(backend)
    backend.guard.owner = None
    WebBackend._check_idle_translator(backend)
    c.client.check_vinai_residency.assert_called_once_with("vi_to_en")
