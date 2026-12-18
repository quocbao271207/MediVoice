"""Prepare the Vietnamese ASR encoder (gipformer, zipformer2 RNN-T) for the RB3's Hexagon HTP.

The app runs gipformer through sherpa-onnx on CPU with an int8 *dynamic* quantization
(DynamicQuantizeLinear + MatMulInteger), which the HTP cannot run. SEASALT and VNU run the
heavy encoder on HTP with 8-bit weights and 16-bit activations and keep decoder, joiner, beam
search and hotwords on CPU (docs/finals/NPU_GPU_QCS6490_CONG_THUC.md). This tool reproduces
that split for our own model, without downloading anything:

  features  (submission .venv: kaldi_native_fbank + soundfile)
            80-dim fbank exactly like sherpa-onnx offline transducers, saved as .npz.
  build     (.venv-aihub-models: onnx 1.18, onnxruntime 1.22, onnxsim)
            int8 dynamic -> float MatMul (weights dequantized from the int8 file itself),
            fixed input [1, FRAMES, 80], then QNN QDQ quantization (A16W8, or A8W8).
  parity    (any env with numpy + onnxruntime; also runs on the board with --qnn)
            encoder cosine against the original int8 file, greedy RNN-T transcripts from each
            encoder with the same CPU decoder/joiner, character error rate between them,
            p50/p95 encoder time. With --qnn the QDQ model runs on HTP with CPU fallback off.

Nothing here changes the app. A model is only worth wiring in if its transcripts match the
original on the held-out clips and the encoder is faster on the board.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

LOG_ZERO = -23.025850929940457     # sherpa-onnx pads offline features with log(1e-10)


# --------------------------------------------------------------------------------- features
def fbank(samples: np.ndarray) -> np.ndarray:
    import kaldi_native_fbank as knf

    opts = knf.FbankOptions()
    opts.frame_opts.dither = 0
    opts.frame_opts.snip_edges = False
    opts.frame_opts.samp_freq = 16000
    opts.mel_opts.num_bins = 80
    opts.mel_opts.low_freq = 20
    opts.mel_opts.high_freq = -400
    fb = knf.OnlineFbank(opts)
    fb.accept_waveform(16000, samples.astype(np.float32).tolist())
    fb.input_finished()
    return np.stack([np.asarray(fb.get_frame(i), dtype=np.float32) for i in range(fb.num_frames_ready)])


def read_wav(path: Path) -> np.ndarray:
    import soundfile as sf

    audio, rate = sf.read(str(path), dtype="float32", always_2d=True)
    audio = audio.mean(axis=1)
    if rate != 16000:
        n = int(round(len(audio) * 16000 / rate))
        audio = np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio).astype(np.float32)
    return audio


def cmd_features(args) -> int:
    wavs = []
    for d in args.wav_dir:
        wavs += sorted(Path(d).rglob("*.wav"))
    wavs = wavs[: args.limit] if args.limit else wavs
    feats, names, frames = {}, [], []
    for i, w in enumerate(wavs):
        f = fbank(read_wav(w))
        key = f"f{i:04d}"
        feats[key] = f
        names.append(str(w))
        frames.append(len(f))
    np.savez_compressed(args.out, names=np.array(names), **feats)
    fr = sorted(frames)
    print(json.dumps({"clips": len(fr), "frames_p50": fr[len(fr) // 2], "frames_max": fr[-1],
                      "share_le_1000": sum(x <= 1000 for x in fr) / max(1, len(fr)), "out": args.out}))
    return 0


def load_feats(path: str) -> list[tuple[str, np.ndarray]]:
    z = np.load(path)
    names = list(z["names"])
    keys = sorted(k for k in z.files if k.startswith("f"))
    return [(names[i], z[k]) for i, k in enumerate(keys)]


def fixed(feat: np.ndarray, frames: int) -> tuple[np.ndarray, np.ndarray]:
    """[1, frames, 80] padded with log-zero like sherpa-onnx, and the real length."""
    n = min(len(feat), frames)
    x = np.full((1, frames, 80), LOG_ZERO, dtype=np.float32)
    x[0, :n] = feat[:n]
    return x, np.array([n], dtype=np.int64)


# ------------------------------------------------------------------------------------ build
def dequantize_dynamic(model):
    """Replace DynamicQuantizeLinear -> MatMulInteger -> Cast -> Mul(scale) by a float MatMul
    whose weight is dequantized from the int8 initializer: same numbers as the int8 file."""
    from onnx import helper, numpy_helper

    g = model.graph
    inits = {t.name: t for t in g.initializer}
    prod = {o: n for n in g.node for o in n.output}
    cons = defaultdict(list)
    for n in g.node:
        for i in n.input:
            cons[i].append(n)
    replace, drop, new_inits = {}, set(), []
    for n in g.node:
        if n.op_type != "MatMulInteger":
            continue
        dql = prod[n.input[0]]
        assert dql.op_type == "DynamicQuantizeLinear", dql.op_type
        cast = cons[n.output[0]][0]
        mul = cons[cast.output[0]][0]
        assert cast.op_type == "Cast" and mul.op_type == "Mul"
        scale_name = mul.input[1] if mul.input[0] == cast.output[0] else mul.input[0]
        smul = prod[scale_name]
        wscale = smul.input[1] if smul.input[0] == dql.output[1] else smul.input[0]
        wq = numpy_helper.to_array(inits[n.input[1]]).astype(np.float32)
        wzp = numpy_helper.to_array(inits[n.input[3]]).astype(np.float32) if len(n.input) > 3 and n.input[3] else 0.0
        ws = numpy_helper.to_array(inits[wscale]).astype(np.float32)
        name = n.input[1] + "_float"
        if name not in {t.name for t in new_inits}:
            new_inits.append(numpy_helper.from_array((wq - wzp) * ws, name))
        replace[id(mul)] = helper.make_node("MatMul", [dql.input[0], name], [mul.output[0]], name=n.name + "_float")
        drop |= {id(n), id(cast)}
    nodes = []
    for n in g.node:
        if id(n) in drop:
            continue
        nodes.append(replace.get(id(n), n))
    del g.node[:]
    g.node.extend(nodes)
    g.initializer.extend(new_inits)
    prune(model)
    return model, len(replace)


def _subgraph_names(node, acc):
    for a in node.attribute:
        for sg in ([a.g] if a.g.node else []) + list(a.graphs):
            for n in sg.node:
                acc.update(n.input)
                _subgraph_names(n, acc)


def prune(model):
    """Drop nodes and initializers no graph output depends on (If subgraphs count as users)."""
    g = model.graph
    prod = {o: n for n in g.node for o in n.output}
    need = {o.name for o in g.output}
    keep, stack = set(), list(need)
    while stack:
        t = stack.pop()
        n = prod.get(t)
        if n is None or id(n) in keep:
            continue
        keep.add(id(n))
        names = set(n.input)
        _subgraph_names(n, names)
        stack.extend(x for x in names if x)
    nodes = [n for n in g.node if id(n) in keep]
    used = set()
    for n in nodes:
        used.update(n.input)
        _subgraph_names(n, used)
    del g.node[:]
    g.node.extend(nodes)
    inits = [t for t in g.initializer if t.name in used]
    del g.initializer[:]
    g.initializer.extend(inits)


def _ort_basic(model, tmp: Path):
    """ONNX Runtime basic optimizations (constant folding, no contrib fusions) on a file copy."""
    import onnx
    import onnxruntime as ort

    src, dst = tmp / "_fold_in.onnx", tmp / "_fold_out.onnx"
    # ORT's Gemm fusion adds an initializer literally named "gemm_output_shape" and refuses to
    # run twice on its own output: give earlier ones unique names first.
    g = model.graph
    ren = {}
    for k, t in enumerate(g.initializer):
        if t.name.startswith("gemm_output_shape"):
            ren[t.name] = f"gemm_shape_{k}"
            t.name = ren[t.name]
    if ren:
        for n in g.node:
            for i, name in enumerate(n.input):
                if name in ren:
                    n.input[i] = ren[name]
    onnx.save(model, src)
    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    so.optimized_model_filepath = str(dst)
    ort.InferenceSession(str(src), so, providers=["CPUExecutionProvider"])
    out = onnx.load(dst)
    src.unlink(missing_ok=True)
    dst.unlink(missing_ok=True)
    return out


def _inline_if(g, node, branch) -> None:
    """Replace an If whose condition is constant by the nodes of the chosen branch. Names local
    to the branch get the If's name as prefix: sibling If nodes reuse the same local names."""
    import onnx
    from onnx import helper

    tag = node.name or node.output[0]
    local = {t.name for t in branch.initializer} | {o for n in branch.node for o in n.output if o}
    ren = {name: f"{tag}/{name}" for name in local}
    for t in branch.initializer:
        t2 = onnx.TensorProto()
        t2.CopyFrom(t)
        t2.name = ren[t.name]
        g.initializer.append(t2)
    for n in branch.node:
        n2 = onnx.NodeProto()
        n2.CopyFrom(n)
        del n2.input[:]
        n2.input.extend(ren.get(i, i) for i in n.input)
        del n2.output[:]
        n2.output.extend(ren.get(o, o) for o in n.output)
        n2.name = f"{tag}/{n.name}"
        g.node.append(n2)
    for out_vi, target in zip(branch.output, node.output):
        g.node.append(helper.make_node("Identity", [ren.get(out_vi.name, out_vi.name)], [target], name=f"{tag}_inl_{target}"))


