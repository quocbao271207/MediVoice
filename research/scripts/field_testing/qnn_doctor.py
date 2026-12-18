"""Which QNN devices does onnxruntime-qnn see on this board, and does a session really run there?

Run inside the QNN venv of the RB3 kit:
    source ~/medivoice-extra-*/.venv-qnn/qnn-env.sh
    python qnn_doctor.py [model.onnx ...]

For each model and each device the plugin registers (NPU = HTP, GPU), it opens a session with
CPU fallback disabled, prints the provider list ORT reports and one timed run. A session that
opens with `session.disable_cpu_ep_fallback=1` has every node on the accelerator: ORT refuses
to create it otherwise. ORT always lists CPUExecutionProvider last, so that entry alone is not
a fallback.
"""

from __future__ import annotations

import sys
import time

import numpy as np
import onnxruntime as ort


def dummy_inputs(sess):
    feeds = {}
    for i in sess.get_inputs():
        shape = [d if isinstance(d, int) and d > 0 else 1 for d in i.shape]
        if "int64" in i.type:
            feeds[i.name] = np.full(shape, shape[1] if len(shape) == 1 else 1, dtype=np.int64)
        elif "int32" in i.type:
            feeds[i.name] = np.ones(shape, dtype=np.int32)
        else:
            feeds[i.name] = np.random.default_rng(0).standard_normal(shape).astype(np.float32)
    return feeds


def main() -> int:
    print("onnxruntime", ort.__version__, "built-in providers", ort.get_available_providers())
    plugin = None
    if "QNNExecutionProvider" not in ort.get_available_providers():
        import onnxruntime_qnn as plugin

        ort.register_execution_provider_library(plugin.get_ep_name(), plugin.get_library_path())
        print("plugin", plugin.__version__, plugin.get_ep_name(), plugin.get_library_path())
        for name in ("get_qnn_htp_path", "get_qnn_gpu_path"):
            if hasattr(plugin, name):
                print(" ", name, getattr(plugin, name)())
    devices = ort.get_ep_devices()
    for d in devices:
        print("device:", d.ep_name, d.device.type, getattr(d.device, "vendor", ""), dict(d.device.metadata) if hasattr(d.device, "metadata") else "")
    for model in sys.argv[1:]:
        for kind in ("NPU", "GPU"):
            want = getattr(ort.OrtHardwareDeviceType, kind)
            devs = [d for d in devices if plugin and d.ep_name == plugin.get_ep_name() and d.device.type == want]
            if not devs:
                print(f"{model} {kind}: no device")
                continue
            so = ort.SessionOptions()
            so.add_session_config_entry("session.disable_cpu_ep_fallback", "1")
            cfg = {"backend_path": plugin.get_qnn_htp_path() if kind == "NPU" else plugin.get_qnn_gpu_path()}
            if kind == "NPU":
                cfg["htp_performance_mode"] = "burst"
            try:
                so.add_provider_for_devices(devs, cfg)
                t0 = time.perf_counter()
                sess = ort.InferenceSession(model, sess_options=so)
                load = time.perf_counter() - t0
                feeds = dummy_inputs(sess)
                sess.run(None, feeds)
                t0 = time.perf_counter()
                for _ in range(10):
                    sess.run(None, feeds)
                print(f"{model} {kind}: OK providers={sess.get_providers()} load={load:.1f}s run={(time.perf_counter() - t0) * 100:.2f}ms")
            except Exception as exc:  # report and continue with the next device
                print(f"{model} {kind}: FAIL {type(exc).__name__}: {str(exc)[:600]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
