import json
import os
from pathlib import Path

import pytest

from scripts.field_testing import rb3_app as app


def put(path: Path, text="fixture"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def kit(tmp_path_factory, monkeypatch):
    # Leave room for spellings of the full manifest names under Windows MAX_PATH.
    root = tmp_path_factory.mktemp("rb3")
    base, overlay = root / "installed kit", root / "extra/overlay"
    for name in (
        ".venv/bin/python", ".venv-tts/bin/python", "board/_env.sh", "board/device_report.py",
        "models/tts/vi_VN-vais1000-medium.onnx", "models/tts/vi_VN-vais1000-medium.onnx.json",
        "models/tts/vieneu_hf/voice", "models/asr/vad", "models/mt/ct2/vinai-vi2en-v2-int8/model.bin",
        "models/mt/ct2/vinai-en2vi-v2-int8/model.bin", "data/phase3_sample/vi_to_en_samples_100.jsonl",
        "data/phase3_sample/en_to_vi_samples_100_official.jsonl", "data/phase3_sample/vi_ko/samples.jsonl",
        "data/phase3_sample/vi_ko/Kor_voice/sample.wav", "logs/web/settings.json", "data/health/patient.sqlite3",
    ):
        put(base / name)
    for name in (
        *app.WEB_ASSETS, "medivoice_desktop_app.py", "configs/pairs.yaml", "src/desktop/pipeline_client.py",
        "scripts/vieneu_tts_server.py", "scripts/benchmark_btc_samples.py", "scripts/exp_tts_speed.py",
        "scripts/eval_pairs.py", "sacrebleu/models/flores200sacrebleuspm",
    ):
        put(overlay / name)
    put(overlay / "configs/pipeline_config.yaml",
        'tts:\n  vi:\n    engine: "vieneu"\n  en:\n    female: "models/tts/en_GB-cori-medium.onnx"\n')
    links = {}
    original = app._link

    def record_link(source, target):
        assert source.is_dir() and not target.exists()
        links[target] = source
        if os.name != "nt":  # Windows can require admin to create a symbolic link
            original(source, target)
            assert target.resolve() == source

    monkeypatch.setattr(app, "_link", record_link)
    return base, overlay, links


def test_web_takes_only_new_config_and_isolated_data(kit, tmp_path):
    base, overlay, links = kit
    dest = tmp_path / "session/app"
    run, commands = app.prepare(base, overlay, "web", True, dest)
    assert commands == [["-m", "src.web", "--port", "8765"]]
    assert run == dest
    assert links[run / "models/asr"] == base / "models/asr"
    assert links[run / "models/sign"] == overlay / "models/sign"
    assert run / ".venv-tts" not in links and run / "data" not in links
    assert not (run / "logs").exists() and not (run / "data/health").exists()
    assert '"piper"' in (run / "configs/pipeline_config.yaml").read_text()
    assert '"vieneu"' in (overlay / "configs/pipeline_config.yaml").read_text()
    with pytest.raises(FileExistsError):
        app.prepare(base, overlay, "web", True, dest)
    with pytest.raises(ValueError):
        app.prepare(base, overlay, "smoke", False, base / "inside")
    assert not (base / "inside").exists()


@pytest.mark.parametrize("lang", ["vsl", "asl"])
def test_web_requires_basic_models_even_if_full_models_exist(kit, lang):
    base, overlay, _ = kit
    path = overlay / f"models/sign/{lang}_basic.onnx"
    path.rename(path.with_name(f"{lang}.onnx"))
    with pytest.raises(FileNotFoundError, match=f"{lang}_basic"):
        app.prepare(base, overlay, "web", True)


def test_pairs_are_sequential_with_private_indexes_and_local_tokenizer(kit):
    base, overlay, links = kit
    run, commands = app.prepare(base, overlay, "pairs", False)
    assert [c[2:4] for c in commands] == [["vi-zh", "zh-vi"], ["vi-ko", "ko-vi"]]
    assert all("--tts-n" in c and "--vi-asr" in c and "fast" in c for c in commands)
    index = "data/phase3_sample/vi_ko/samples.jsonl"
    put(run / index, "regenerated")
    assert (base / index).read_text() == "fixture"
    assert run / "data/phase3_sample/vi_ko/Kor_voice" in links
    assert links[run / "sacrebleu"] == overlay / "sacrebleu"
    assert app.environment(run, "pairs")["SACREBLEU"] == str(run / "sacrebleu")
    (overlay / "sacrebleu/models/flores200sacrebleuspm").write_bytes(b"")
    with pytest.raises(FileNotFoundError, match="flores200"):
        app.prepare(base, overlay, "pairs", False)


def test_voices_and_smoke_honor_available_backends(kit):
    base, overlay, links = kit
    run, commands = app.prepare(base, overlay, "voices", False)
    assert commands[0][3:6] == ["vi-piper", "vi-supertonic", "vieneu"]
    assert run / ".venv-tts" in links
    (base / ".venv-tts").rename(base / "offline")
    run, commands = app.prepare(base, overlay, "smoke", False)
    assert commands[0][0] == "scripts/benchmark_btc_samples.py" and "piper" in commands[0]
    assert run / ".venv-tts" not in links
    assert app.environment(run, "smoke")["MEDIVOICE_MUTE_AUDIO"] == "1"


def test_clean_environment_uses_private_temporary_audio(tmp_path, monkeypatch):
    for name in ("MEDIVOICE_WEB_LAN", "MEDIVOICE_WEB_FAKE", "MEDIVOICE_WEB_MIC_REPLAY",
                 "MEDIVOICE_AUDIO_LOG", "MEDIVOICE_LOG_TEXT", "PYTHONPATH", "BASH_ENV"):
        monkeypatch.setenv(name, "1")
    env = app.environment(tmp_path, "web")
    assert env["MEDIVOICE_WEB_LAN"] == env["MEDIVOICE_WEB_FAKE"] == "0"
    assert env["MEDIVOICE_AUDIO_LOG"] == env["MEDIVOICE_LOG_TEXT"] == "0"
    assert env["TMPDIR"] == str(tmp_path / "tmp")
    assert "MEDIVOICE_WEB_MIC_REPLAY" not in env and "BASH_ENV" not in env and "PYTHONPATH" not in env


def test_busy_board_does_not_get_another_worker(tmp_path):
    put(tmp_path / "128/cmdline", "python\0script.py\0")
    app.check_idle(tmp_path)
    put(tmp_path / "129/cmdline", "python\0-m\0src.web\0")
    with pytest.raises(RuntimeError, match="129"):
        app.check_idle(tmp_path)


def test_smoke_requires_audio_for_both_directions(tmp_path):
    path = tmp_path / "smoke/stamp/turns.jsonl"
    turns = [dict(direction=d, asr_text="test", output="ok", tts_first_audio_ms=10.0, safety_passed=True)
             for d in ["vi_to_en", "en_to_vi"] * 2]
    put(path, "\n".join(map(json.dumps, turns)))
    app.check_result(tmp_path, "smoke")
    turns[-1]["tts_first_audio_ms"] = None
    put(path, "\n".join(map(json.dumps, turns)))
    with pytest.raises(ValueError, match="ASR"):
        app.check_result(tmp_path, "smoke")