def clear_output_shapes(model):
    """Let ORT derive output shapes (the encoder subsamples T by about 4)."""
    for o in model.graph.output:
        o.type.tensor_type.ClearField("shape")
    return model


def fold_runtime(model, tmp: Path, frames: int, rounds: int = 4):
    """Fold every Shape output and If condition that is the same for two runs with different
    real lengths (x_lens 37% and 100% of the fixed window): with a fixed input shape they can
    only depend on the shape, so replacing them by constants is exact. Values that differ
    between the runs (data-dependent) are left alone."""
    import onnx
    import onnxruntime as ort
    from onnx import TensorProto, helper, numpy_helper

    rng = np.random.default_rng(0)
    feeds = []
    for n in (int(frames * 0.37), frames):
        x = rng.standard_normal((1, frames, 80)).astype(np.float32) * 3 - 10
        feeds.append({"x": x, "x_lens": np.array([n], dtype=np.int64)})
    for r in range(rounds):
        g = model.graph
        probe = onnx.ModelProto()
        probe.CopyFrom(model)
        wanted = []
        for n in g.node:
            if n.op_type == "Shape":
                wanted.append(("shape", n.output[0], TensorProto.INT64))
            elif n.op_type == "If":
                wanted.append(("if", n.input[0], TensorProto.BOOL))
        if not wanted:
            break
        have = {o.name for o in probe.graph.output}
        for _, name, typ in wanted:
            if name not in have:
                probe.graph.output.append(helper.make_tensor_value_info(name, typ, None))
                have.add(name)
        path = tmp / "_probe.onnx"
        onnx.save(probe, path)
        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
        sess = ort.InferenceSession(str(path), so, providers=["CPUExecutionProvider"])
        names = [o.name for o in sess.get_outputs()]
        runs = [dict(zip(names, sess.run(None, f))) for f in feeds]
        del sess
        path.unlink(missing_ok=True)
        const = {n: runs[0][n] for n in names if np.array_equal(runs[0][n], runs[1][n])}
        keep, inline, changed = [], [], 0
        for n in g.node:
            if n.op_type == "Shape" and n.output[0] in const:
                g.initializer.append(numpy_helper.from_array(np.asarray(const[n.output[0]], dtype=np.int64), n.output[0]))
                changed += 1
                continue
            if n.op_type == "If" and n.input[0] in const:
                cond = bool(np.asarray(const[n.input[0]]).reshape(-1)[0])
                inline.append((n, next(a.g for a in n.attribute if a.name == ("then_branch" if cond else "else_branch"))))
                changed += 1
                continue
            keep.append(n)
        del g.node[:]
        g.node.extend(keep)
        for n, branch in inline:
            _inline_if(g, n, branch)
        del g.value_info[:]
        model = _ort_basic(model, tmp)
        ops = defaultdict(int)
        for n in model.graph.node:
            ops[n.op_type] += 1
        print(f"runtime fold {r}: replaced {changed}, now {len(model.graph.node)} nodes, "
              f"Shape={ops.get('Shape', 0)} If={ops.get('If', 0)}", flush=True)
        if not changed:
            break
    return model


