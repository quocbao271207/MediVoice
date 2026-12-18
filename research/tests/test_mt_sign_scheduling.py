from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Barrier
from types import SimpleNamespace

import numpy as np
import pytest

from scripts.field_testing import benchmark_mt_sign as probe
from scripts.field_testing import build_rb3_mt_sign as builder
from scripts.field_testing import rb3_mt_sign_entry as kit


class Model:
    def __init__(self, result, sync=None):
        self.result = result
        self.sync = sync

    def run(self, names, feed):
        if self.sync is not None:
            self.sync.wait(timeout=2)
        return [self.result]


MT = np.array([[1, 2]], dtype=np.float32)
SIGN = np.array([[3, 4]], dtype=np.float32)


def test_concurrent_calls_actually_overlap():
    sync = Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        sample = probe._round(pool, True, Model(MT, sync), Model(SIGN, sync), ({}, {}), (MT, SIGN))
    assert 0 < sample["host_overlap_ms"] <= min(sample["mt_ms"], sample["vsl_ms"])
    assert sample["wall_ms"] >= max(sample["mt_ms"], sample["vsl_ms"])


def test_summary_excludes_warmups_and_keeps_serial_baselines():
    result = probe._measure(Model(MT), Model(SIGN), [({}, {})], [(MT, SIGN)], 4)
    assert result["serial"]["host_overlap_ms_p95"] == 0
    assert result["serial_over_parallel_p95"] > 0
    for mode in ("serial", "parallel"):
        assert len(result[mode]["samples"]) == 4
        assert result[mode]["wall_ms_p95"] >= result[mode]["wall_ms_p50"]


@pytest.mark.parametrize("bad", [[np.nan, 0], [0, 0], [1, 2, 3], [4, 3], [-3, -4]])
def test_rejects_invalid_or_changed_output(bad):
    with pytest.raises(ValueError):
        probe._measure(Model(MT), Model(np.array([bad])), [({}, {})], [(MT, SIGN)], 4)


def test_even_close_logits_must_keep_top_class():
    with pytest.raises(ValueError, match="drift"):
        probe._measure(Model(MT), Model(np.array([[1.01, 1]])), [({}, {})],
                       [(MT, np.array([[1, 1.01]]))], 4)


@pytest.mark.parametrize(("backend", "lib"), [("htp", "libQnnHtp.so"), ("gpu", "libQnnGpu.so")])
def test_refuses_silent_cpu_fallback(monkeypatch, backend, lib):
    class Session:
        disabled = False

        def disable_fallback(self):
            self.disabled = True

        def get_providers(self):
            assert self.disabled
            return [probe.CPU]

    def fallback(model, *, sess_options, providers, provider_options):
        assert sess_options.get_session_config_entry("session.disable_cpu_ep_fallback") == "1"
        assert providers == [probe.QNN]
        assert provider_options[0]["backend_path"] == lib
        return Session()

    monkeypatch.setattr(probe.ort, "InferenceSession", fallback)
    with pytest.raises(RuntimeError, match="fallback"):
        probe._session(b"model", backend)


def test_rejects_malformed_sign_clip(tmp_path, monkeypatch):
    fixture = tmp_path / "web/tests/fixtures/sign_parity.json"
    fixture.parent.mkdir(parents=True)
    fixture.write_text(json.dumps({"clips": [{"features": [[1, 2]]}]}), encoding="utf-8")
    monkeypatch.setattr(probe, "sample_tensor", lambda key: MT)
    with pytest.raises(ValueError, match="feature tensor"):
        probe._load_inputs(tmp_path)


def test_portable_board_preflight(tmp_path, monkeypatch):
    monkeypatch.setattr(probe.platform, "system", lambda: "Linux")
    monkeypatch.setattr(probe.platform, "machine", lambda: "aarch64")
    tree = tmp_path / "sys/firmware/devicetree/base"
    tree.mkdir(parents=True)
    (tree / "model").write_bytes(b"Qualcomm Robotics RB3gen2\0")
    (tree / "compatible").write_bytes(b"qcom,qcs6490-addons-rb3gen2\0qcom,qcm6490\0")
    assert probe._board_identity(tmp_path)["board_model"] == "Qualcomm Robotics RB3gen2"
    (tree / "compatible").write_bytes(b"other,unknown\0")
    with pytest.raises(ValueError, match="device tree"):
        probe._board_identity(tmp_path)


