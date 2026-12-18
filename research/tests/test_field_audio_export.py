import csv
import io
import wave
from zipfile import ZipFile

import pytest

from scripts.field_testing.windows_eval.src.eval.export_audio import export_session


def put_wav(path, sample):
    path.parent.mkdir(exist_ok=True)
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", ""))
        stream.writeframes(sample.to_bytes(2, "little") * 64)


@pytest.mark.parametrize("translated_folder,origin", [("output_audio", "microphone"), ("audio", "manifest")])
def test_export_preserves_both_audio_sources_and_failed_turn(tmp_path, translated_folder, origin):
    put_wav(tmp_path / "input_audio" / "A.wav", 42)
    put_wav(tmp_path / translated_folder / "A.wav", 75)
    put_wav(tmp_path / "input_audio" / "B.wav", 52)
    (tmp_path / "result.csv").write_text("id,status\nA,ok\nB,timeout\n", encoding="utf-8")
    (tmp_path / "log.txt").write_text("operator log", encoding="utf-8")
    dest = tmp_path / "pack.zip"
    assert export_session(tmp_path, dest) == dest
    with ZipFile(dest) as archive:
        assert archive.testzip() is None
        rows = list(csv.DictReader(io.StringIO(archive.read("audio_index.csv").decode())))
        assert rows[0] == dict(id="A", status="ok", input_source=origin,
                               input_file="input_audio/A.wav", output_file="output_audio/A.wav")
        assert rows[1]["output_file"] == ""
        assert archive.read(rows[0]["input_file"]) == (tmp_path / "input_audio" / "A.wav").read_bytes()
        assert archive.read(rows[0]["output_file"]) == (tmp_path / translated_folder / "A.wav").read_bytes()
    with pytest.raises(FileExistsError):
        export_session(tmp_path, dest)


@pytest.mark.parametrize("rows", ["A,ok", "../A,error", "A,error\na,error"])
def test_incomplete_or_ambiguous_session_does_not_create_export(tmp_path, rows):
    (tmp_path / "result.csv").write_text(f"id,status\n{rows}\n", encoding="utf-8")
    (tmp_path / "log.txt").touch()
    dest = tmp_path / "pack.zip"
    with pytest.raises(ValueError):
        export_session(tmp_path, dest)
    assert not dest.exists()


def test_export_keeps_unicode_manifest_id(tmp_path):
    rid = "Câu số 1"
    for sub in ("input_audio", "audio"):
        put_wav(tmp_path / sub / (rid + ".wav"), 11)
    (tmp_path / "result.csv").write_text(f"id,status\n{rid},ok\n", encoding="utf-8")
    (tmp_path / "log.txt").touch()
    with ZipFile(export_session(tmp_path, tmp_path / "phan-thu.zip")) as archive:
        assert f"output_audio/{rid}.wav" in archive.namelist()