def drop_empty_concat_inputs(model):
    """Zipformer's downsampling pads T to a multiple of the factor with Expand(last frame, pad)
    then Concat. With 1000 fixed frames every stage divides evenly, so pad = 0 and the Concat
    joins an empty tensor; the QDQ quantizer turns that empty tensor into one frame (497 instead
    of 496). Drop Expand outputs whose target shape has a zero dimension from their Concats."""
    from onnx import helper, numpy_helper

    g = model.graph
    consts = {t.name: numpy_helper.to_array(t) for t in g.initializer}
    empty = set()
    for n in g.node:
        if n.op_type == "Expand" and n.input[1] in consts and 0 in consts[n.input[1]].tolist():
            empty.add(n.output[0])
    nodes, dropped = [], 0
    for n in g.node:
        if n.op_type == "Concat" and any(i in empty for i in n.input):
            keep = [i for i in n.input if i not in empty]
            dropped += len(n.input) - len(keep)
            if len(keep) == 1:
                n = helper.make_node("Identity", keep, list(n.output), name=n.name + "_noempty")
            else:
                del n.input[:]
                n.input.extend(keep)
        nodes.append(n)
    del g.node[:]
    g.node.extend(nodes)
    prune(model)
    print(f"dropped {dropped} empty Concat inputs", flush=True)
    return model


