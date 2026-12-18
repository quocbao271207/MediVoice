import csv

import numpy as np
import pytest
import sounddevice as sd
import soundfile as sf

from scripts.field_testing.windows_eval.src.eval import field_audio, ovac_eval


def tone(hz, rate, seconds):
    return (0.3 * np.sin(2 * np.pi * hz * np.arange(int(rate * seconds)) / rate)).astype("float32")


class ModelDouble:
    def __init__(self, log):
        pass

    def start(self):
        pass

    def supported(self, pair):
        return True

    def use_pair(self, pair):
        pass

    def asr(self, audio, lang, deadline, trace):
        return "Xin chào."

    def mt(self, text, src, tgt, deadline, trace):
        return "Hello."

    def tts(self, text, tgt, deadline, trace):
        return tone(660, 22050, 0.25), 22050

    def close(self):
        pass


def rows(session):
    with (session / "result.csv").open(encoding="utf8", newline="") as file:
        return list(csv.DictReader(file))


def answer(monkeypatch, responses):
    commands = iter(responses)
    monkeypatch.setattr("builtins.input", lambda prompt: next(commands))


def test_live_input_output_and_playback_are_paired(monkeypatch, tmp_path):
    mic = tone(240, 16000, 15)

    class InputStream:
        def __init__(self, callback, **options):
            self.callback = callback
            assert options["samplerate"] == 16000 and options["channels"] == 1

        def start(self):
            for offset in range(0, mic.size, 1024):
                chunk = mic[offset:offset + 1024, None]
                self.callback(chunk, chunk.size, None, None)

        def stop(self):
            pass

        def close(self):
            pass

    played = []
    monkeypatch.setattr(sd, "InputStream", InputStream)
    monkeypatch.setattr(sd, "play", lambda audio, sr: played.append((audio, sr)))
    monkeypatch.setattr(sd, "wait", lambda: None)
    monkeypatch.delenv("MEDIVOICE_MUTE_AUDIO", raising=False)
    monkeypatch.setattr(ovac_eval, "Pipeline", ModelDouble)
    answer(monkeypatch, ["", "q"])
    assert ovac_eval.main(["--mic", str(tmp_path), "vi2en"]) == 0
    session, = tmp_path.iterdir()
    record, = rows(session)
    assert (record["id"], record["status"], record["output_text"]) == ("MIC_0001", "ok", "Hello.")
    source, sr_in = sf.read(str(session / "input_audio/MIC_0001.wav"))
    output, sr_out = sf.read(str(session / "output_audio/MIC_0001.wav"), dtype="float32")
    assert sr_in == 16000 and sr_out == 22050
    np.testing.assert_allclose(source, mic, atol=1 / 32768)
    expected, _, _ = ovac_eval.normalise(tone(660, 22050, 0.25), 22050)
    np.testing.assert_allclose(output, expected, atol=1 / 32768)
    assert len(played) == 1 and played[0][1] == sr_out
    np.testing.assert_array_equal(played[0][0], output)


def test_live_failures_and_repeat_sessions(monkeypatch, tmp_path):
    monkeypatch.setattr(ovac_eval, "Pipeline", ModelDouble)
    captures = [OSError("device unavailable"), tone(150, 16000, 0.4)]

    def capture():
        entry = captures.pop(0)
        if isinstance(entry, Exception):
            raise entry
        return entry

    def fail_tts(*_):
        raise ovac_eval.SentenceError("error", "TTS unavailable")

    monkeypatch.setattr(field_audio, "capture_microphone", capture)
    monkeypatch.setattr(ModelDouble, "tts", fail_tts)
    answer(monkeypatch, ["", "en2vi", "", "q", "q"])
    assert ovac_eval.run_microphone(tmp_path, "vi2en") == 0
    session, = tmp_path.iterdir()
    result = rows(session)
    assert [r["status"] for r in result] == ["error", "error"]
    assert result[1]["output_text"] == "Hello."
    assert [p.name for p in (session / "input_audio").iterdir()] == ["MIC_0002.wav"]
    assert not list((session / "output_audio").iterdir())
    assert "microphone en2vi" in (session / "log.txt").read_text(encoding="utf8")
    assert ovac_eval.run_microphone(tmp_path, "vi2en") == 0
    assert len(list(tmp_path.iterdir())) == 2 and rows(session) == result


def test_batch_archives_source_bytes_and_resumes(monkeypatch, tmp_path):
    monkeypatch.setattr(ovac_eval, "Pipeline", ModelDouble)
    source = tmp_path / "src"
    source.mkdir()
    output = tmp_path / "result"
    mono = tone(200, 32000, 0.5)
    sf.write(str(source / "A.wav"), np.stack([mono, 0.6 * mono], axis=1), 32000, subtype="PCM_24")
    (source / "bad.wav").write_bytes(b"invalid")
    (source / "manifest.csv").write_text(
        "id,audio,direction\nA,A.wav,vi2en\nB,A.wav,en2fr\nC,bad.wav,en2vi\n", encoding="utf8")
    assert ovac_eval.run(source, output) == 0
    original = (source / "A.wav").read_bytes()
    assert (output / "input_audio/A.wav").read_bytes() == (output / "input_audio/B.wav").read_bytes() == original
    assert set(p.name for p in (output / "audio").iterdir()) == {"A.wav"}
    assert not (output / "input_audio/C.wav").exists()
    assert [r["status"] for r in rows(output)] == ["ok", "unsupported", "error"]
    (source / "A.wav").write_bytes(b"modified after evaluation")
    assert ovac_eval.run(source, output) == 0
    assert (output / "input_audio/A.wav").read_bytes() == original
    assert len(rows(output)) == 3


