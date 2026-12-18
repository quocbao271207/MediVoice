"""Quantize the sign classifier (VSL / ASL, input [1,32,160]) for the RB3's Hexagon HTP and
check that recognition holds.

HTP V68 runs neither FP32 nor FP16, so the float model is refused on the NPU (14/12/2026:
Sqrt, Div and Slice rejected) and the QNN plugin registers no GPU device on this board.
A QDQ model with 8-bit weights is the way onto the NPU, if top-1 stays the same.

  features  (submission .venv) original view of each clip, val split (calibration) and test split
  build     (.venv-aihub-models) QNN QDQ A16W8 (activation x activation MatMul in 8 bits) and A8W8
            from the static-shape model made by ios/prepare_sign.py (MediVoice_iOS/sign_coreml)
  eval      (any env; --qnn on the board) top-1 of float vs each candidate on the same clips,
            agreement with float, p50/p95 per clip
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from asr_encoder_htp import session  # noqa: E402  (CPU or HTP session, plugin aware)


def cmd_features(args) -> int:
    sign = Path(args.submission).resolve(strict=True) / "scripts" / "sign"
    sys.path.insert(0, str(sign))
    from benchmark import load_clip, norm, views

    meta = json.loads((Path(args.submission) / "models" / "sign" / f"{args.pack}.json").read_text(encoding="utf-8"))
    labels = {norm(label): i for i, label in enumerate(meta["labels"])}
    out = {}
    for split, limit in (("val", args.calib_n), ("test", args.eval_n)):
        xs, ys = [], []
        with open(args.index, encoding="utf-8") as stream:
            for line in stream:
                if len(xs) >= limit:
                    break
                if not line.strip():
                    continue
                r = json.loads(line)
                if r["split"] != split or norm(r["label"]) not in labels:
                    continue
                clip = load_clip(r)
                v = views(clip, False) if clip is not None else []
                if not v:
                    continue
                xs.append(np.asarray(v[0], dtype=np.float32))
                ys.append(labels[norm(r["label"])])
        out[f"{split}_x"] = np.stack(xs)
        out[f"{split}_y"] = np.array(ys, dtype=np.int64)
        print(split, out[f"{split}_x"].shape, flush=True)
    np.savez_compressed(args.out, **out)
    return 0


def cmd_build(args) -> int:
    import onnx
    from onnxruntime.quantization import QuantType, quantize
    from onnxruntime.quantization.execution_providers.qnn import get_qnn_qdq_config, qnn_preprocess_model

    z = np.load(args.feats)
    calib = z["val_x"][: args.calib_n]

    class Reader:
        def __init__(self):
            self.i = 0

        def get_next(self):
            if self.i >= len(calib):
                return None
            self.i += 1
            return {"x": calib[self.i - 1: self.i]}

        def rewind(self):
            self.i = 0

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stem = Path(args.model).stem
    prep = out / f"{stem}.prep.onnx"
    src = prep if qnn_preprocess_model(args.model, str(prep)) else Path(args.model)
    # Tensor overrides need every intermediate tensor listed in value_info.
    inferred = out / f"{stem}.inferred.onnx"
    onnx.shape_inference.infer_shapes_path(str(src), str(inferred))
    src = inferred
    m = onnx.load(src, load_external_data=False)
    inits = {t.name for t in m.graph.initializer}
    known = {vi.name for vi in onnx.shape_inference.infer_shapes(m).graph.value_info}
    mm8 = {}
    for nd in m.graph.node:
        if nd.op_type == "MatMul" and not any(i in inits for i in nd.input):
            for i in nd.input:
                if i in known:   # ORT's override fixer rejects tensors without value_info
                    mm8[i] = [{"quant_type": QuantType.QUInt8}]
    for act, tag, ov in ((QuantType.QUInt16, "a16w8_mm8", mm8), (QuantType.QUInt16, "a16w8", {}),
                         (QuantType.QUInt8, "a8w8", {})):
        path = out / f"{stem}.{tag}.qdq.onnx"
        t0 = time.time()
        try:
            cfg = get_qnn_qdq_config(str(src), Reader(), activation_type=act, weight_type=QuantType.QUInt8,
                                     init_overrides=ov or None)
            quantize(str(src), str(path), cfg)
        except (ValueError, RuntimeError) as exc:   # ORT's mixed-precision fixer is fragile on this graph
            print(f"{path.name}: skipped ({type(exc).__name__}: {str(exc)[:120]})", flush=True)
            continue
        print(f"{path.name}: {path.stat().st_size / 1e6:.1f} MB, {time.time() - t0:.0f} s, {len(ov)} overrides", flush=True)
    return 0


def cmd_eval(args) -> int:
    z = np.load(args.feats)
    x, y = z["test_x"][: args.n], z["test_y"][: args.n]
    ref = session(args.float_model, False, 1, None)
    ref_top = []
    for i in range(len(x)):
        ref_top.append(int(ref.run(None, {"x": x[i:i + 1]})[0].argmax()))
    ref_top = np.array(ref_top)
    report = {"clips": len(x), "float_top1": float((ref_top == y).mean()), "models": {}}
    for cand in args.candidates:
        s = session(cand, args.qnn and cand.endswith(".qdq.onnx"), 1, args.qnn_backend)
        for _ in range(3):
            s.run(None, {"x": x[:1]})
        top, ms = [], []
        for i in range(len(x)):
            t0 = time.perf_counter()
            top.append(int(s.run(None, {"x": x[i:i + 1]})[0].argmax()))
            ms.append((time.perf_counter() - t0) * 1000)
        top = np.array(top)
        ms.sort()
        report["models"][Path(cand).name] = {
            "top1": float((top == y).mean()), "agree_with_float": float((top == ref_top).mean()),
            "p50_ms": ms[len(ms) // 2], "p95_ms": ms[int(0.95 * (len(ms) - 1))]}
        print(Path(cand).name, json.dumps(report["models"][Path(cand).name]), flush=True)
    if args.output:
        Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("features")
    f.add_argument("--submission", required=True)
    f.add_argument("--index", required=True)
    f.add_argument("--pack", default="vsl")
    f.add_argument("--calib-n", type=int, default=128)
    f.add_argument("--eval-n", type=int, default=400)
    f.add_argument("--out", required=True)
    b = sub.add_parser("build")
    b.add_argument("--model", required=True, help="static [1,32,160] model, e.g. sign_coreml/vsl_b1.onnx")
    b.add_argument("--feats", required=True)
    b.add_argument("--calib-n", type=int, default=128)
    b.add_argument("--out-dir", required=True)
    e = sub.add_parser("eval")
    e.add_argument("--float-model", required=True)
    e.add_argument("--feats", required=True)
    e.add_argument("--candidates", nargs="+", required=True)
    e.add_argument("--n", type=int, default=400)
    e.add_argument("--qnn", action="store_true")
    e.add_argument("--qnn-backend")
    e.add_argument("--output")
    args = p.parse_args()
    return {"features": cmd_features, "build": cmd_build, "eval": cmd_eval}[args.cmd](args)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