def stable_softplus(model):
    """Zipformer's SwooshL/SwooshR export softplus as Log(Add(Exp(z), 1)); Exp reaches 2e20 on
    real speech (14/12/2026), which no 8- or 16-bit scale can hold, so the QDQ encoder fell
    apart (cosine 0.59). Rewrite each one as the equal, bounded form
        softplus(z) = Relu(z) + Log(1 + Exp(-|z|))
    where Exp(-|z|) is in (0, 1] and the Log term in (0, ln 2]. All ops run on HTP."""
    from onnx import helper, numpy_helper

    g = model.graph
    consts = {t.name: numpy_helper.to_array(t) for t in g.initializer}
    cons = defaultdict(list)
    for n in g.node:
        for i in n.input:
            cons[i].append(n)
    one = None
    replace, drop, rewritten = {}, set(), 0
    for n in g.node:
        if n.op_type != "Exp" or len(cons[n.output[0]]) != 1:
            continue
        add = cons[n.output[0]][0]
        if add.op_type != "Add":
            continue
        other = add.input[1] if add.input[0] == n.output[0] else add.input[0]
        if other not in consts or consts[other].size != 1 or float(consts[other].reshape(-1)[0]) != 1.0:
            continue
        if len(cons[add.output[0]]) != 1 or cons[add.output[0]][0].op_type != "Log":
            continue
        log = cons[add.output[0]][0]
        z, tag = n.input[0], n.name or n.output[0]
        if one is None:
            one = "softplus_one"
            g.initializer.append(numpy_helper.from_array(np.array(1.0, dtype=np.float32), one))
        new = [
            helper.make_node("Relu", [z], [f"{tag}/sp_relu"], name=f"{tag}/sp_relu"),
            helper.make_node("Abs", [z], [f"{tag}/sp_abs"], name=f"{tag}/sp_abs"),
            helper.make_node("Neg", [f"{tag}/sp_abs"], [f"{tag}/sp_neg"], name=f"{tag}/sp_neg"),
            helper.make_node("Exp", [f"{tag}/sp_neg"], [f"{tag}/sp_exp"], name=f"{tag}/sp_exp"),
            helper.make_node("Add", [f"{tag}/sp_exp", one], [f"{tag}/sp_1p"], name=f"{tag}/sp_1p"),
            helper.make_node("Log", [f"{tag}/sp_1p"], [f"{tag}/sp_log"], name=f"{tag}/sp_log"),
            helper.make_node("Add", [f"{tag}/sp_relu", f"{tag}/sp_log"], [log.output[0]], name=f"{tag}/sp_sum"),
        ]
        replace[id(n)] = new
        drop |= {id(add), id(log)}
        rewritten += 1
    nodes = []
    for n in g.node:
        if id(n) in drop:
            continue
        nodes.extend(replace.get(id(n), [n]))
    del g.node[:]
    g.node.extend(nodes)
    prune(model)
    print(f"stable softplus: rewrote {rewritten} Log(1+Exp(z))", flush=True)
    return model


