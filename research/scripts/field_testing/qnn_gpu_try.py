"""Try the QNN GPU backend (Adreno, libQnnGpu.so) on a model when onnxruntime-qnn lists no GPU device.

    python qnn_gpu_try.py model.onnx

Attempts, in order: plugin EP selected by name through `providers=`; plugin EP attached to the
NPU device entry but pointed at libQnnGpu.so. Each attempt disables CPU fallback, so a session
that opens runs every node on the chosen backend. Prints providers, load time and run time.
"""

from __future__ import annotations

import sys
import time

import numpy as np
import onnxruntime as ort
import onnxruntime_qnn as plugin


def feeds_for(sess):
    out = {}
    for i in sess.get_inputs():
        shape = [d if isinstance(d, int) and d > 0 else 1 for d in i.shape]
        out[i.name] = np.random.default_rng(0).standard_normal(shape).astype(np.float32)
    return out


def timed(sess, label):
    f = feeds_for(sess)
    ref = None
    try:
        cpu = ort.InferenceSession(sys.argv[1], providers=["CPUExecutionProvider"])
        ref = cpu.run(None, f)[0].ravel()
    except Exception:
        pass
    sess.run(None, f)
    t0 = time.perf_counter()
    for _ in range(20):
        out = sess.run(None, f)[0].ravel()
    ms = (time.perf_counter() - t0) * 50
    cos = float(out @ ref / (np.linalg.norm(out) * np.linalg.norm(ref) + 1e-12)) if ref is not None else float("nan")
    print(f"{label}: OK providers={sess.get_providers()} run={ms:.2f}ms cosine_vs_cpu={cos:.5f}")


def main() -> int:
    model = sys.argv[1]
    ort.register_execution_provider_library(plugin.get_ep_name(), plugin.get_library_path())
    gpu = plugin.get_qnn_gpu_path()
    so = ort.SessionOptions()
    so.add_session_config_entry("session.disable_cpu_ep_fallback", "1")
    try:
        t0 = time.perf_counter()
        s = ort.InferenceSession(model, sess_options=so, providers=[("QNNExecutionProvider", {"backend_path": gpu})])
        print(f"by-name load {time.perf_counter() - t0:.1f}s")
        timed(s, "by-name GPU")
    except Exception as exc:
        print("by-name GPU FAIL", type(exc).__name__, str(exc)[:400])
    devs = [d for d in ort.get_ep_devices() if d.ep_name == plugin.get_ep_name()]
    so = ort.SessionOptions()
    so.add_session_config_entry("session.disable_cpu_ep_fallback", "1")
    try:
        so.add_provider_for_devices(devs, {"backend_path": gpu})
        t0 = time.perf_counter()
        s = ort.InferenceSession(model, sess_options=so)
        print(f"device-entry load {time.perf_counter() - t0:.1f}s")
        timed(s, "device-entry GPU")
    except Exception as exc:
        print("device-entry GPU FAIL", type(exc).__name__, str(exc)[:400])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
