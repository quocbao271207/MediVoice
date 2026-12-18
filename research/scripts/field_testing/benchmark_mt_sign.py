"""Compare serial and concurrent Marian + VSL inference. No camera, audio or network."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import multiprocessing
from pathlib import Path
import platform
import sys
from threading import Barrier
from time import perf_counter_ns

import numpy as np
import onnxruntime as ort

from scripts.field_testing.marian_fixture import EXPORT, MODEL_CAP, STEM, sample_tensor
from src.pipeline.durable_json import write_durable_json_exclusive
from src.pipeline.stable_json import read_stable_json_mapping
from src.utils.bounded_file import read_stable_regular_file


CPU = "CPUExecutionProvider"
QNN = "QNNExecutionProvider"
WARMUPS = 4
QNN_CASES = ("htp_mt_cpu_vsl", "cpu_mt_gpu_vsl", "htp_mt_gpu_vsl")


def _board_identity(root: Path = Path("/")) -> dict:
    """Lightweight target check for the portable probe, separate from release evidence."""
    if platform.system() != "Linux" or platform.machine().lower() not in {"aarch64", "arm64"}:
        raise RuntimeError("Expected an ARM64 Linux board")
    tree = root / "proc/device-tree"
    if not tree.is_dir():
        tree = root / "sys/firmware/devicetree/base"
    model = (tree / "model").read_text(encoding="utf-8").rstrip("\0\n")
    compatible = (tree / "compatible").read_text(encoding="utf-8").strip("\0\n").split("\0")
    if not any(value.startswith("qcom,") and ("qcs6490" in value or "rb3gen2" in value)
               for value in compatible):
        raise ValueError("Unexpected device tree")
    soc_file = root / "sys/devices/soc0/soc_id"
    return {
        "board_model": model, "device_tree_compatible": compatible,
        "soc_id": soc_file.read_text().strip() if soc_file.is_file() else None,
        "kernel_release": platform.release(),
    }


def _session(model: bytes, backend: str, plugin=None):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.add_free_dimension_override_by_name("n", 1)
    provider = CPU if backend == "cpu" else QNN
    config = {}
    if provider == QNN:
        options.add_session_config_entry("session.disable_cpu_ep_fallback", "1")
        config["backend_path"] = {"htp": "libQnnHtp.so", "gpu": "libQnnGpu.so"}[backend]
        if backend == "htp":
            config["offload_graph_io_quantization"] = "0"
    if plugin is not None and provider == QNN:
        accelerator = ort.OrtHardwareDeviceType.NPU if backend == "htp" else ort.OrtHardwareDeviceType.GPU
        devices = [
            ep for ep in ort.get_ep_devices()
            if ep.ep_name == plugin.get_ep_name() and ep.device.type == accelerator
        ]
        if not devices:
            raise RuntimeError(f"No {backend} device registered by the QNN plugin")
        config["backend_path"] = (
            plugin.get_qnn_htp_path() if backend == "htp" else plugin.get_qnn_gpu_path()
        )
        options.add_provider_for_devices(devices, config)
        session = ort.InferenceSession(model, sess_options=options)
    else:
        session = ort.InferenceSession(
            model, sess_options=options, providers=[provider], provider_options=[config]
        )
    session.disable_fallback()
    # ORT always appends CPUExecutionProvider to the list, even with CPU fallback disabled; a
    # QNN session that opened with session.disable_cpu_ep_fallback=1 has every node on QNN
    # (RB3 14/12/2026: Marian W8A8 on HTP opened and ran in 1.88 ms while the old exact-list
    # check reported "fallback detected").
    providers = session.get_providers()
    if not providers or providers[0] != provider or any(p not in (provider, CPU) for p in providers):
        raise RuntimeError(f"{backend} provider unavailable or fallback detected: {providers}")
    return session


def _cosine(left: np.ndarray, right: np.ndarray) -> float:
    if left.shape != right.shape or not np.isfinite(left).all() or not np.isfinite(right).all():
        raise ValueError("Unexpected output shape or non-finite prediction")
    a, b = left.ravel().astype(np.float64), right.ravel().astype(np.float64)
    norm = np.sqrt((a * a).sum() * (b * b).sum())
    if not norm:
        raise ValueError("Zero output")
    return float(np.clip((a * b).sum() / norm, -1, 1))


@dataclass
class Inference:
    start: int
    end: int
    output: np.ndarray


def _infer(session, feed, barrier=None) -> Inference:
    if barrier is not None:
        barrier.wait(timeout=5)
    start = perf_counter_ns()
    output, = session.run(None, feed)
    return Inference(start, perf_counter_ns(), output)


def _round(pool, parallel: bool, mt, sign, inputs, reference) -> dict:
    start = perf_counter_ns()
    if parallel:
        barrier = Barrier(2)
        first = pool.submit(_infer, mt, inputs[0], barrier)
        second = pool.submit(_infer, sign, inputs[1], barrier)
        a, b = first.result(), second.result()
    else:
        a = _infer(mt, inputs[0])
        b = _infer(sign, inputs[1])
    elapsed = perf_counter_ns() - start
    # Validation is outside the measured window and covers every result.
    mt_similarity = _cosine(a.output, reference[0])
    sign_similarity = _cosine(b.output, reference[1])
    if (min(mt_similarity, sign_similarity) < 0.99
            or b.output.argmax() != reference[1].argmax()):
        raise ValueError("Output drift against same-model CPU reference")
    return {
        "wall_ms": elapsed / 1e6,
        "mt_ms": (a.end - a.start) / 1e6,
        "vsl_ms": (b.end - b.start) / 1e6,
        "host_overlap_ms": max(0, min(a.end, b.end) - max(a.start, b.start)) / 1e6,
        "mt_cosine": mt_similarity,
        "vsl_cosine": sign_similarity,
    }


def _measure(mt, sign, inputs, references, runs: int) -> dict:
    rows = {"serial": [], "parallel": []}
    with ThreadPoolExecutor(max_workers=2) as pool:
        for index in range(-WARMUPS, runs):
            clip_index = index % len(inputs)
            # Alternate order to reduce bias from warm-up and thermal drift.
            for parallel in ((True, False) if index % 2 else (False, True)):
                row = _round(pool, parallel, mt, sign, inputs[clip_index], references[clip_index])
                if index >= 0:
                    rows["parallel" if parallel else "serial"].append(row)

    summary = {}
    for mode, samples in rows.items():
        summary[mode] = {
            f"{key}_p{p}": float(np.percentile([row[key] for row in samples], p))
            for key in ("wall_ms", "mt_ms", "vsl_ms", "host_overlap_ms")
            for p in (50, 95)
        }
        summary[mode]["samples"] = samples
    summary["serial_over_parallel_p95"] = (
        summary["serial"]["wall_ms_p95"] / summary["parallel"]["wall_ms_p95"]
    )
    return summary


def _load_inputs(app: Path):
    fixture = read_stable_json_mapping(
        app / "web/tests/fixtures/sign_parity.json",
        maximum_bytes=4 * 1024 * 1024, label="VSL feature fixture"
    )
    clips = fixture.mapping.get("clips")
    if not isinstance(clips, list) or not 1 <= len(clips) <= 32:
        raise ValueError("Expected 1..32 VSL clips")
    mt_input = sample_tensor("input")
    inputs = []
    for clip in clips:
        features = np.asarray(clip["features"], dtype=np.float32)
        if features.shape != (32, 160) or not np.isfinite(features).all():
            raise ValueError("Invalid VSL feature tensor")
        inputs.append(({"inputs_embeds": mt_input}, {"x": features[None]}))
    return inputs, fixture.sha256


def _run_case(case, mt_model, sign_model, inputs, references, runs):
    stage = "provider_check"
    plugin = None
    registered = False
    mt = sign = None
    try:
        if QNN not in ort.get_available_providers():
            import onnxruntime_qnn as plugin

            stage = "plugin_registration"
            ort.register_execution_provider_library(plugin.get_ep_name(), plugin.get_library_path())
            registered = True
        mt_backend = "cpu" if case == "cpu_mt_gpu_vsl" else "htp"
        sign_backend = "cpu" if case == "htp_mt_cpu_vsl" else "gpu"
        stage = f"{mt_backend}_mt_init"
        mt = _session(mt_model, mt_backend, plugin)
        stage = f"{sign_backend}_vsl_init"
        sign = _session(sign_model, sign_backend, plugin)
        stage = "inference_or_output_check"
        result = _measure(mt, sign, inputs, references, runs)
        result["qnn_ep"] = f"plugin {plugin.__version__}" if registered else "built_in"
        return result, None
    except Exception as exc:
        print(f"{case} {stage} {type(exc).__name__}: {str(exc)[:500]}", file=sys.stderr)
        return None, {"stage": stage, "error_type": type(exc).__name__}
    finally:
        del mt, sign
        if registered:
            ort.unregister_execution_provider_library(plugin.get_ep_name())


def _worker(connection, *args):
    with connection, redirect_stdout(sys.stderr):
        connection.send(_run_case(*args))


def _isolated_case(case, mt_model, sign_model, inputs, references, runs):
    """Keep a native QNN initialization crash from losing the CPU and other backend results."""
    context = multiprocessing.get_context("spawn")
    receive, send = context.Pipe(duplex=False)
    process = context.Process(
        target=_worker, args=(send, case, mt_model, sign_model, inputs, references, runs)
    )
    with receive, send:
        process.start()
        send.close()
        try:
            if not receive.poll(90 + runs):
                return None, {"stage": "worker_timeout"}
            try:
                result = receive.recv()
            except EOFError:
                result = None
            process.join(5)
            if result is None or process.exitcode != 0:
                return None, {"stage": "worker_exit", "exit_code": process.exitcode}
            return result
        finally:
            if process.is_alive():
                process.kill()
            process.join()
            process.close()


def benchmark(app: Path, runs: int, qdq: Path | None, qnn: bool) -> dict:
    if not 4 <= runs <= 1000:
        raise ValueError("Expected 4..1000 repetitions")
    if qnn and not qdq:
        raise ValueError("Use --qdq with --qnn for a quantized HTP input")
    inputs, clip_hash = _load_inputs(app)
    mt_model = read_stable_regular_file(
        qdq or EXPORT / f"{STEM}.onnx", maximum_bytes=MODEL_CAP, label="Marian"
    )
    sign_model = read_stable_regular_file(
        app / "models/sign/vsl.onnx", maximum_bytes=MODEL_CAP, label="VSL"
    )
    cpu_mt, cpu_sign = _session(mt_model, "cpu"), _session(sign_model, "cpu")
    mt_reference, = cpu_mt.run(None, inputs[0][0])
    refs = [(mt_reference, cpu_sign.run(None, clip)[0]) for _, clip in inputs]
    float_ref = sample_tensor("ref_output")
    report = {
        "scope": "marian_encoder_plus_vsl_classifier_scheduling_only",
        "promotion_allowed": False,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "platform": platform.system(),
        "architecture": platform.machine(),
        "onnxruntime": ort.__version__,
        "available_providers": ort.get_available_providers(),
        "warmups_per_mode": WARMUPS, "runs_per_mode": runs, "intra_op_threads": 1,
        "mt_fixture_count": 1, "vsl_fixture_count": len(inputs),
        "mt_cpu_cosine_vs_float": _cosine(mt_reference, float_ref),
        "sha256": {
            "marian": hashlib.sha256(mt_model).hexdigest(),
            "vsl": hashlib.sha256(sign_model).hexdigest(),
            "vsl_fixture": clip_hash,
            "mt_input": hashlib.sha256(inputs[0][0]["inputs_embeds"].tobytes()).hexdigest(),
            "mt_float_reference": hashlib.sha256(float_ref.tobytes()).hexdigest(),
        },
        "cpu": _measure(cpu_mt, cpu_sign, inputs, refs, runs),
        "qnn_status": "not_requested",
    }
    if not qnn:
        return report

    # Never pool partial QNN measurements or failed iterations into the CPU result.
    report["qnn_status"] = "cpu_fallback"
    try:
        report["board"] = _board_identity()
    except (OSError, ValueError, RuntimeError) as exc:
        report["qnn_failure"] = {"stage": "board_identity", "error_type": type(exc).__name__}
        return report

    # Always test each accelerator independently. A failed GPU must not hide a working HTP.
    failures = {}
    for case in QNN_CASES:
        if case == "htp_mt_gpu_vsl" and failures:
            failures[case] = {"stage": "skipped_after_single_backend_failure"}
            break
        try:
            result, failure = _isolated_case(case, mt_model, sign_model, inputs, refs, runs)
        except (OSError, RuntimeError) as exc:
            failures[case] = {"stage": "worker_start", "error_type": type(exc).__name__}
            continue
        if failure is None:
            report[case] = result
        else:
            failures[case] = failure
    if failures:
        report["qnn_failures"] = failures
        if any(case in report for case in QNN_CASES):
            report["qnn_status"] = "partial"
    else:
        report["qnn_status"] = "completed"
    return report


def main(*, bundle: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    if bundle is None:
        parser.add_argument("--app", type=Path, required=True, help="Offline app tree with sign fixtures")
        parser.add_argument("--qdq", type=Path, help="Use this Marian QDQ file on both CPU and HTP")
    else:
        parser.set_defaults(app=bundle, qdq=EXPORT / "marian_probe.qdq.onnx")
    parser.add_argument("--runs", type=int, default=40)
    parser.add_argument("--qnn", action="store_true", help="Also try the verified RB3 using QNN")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = benchmark(args.app, args.runs, args.qdq, args.qnn)
    if args.output:
        write_durable_json_exclusive(
            args.output, report, maximum_bytes=4 * 1024 * 1024, label="MT + VSL scheduling report"
        )
    for key in ("cpu", *QNN_CASES):
        if key in report:
            for mode in ("serial", "parallel"):
                del report[key][mode]["samples"]
    print(json.dumps(report, allow_nan=False, indent=2))
    return 2 if report["qnn_status"] in ("cpu_fallback", "partial") else 0


if __name__ == "__main__":
    raise SystemExit(main())