def fold_static(model, tmp: Path, rounds: int = 12):
    """With fixed inputs, turn Shape nodes of static tensors into constants and inline If nodes
    whose condition became constant, folding in between, until nothing changes. (onnxsim 0.4.36
    crashes with an access violation on this zipformer graph.)"""
    import onnx
    from onnx import numpy_helper

    for r in range(rounds):
        model = onnx.shape_inference.infer_shapes(model, data_prop=True)
        g = model.graph
        static = {}
        for vi in list(g.value_info) + list(g.input) + list(g.output):
            dims = [d.dim_value if d.HasField("dim_value") else -1 for d in vi.type.tensor_type.shape.dim]
            if vi.type.tensor_type.HasField("shape") and all(d > 0 for d in dims):
                static[vi.name] = dims
        for t in g.initializer:
            static[t.name] = list(t.dims)
        consts = {t.name: numpy_helper.to_array(t) for t in g.initializer}
        for n in g.node:
            if n.op_type == "Constant" and n.attribute and n.attribute[0].name == "value":
                consts[n.output[0]] = numpy_helper.to_array(n.attribute[0].t)
        changed = 0
        keep = []
        inline = []
        for n in g.node:
            if n.op_type == "Shape" and n.input[0] in static:
                shape = np.array(static[n.input[0]], dtype=np.int64)
                start = next((a.i for a in n.attribute if a.name == "start"), 0)
                end = next((a.i for a in n.attribute if a.name == "end"), None)
                g.initializer.append(numpy_helper.from_array(shape[start:end], n.output[0]))
                changed += 1
                continue
            if n.op_type == "If" and n.input[0] in consts:
                cond = bool(np.asarray(consts[n.input[0]]).reshape(-1)[0])
                branch = next(a.g for a in n.attribute if a.name == ("then_branch" if cond else "else_branch"))
                inline.append((n, branch))
                changed += 1
                continue
            keep.append(n)
        del g.node[:]
        g.node.extend(keep)
        for n, branch in inline:
            _inline_if(g, n, branch)
        # keep only the newest shape info; ORT re-derives it
        del g.value_info[:]
        model = _ort_basic(model, tmp)
        ops = defaultdict(int)
        for n in model.graph.node:
            ops[n.op_type] += 1
        print(f"fold round {r}: replaced {changed}, now {len(model.graph.node)} nodes, "
              f"Shape={ops.get('Shape', 0)} If={ops.get('If', 0)}", flush=True)
        if not changed:
            break
    return model


class FeatReader:
    """Calibration data for onnxruntime.quantization."""

    def __init__(self, feats, frames, n):
        self.items = [fixed(f, frames) for _, f in feats[:n]]
        self.i = 0

    def get_next(self):
        if self.i >= len(self.items):
            return None
        x, n = self.items[self.i]
        self.i += 1
        return {"x": x, "x_lens": n}

    def rewind(self):
        self.i = 0


