import hashlib
import io
import json
import tarfile
from pathlib import Path

import pytest

from scripts.field_testing import build_rb3_final as build
from scripts.field_testing import rb3_start as start


def test_two_parts_verify_extract_and_preserve_previous_install(tmp_path):
    source = tmp_path / "file"
    source.write_bytes(b"sample")
    sums = []
    for i, name in enumerate(start.BASE_PARTS):
        build.archive(tmp_path / name, [(source, f"models/test{i}")])
        sums.append(f"{hashlib.sha256((tmp_path / name).read_bytes()).hexdigest()}  {name}\n")
    (tmp_path / "SHA256SUMS").write_text("".join(sums), encoding="ascii")
    start.verify(tmp_path, start.BASE_PARTS)
    dest = tmp_path / "installed"
    start.unpack(tmp_path, start.BASE_PARTS, dest)
    assert [p.read_bytes() for p in sorted((dest / "models").iterdir())] == [b"sample"] * 2
    with pytest.raises(FileExistsError):
        start.unpack(tmp_path, start.BASE_PARTS, dest)
    (tmp_path / "base2.tar").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="SHA-256"):
        start.verify(tmp_path, start.BASE_PARTS)


@pytest.mark.parametrize("name", ["../escape", "/absolute", "C:/file", "folder\\escape", "link"])
def test_archive_rejects_unsafe_names_and_symlinks(tmp_path, name):
    with tarfile.open(tmp_path / "bad.tar", "w") as archive:
        item = tarfile.TarInfo(name)
        if name == "link":
            item.type = tarfile.SYMTYPE
            item.linkname = "../escape"
        archive.addfile(item, io.BytesIO(b""))
    dest = tmp_path / "bad"
    with pytest.raises(ValueError):
        start.unpack(tmp_path, ["bad.tar"], dest)
    assert not dest.exists()


def test_overlay_omits_patient_records_and_caches(tmp_path):
    for name in ("health_station.sqlite3", "real_photos.jsonl", ".cache/anything", "samples/synth.jpg"):
        path = tmp_path / "data/health" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    assert [name for _, name in build.collect(tmp_path, ("data/health",))] == ["data/health/samples/synth.jpg"]
    assert not any(Path(p).parts[:2] == ("data", "health") for p in build.OVERLAY)


def test_partial_probe_report_does_not_invent_accelerator_results():
    example = dict(wall_ms_p50=8, wall_ms_p95=10, vsl_ms_p95=6)
    probe = dict(qnn_status="partial", runs_per_mode=4, cpu=dict(serial=example, parallel=example),
                 qnn_failures={"cpu_mt_gpu_vsl": {"stage": "gpu_init"}})
    report = start.report_text(dict(mode="quick", steps={"probe": 2}, probe=probe))
    assert "CPU / CPU" in report and "gpu_init" in report
    assert "NPU / GPU" not in report


def test_speech_samples_keep_denominators_without_text_or_small_sample_p95(tmp_path):
    path = tmp_path / "smoke/stamp/turns.jsonl"
    path.parent.mkdir(parents=True)
    row = dict(direction="vi_to_en", output="private", machine_turn_ms=410, tts_first_audio_ms=120)
    path.write_text(json.dumps(row) + "\n" + json.dumps(dict(row, output="")), encoding="utf-8")
    assert start.speech_results(tmp_path, "smoke") == {
        "vi_to_en": dict(rows=2, valid=1, p50=410, p95=None)
    }
    pair = tmp_path / "pairs/vi-zh/items_zh-vi.jsonl"
    pair.parent.mkdir(parents=True)
    pair.write_text("".join(json.dumps(dict(asr_ms=10, mt_ms=50, tts_first_ms=i, tts_audio_s=2))
                            + "\n" for i in range(1, 101)), encoding="utf-8")
    assert start.speech_results(tmp_path, "pairs") == {
        "zh-vi": dict(rows=100, valid=100, p50=110.5, p95=155.1)
    }