@pytest.mark.parametrize("failure", ["htp", "gpu", "drift", "both", "missing", None])
def test_only_valid_qnn_comparison_kept(monkeypatch, failure):
    def fake_session(model, backend, plugin=None):
        if backend != "cpu" and failure in (backend, "both"):
            raise RuntimeError("unavailable")
        if backend == "gpu" and failure == "drift":
            return Model(-SIGN)
        return Model(SIGN if model == b"vsl.onnx" else MT)

    monkeypatch.setattr(probe, "_session", fake_session)
    monkeypatch.setattr(probe, "_isolated_case", probe._run_case)
    monkeypatch.setitem(sys.modules, "onnxruntime_qnn", None)
    monkeypatch.setattr(probe, "_board_identity", lambda: {"test": True})
    providers = [probe.CPU] if failure == "missing" else [probe.CPU, probe.QNN]
    monkeypatch.setattr(probe.ort, "get_available_providers", lambda: providers)
    monkeypatch.setattr(probe, "_load_inputs", lambda app: ([({"inputs_embeds": MT}, {})], "hash"))
    monkeypatch.setattr(probe, "read_stable_regular_file", lambda model, **kw: model.name.encode())
    monkeypatch.setattr(probe, "sample_tensor", lambda key: MT)
    result = probe.benchmark(Path("app"), 4, Path("mt.qdq.onnx"), True)
    assert result["promotion_allowed"] is False
    assert result["cpu"]["serial"]["mt_ms_p95"] > 0
    assert ("htp_mt_gpu_vsl" in result) == (failure is None)
    if failure in ("missing", "both"):
        assert result["qnn_status"] == "cpu_fallback"
        assert not any(case in result for case in probe.QNN_CASES)
    elif failure:
        assert result["qnn_status"] == "partial"
        assert ("htp_mt_cpu_vsl" in result) == (failure != "htp")
        assert ("cpu_mt_gpu_vsl" in result) == (failure == "htp")
        if failure == "drift":
            assert result["qnn_failures"]["cpu_mt_gpu_vsl"]["stage"] == "inference_or_output_check"
    else:
        assert result["qnn_status"] == "completed"
        assert all(case in result for case in probe.QNN_CASES)
        assert result["htp_mt_gpu_vsl"]["serial_over_parallel_p95"] > 0


def test_qnn_plugin_registers_once_and_selects_both_devices(monkeypatch):
    observed = []
    plugin = SimpleNamespace(
        get_ep_name=lambda: probe.QNN, get_library_path=lambda: "/wheel/plugin.so",
        get_qnn_htp_path=lambda: "/wheel/htp.so", get_qnn_gpu_path=lambda: "/wheel/gpu.so",
        __version__="2.7.0",
    )
    hardware = SimpleNamespace(NPU="npu", GPU="gpu")
    devices = [
        SimpleNamespace(ep_name=ep, device=SimpleNamespace(type=kind))
        for ep, kind in [(probe.QNN, "npu"), (probe.QNN, "gpu"), ("OtherEP", "gpu")]
    ]

    class Options:
        def add_session_config_entry(self, key, value):
            pass

        def add_free_dimension_override_by_name(self, key, value):
            pass

        def add_provider_for_devices(self, selected, config):
            device, = selected
            observed.append((device.device.type, config["backend_path"]))

    class PluginSession(Model):
        def disable_fallback(self):
            pass

        def get_providers(self):
            return [probe.QNN]

    monkeypatch.setitem(sys.modules, "onnxruntime_qnn", plugin)
    monkeypatch.setattr(probe.ort, "get_available_providers", lambda: [probe.CPU])
    monkeypatch.setattr(probe.ort, "OrtHardwareDeviceType", hardware, raising=False)
    monkeypatch.setattr(probe.ort, "get_ep_devices", lambda: devices, raising=False)
    monkeypatch.setattr(probe.ort, "register_execution_provider_library",
                        lambda name, path: observed.append((name, path)), raising=False)
    monkeypatch.setattr(probe.ort, "unregister_execution_provider_library", observed.append, raising=False)
    monkeypatch.setattr(probe.ort, "SessionOptions", Options)
    monkeypatch.setattr(probe.ort, "InferenceSession",
                        lambda model, sess_options: PluginSession(MT if model == b"mt" else SIGN))
    result, failure = probe._run_case("htp_mt_gpu_vsl", b"mt", b"sign", [({}, {})], [(MT, SIGN)], 4)
    assert failure is None and result["qnn_ep"] == "plugin 2.7.0"
    assert observed == [
        (probe.QNN, "/wheel/plugin.so"), ("npu", "/wheel/htp.so"), ("gpu", "/wheel/gpu.so"), probe.QNN,
    ]


def test_portable_kit_excludes_unrelated_data_and_checks_files_before_imports(monkeypatch):
    # Keep the deeply nested ONNX fixture below Windows MAX_PATH on sandboxed machines.
    with tempfile.TemporaryDirectory() as folder:
        _check_portable_bundle(Path(folder), monkeypatch)


def _check_portable_bundle(tmp_path, monkeypatch):
    source = tmp_path / "source"
    target = tmp_path / "portable"
    for name in (*kit.LIBRARIES, *kit.TENSORS, kit.QDQ, kit.VSL):
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    (source / "unrelated.txt").write_text("unused")
    monkeypatch.setattr(builder, "ROOT", source)
    monkeypatch.setattr(builder, "_load_inputs", lambda app: ([({}, {"x": SIGN})], "hash"))
    monkeypatch.setattr(builder, "sample_tensor", lambda key: MT)
    builder.build(source, target)
    with pytest.raises(FileExistsError):
        builder.build(source, target)
    assert {p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file()} == {
        *kit.FILES, "SHA256SUMS"
    }
    command = [sys.executable, "-I", "-S", str(target / "run.py"), "--verify-only"]
    subprocess.run(command, cwd=tmp_path, check=True)
    (target / kit.QDQ).write_bytes(b"changed")
    failed = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True)
    assert failed.returncode != 0 and "checksum mismatch" in failed.stderr