def cmd_build(args) -> int:
    import onnx
    from onnxruntime.quantization import QuantType, quantize
    from onnxruntime.quantization.execution_providers.qnn import get_qnn_qdq_config, qnn_preprocess_model
    from onnxruntime.tools.onnx_model_utils import make_input_shape_fixed

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    float_path = out / f"encoder_f{args.frames}.float.onnx"
    if args.reuse_float and float_path.is_file():
        print(f"reusing {float_path}", flush=True)
    else:
        t0 = time.time()
        model = onnx.load(args.encoder)
        model, n = dequantize_dynamic(model)
        print(f"dequantized {n} MatMulInteger -> MatMul ({time.time() - t0:.0f} s)", flush=True)
        make_input_shape_fixed(model.graph, "x", [1, args.frames, 80])
        make_input_shape_fixed(model.graph, "x_lens", [1])
        clear_output_shapes(model)
        model = fold_runtime(_ort_basic(model, out), out, args.frames)
        model = _ort_basic(stable_softplus(drop_empty_concat_inputs(model)), out)
        ops = defaultdict(int)
        for nd in model.graph.node:
            ops[nd.op_type] += 1
        onnx.save(model, float_path)
        print(f"fixed float: {len(model.graph.node)} nodes, Shape={ops.get('Shape', 0)} If={ops.get('If', 0)}, "
              f"{float_path.stat().st_size / 1e6:.0f} MB", flush=True)

    feats = load_feats(args.calib)
    prep = out / f"encoder_f{args.frames}.prep.onnx"
    src = prep if qnn_preprocess_model(str(float_path), str(prep)) else float_path
    if args.matmul8:
        # Tensor overrides need every intermediate tensor listed in value_info.
        inferred = out / f"encoder_f{args.frames}.inferred.onnx"
        onnx.shape_inference.infer_shapes_path(str(src), str(inferred))
        src = inferred
    for act, tag in ((QuantType.QUInt16, "a16w8"), (QuantType.QUInt8, "a8w8")):
        if args.only and tag != args.only:
            continue
        overrides = {}
        if tag == "a16w8" and args.matmul8:
            # HTP v68 has no 16x16-bit MatMul between two activations: run those in 8 bits (VNU's note).
            m = onnx.load(src, load_external_data=False)
            inits = {t.name for t in m.graph.initializer}
            for nd in m.graph.node:
                if nd.op_type == "MatMul" and not any(i in inits for i in nd.input):
                    for i in nd.input:
                        overrides[i] = [{"quant_type": QuantType.QUInt8}]
        cfg = get_qnn_qdq_config(str(src), FeatReader(feats, args.frames, args.calib_n),
                                 activation_type=act, weight_type=QuantType.QInt8 if args.per_channel else QuantType.QUInt8,
                                 per_channel=args.per_channel, init_overrides=overrides or None)
        # MinMax calibration keeps only per-tensor ReduceMin/ReduceMax outputs, so memory stays
        # small. (ORT 1.22's CalibMaxIntermediateOutputs drops data without merging: do not set it.)
        path = out / f"encoder_f{args.frames}.{tag}{'_mm8' if overrides else ''}{'_pc' if args.per_channel else ''}.qdq.onnx"
        t1 = time.time()
        quantize(str(src), str(path), cfg)
        print(f"{path.name}: {path.stat().st_size / 1e6:.0f} MB, {time.time() - t1:.0f} s, {len(overrides)} overrides",
              flush=True)
    return 0


# ----------------------------------------------------------------------------------- parity
class Greedy:
    """Greedy stateless-transducer search (context 2), decoder and joiner on CPU."""

    def __init__(self, model_dir: Path, threads: int):
        import onnxruntime as ort

        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        self.dec = ort.InferenceSession(str(model_dir / "decoder.onnx"), so, providers=["CPUExecutionProvider"])
        self.join = ort.InferenceSession(str(model_dir / "joiner.int8.onnx"), so, providers=["CPUExecutionProvider"])
        self.tokens = {}
        for line in (model_dir / "tokens.txt").read_text(encoding="utf-8").splitlines():
            sym, idx = line.rsplit(" ", 1)
            self.tokens[int(idx)] = sym

    def __call__(self, enc: np.ndarray, n: int) -> str:
        hyp = [0, 0]
        dec = self.dec.run(None, {"y": np.array([hyp[-2:]], dtype=np.int64)})[0]
        for t in range(n):
            logit = self.join.run(None, {"encoder_out": enc[t:t + 1], "decoder_out": dec})[0]
            y = int(logit.argmax())
            if y != 0:
                hyp.append(y)
                dec = self.dec.run(None, {"y": np.array([hyp[-2:]], dtype=np.int64)})[0]
        text = "".join(self.tokens[i] for i in hyp[2:]).replace("▁", " ").strip()
        return " ".join(text.split()).lower()