def test_batch_accepts_mp3_named_wav(monkeypatch, tmp_path):
    if "MP3" not in sf.available_formats():
        pytest.skip("libsndfile built without MP3")
    monkeypatch.setattr(ovac_eval, "Pipeline", ModelDouble)
    source, output = tmp_path / "src", tmp_path / "result"
    source.mkdir()
    sf.write(str(source / "A.wav"), tone(200, 24000, 1.0), 24000, format="MP3")
    (source / "manifest.csv").write_text("id,audio,direction\nA,A.wav,zh2vi\n", encoding="utf8")
    assert ovac_eval.run(source, output) == 0
    assert [r["status"] for r in rows(output)] == ["ok"]
    assert (output / "input_audio/A.wav").read_bytes() == (source / "A.wav").read_bytes()


@pytest.mark.parametrize("manifest", [
    "../escape,x.wav,vi2en", "CON,x.wav,vi2en", "A,../secret.wav,en2vi",
    "A,x.wav,en2vi\na,y.wav,vi2en",
])
def test_invalid_manifest_preserves_output(manifest, tmp_path):
    source, output = tmp_path / "src", tmp_path / "output"
    source.mkdir()
    output.mkdir()
    (source / "manifest.csv").write_text("id,audio,direction\n" + manifest + "\n", encoding="utf8")
    marker = output / "previous.txt"
    marker.write_text("previous")
    assert ovac_eval.run(source, output) == 3
    assert marker.read_text() == "previous"


def test_output_cannot_clear_audio_source(tmp_path):
    source = tmp_path / "input"
    audio = source / "audio"
    audio.mkdir(parents=True)
    (source / "manifest.csv").write_text("id,audio,direction\nA,audio/A.wav,en2vi\n", encoding="utf8")
    (audio / "A.wav").write_bytes(b"original")
    assert ovac_eval.run(source, audio) == 2
    assert (audio / "A.wav").read_bytes() == b"original"


def test_web_session_download_and_device_guard(tmp_path, monkeypatch):
    import io
    from contextlib import nullcontext
    from types import SimpleNamespace
    from zipfile import ZipFile

    fastapi = pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from fastapi.responses import HTMLResponse
    from scripts.field_testing.windows_eval.src.web import eval_audio_routes as routes

    controller = SimpleNamespace(language_pair=("vi", "en"), state=SimpleNamespace(stage="IDLE"), client=object())
    backend = SimpleNamespace(project_root=tmp_path, fake=False, mic_replay=None, controller=controller,
                              guard=SimpleNamespace(hold=lambda owner: nullcontext()))
    model = ModelDouble(None)
    app = fastapi.FastAPI()
    routes.register_audio_eval(app, lambda: backend)
    app.get("/")(lambda: HTMLResponse("<html><body>app</body></html>"))
    monkeypatch.setattr(routes.ev, "Pipeline", lambda log, client: model)
    monkeypatch.setattr(routes.ev.field_audio, "capture_microphone", lambda stop: tone(220, 16000, 0.5))
    monkeypatch.setenv("MEDIVOICE_MUTE_AUDIO", "1")
    headers = {"X-MediVoice-Eval": "1"}
    with TestClient(app) as client:
        assert "/api/eval-audio/nav.js" in client.get("/").text
        assert "Log âm thanh" in client.get("/eval-audio").text
        assert client.post("/api/eval-audio/session").status_code == 403
        assert client.post("/api/eval-audio/session", headers={**headers, "Origin": "https://elsewhere.invalid"}).status_code == 403
        response = client.post("/api/eval-audio/session", headers=headers)
        name = response.json()["session"]
        params = {"session": name, "direction": "en2vi"}
        backend.mic_replay = "fixture"
        assert client.post("/api/eval-audio/turn", params=params, headers=headers).status_code == 409
        backend.mic_replay = None
        response = client.post("/api/eval-audio/turn", params=params, headers=headers)
        assert response.status_code == 200, response.text
        result, = response.json()["turns"]
        assert result["status"] == "ok" and result["input"] and result["output"]
        params = {"session": name, "turn": result["id"]}
        source = client.get("/api/eval-audio/wav", params={**params, "source": "input"})
        target = client.get("/api/eval-audio/wav", params={**params, "source": "output"})
        assert source.status_code == target.status_code == 200 and source.content != target.content
        download = client.get("/api/eval-audio/export", params={"session": name})
        assert download.status_code == 200, download.text if download.is_error else ""
        with ZipFile(io.BytesIO(download.content)) as archive:
            assert archive.read("input_audio/MIC_0001.wav") == source.content
            assert archive.read("output_audio/MIC_0001.wav") == target.content