def cer(a: str, b: str) -> float:
    if not a and not b:
        return 0.0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1] / max(1, len(a))


_PLUGIN = None


def ctx_path(path) -> Path:
    """Where the compiled HTP context of a QDQ model is cached (QNN EP context model)."""
    p = Path(path)
    return p.with_name(p.name.replace(".qdq.onnx", ".htp_ctx.onnx"))


def session(path, qnn: bool, threads: int, qnn_backend: str | None, ctx_cache: bool = False):
    """CPU session, or an HTP session with CPU fallback disabled (every node on the NPU or the
    session does not open). Uses the built-in QNN EP when present, else the onnxruntime-qnn
    plugin (RB3 kit: ORT 1.31.1 + onnxruntime-qnn 2.7.0, which registers only the NPU).
    With ctx_cache the first open also writes <model>.htp_ctx.onnx (+ its .bin), the compiled
    graph; later opens load that file instead of compiling again."""
    global _PLUGIN
    import onnxruntime as ort

    so = ort.SessionOptions()
    so.intra_op_num_threads = threads
    if not qnn:
        return ort.InferenceSession(str(path), so, providers=["CPUExecutionProvider"])
    so.add_session_config_entry("session.disable_cpu_ep_fallback", "1")
    if ctx_cache:
        cp = ctx_path(path)
        if cp.is_file():
            path = cp
        else:
            so.add_session_config_entry("ep.context_enable", "1")
            so.add_session_config_entry("ep.context_embed_mode", "0")
            so.add_session_config_entry("ep.context_file_path", str(cp))
    opts = {"htp_performance_mode": "burst", "htp_graph_finalization_optimization_mode": "3"}
    t0 = time.perf_counter()
    # A registered plugin appears in get_available_providers() too. Subsequent
    # windows still need its explicit NPU device and matching backend library.
    if _PLUGIN is None and "QNNExecutionProvider" in ort.get_available_providers():
        opts["backend_path"] = qnn_backend or "libQnnHtp.so"
        sess = ort.InferenceSession(str(path), so, providers=[("QNNExecutionProvider", opts)])
    else:
        import onnxruntime_qnn as plugin

        if _PLUGIN is None:
            ort.register_execution_provider_library(plugin.get_ep_name(), plugin.get_library_path())
            _PLUGIN = plugin
        devs = [d for d in ort.get_ep_devices()
                if d.ep_name == plugin.get_ep_name() and d.device.type == ort.OrtHardwareDeviceType.NPU]
        if not devs:
            raise RuntimeError("onnxruntime-qnn registered no NPU device")
        opts["backend_path"] = qnn_backend or plugin.get_qnn_htp_path()
        so.add_provider_for_devices(devs, opts)
        sess = ort.InferenceSession(str(path), sess_options=so)
    print(f"{Path(path).name}: HTP session in {time.perf_counter() - t0:.1f} s, providers {sess.get_providers()}",
          flush=True)
    return sess


def cmd_parity(args) -> int:
    feats = load_feats(args.feats)
    feats = [(n, f) for n, f in feats if len(f) <= args.frames][: args.n]
    model_dir = Path(args.model_dir)
    greedy = Greedy(model_dir, args.threads)
    ref = session(model_dir / "encoder.int8.onnx", False, args.threads, None)
    cands, open_s = {}, {}
    for p in args.candidates:
        t = time.perf_counter()
        cands[Path(p).name] = session(p, args.qnn and p.endswith(".qdq.onnx"), args.threads, args.qnn_backend,
                                      args.ctx_cache)
        open_s[Path(p).name] = round(time.perf_counter() - t, 1)
    report = {"clips": len(feats), "frames": args.frames, "qnn": args.qnn, "open_s": open_s, "models": {},
              "texts": {}}
    ref_text, ref_ms = [], []
    for name, f in feats:
        x = f[None]
        t = time.perf_counter()
        enc, lens = ref.run(None, {"x": x, "x_lens": np.array([len(f)], dtype=np.int64)})
        ref_ms.append((time.perf_counter() - t) * 1000)
        ref_text.append((enc[0], int(lens[0]), greedy(enc[0], int(lens[0]))))
    report["models"]["encoder.int8.onnx (app, dynamic shape)"] = {
        "p50_ms": statistics.median(ref_ms), "p95_ms": sorted(ref_ms)[int(0.95 * (len(ref_ms) - 1))]}
    report["texts"]["app"] = {Path(n).name: t for (n, _), (_, _, t) in zip(feats, ref_text)}
    for cname, sess in cands.items():
        ms, cos, errs, same = [], [], [], 0
        texts = report["texts"].setdefault(cname, {})
        for _ in range(2):   # warm-up
            sess.run(None, dict(zip(("x", "x_lens"), fixed(feats[0][1], args.frames))))
        for (name, f), (renc, rlen, rtext) in zip(feats, ref_text):
            x, n = fixed(f, args.frames)
            t = time.perf_counter()
            enc, lens = sess.run(None, {"x": x, "x_lens": n})
            ms.append((time.perf_counter() - t) * 1000)
            k = min(rlen, int(lens[0]))
            a, b = renc[:k].ravel(), enc[0][:k].ravel()
            cos.append(float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9)))
            text = greedy(enc[0], int(lens[0]))
            texts[Path(name).name] = text
            errs.append(cer(rtext, text))
            same += text == rtext
        ms.sort()
        report["models"][cname] = {
            "p50_ms": ms[len(ms) // 2], "p95_ms": ms[int(0.95 * (len(ms) - 1))],
            "cosine_min": min(cos), "cosine_mean": float(np.mean(cos)),
            "same_transcript": f"{same}/{len(feats)}", "cer_vs_app_mean": float(np.mean(errs)),
            "cer_vs_app_max": max(errs)}
        print(cname, json.dumps(report["models"][cname]), flush=True)
    report["examples"] = [{"clip": Path(n).name, "app": t} for (n, _), (_, _, t) in list(zip(feats, ref_text))[:5]]
    if args.output:
        Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["models"], ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("features")
    f.add_argument("--wav-dir", nargs="+", required=True)
    f.add_argument("--limit", type=int, default=0)
    f.add_argument("--out", required=True)
    b = sub.add_parser("build")
    b.add_argument("--encoder", required=True)
    b.add_argument("--calib", required=True)
    b.add_argument("--calib-n", type=int, default=24)
    b.add_argument("--frames", type=int, default=1000)
    b.add_argument("--matmul8", action="store_true")
    b.add_argument("--only", choices=("a16w8", "a8w8"))
    b.add_argument("--reuse-float", action="store_true", help="keep an existing encoder_f<frames>.float.onnx")
    b.add_argument("--per-channel", action="store_true", help="symmetric int8 weights per output channel")
    b.add_argument("--out-dir", required=True)
    q = sub.add_parser("parity")
    q.add_argument("--model-dir", required=True, help="folder with encoder.int8.onnx, decoder.onnx, joiner.int8.onnx, tokens.txt")
    q.add_argument("--feats", required=True)
    q.add_argument("--candidates", nargs="+", required=True)
    q.add_argument("--frames", type=int, default=1000)
    q.add_argument("--n", type=int, default=40)
    q.add_argument("--threads", type=int, default=4)
    q.add_argument("--qnn", action="store_true")
    q.add_argument("--qnn-backend")
    q.add_argument("--ctx-cache", action="store_true", help="cache/load the compiled HTP graph (<model>.htp_ctx.onnx)")
    q.add_argument("--output")
    args = p.parse_args()
    return {"features": cmd_features, "build": cmd_build, "parity": cmd_parity}[args.cmd](args)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
