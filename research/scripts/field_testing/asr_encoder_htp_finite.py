"""Remove stale softplus overflow guards from gipformer A8W8 QDQ models.

Run in .venv-aihub-models, after asr_encoder_htp.py build, before parity:

  python asr_encoder_htp_finite.py --out-dir finite encoder_f408.a8w8.qdq.onnx

The stable softplus already uses Relu(x) + log(1 + exp(-abs(x))). The original
export's Where(Equal(softplus, +inf), x, softplus) is redundant for finite x.
Quantizing its sentinel produces an invalid scale (+inf, quantized value 0).
Bypass only that exact pattern. Do not change weights or recalibrate. Save under
a new stem so --ctx-cache cannot reload a stale binary compiled from the input.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
from collections import defaultdict
from pathlib import Path

import numpy as np


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def strip_guards(model) -> dict:
    """Edit the graph in memory, rejecting unrecognized guards or nonfinite data."""
    from onnx import numpy_helper

    g = model.graph
    before = len(g.node)
    producer = {name: n for n in g.node for name in n.output}
    consumers = defaultdict(list)
    for node in g.node:
        for name in node.input:
            consumers[name].append(node)
    initializers = {t.name: t for t in g.initializer}

    def value(name):
        require(name in initializers, f"Expected a constant initializer: {name}")
        return numpy_helper.to_array(initializers[name])

    def only(name, op):
        uses = consumers[name]
        require(len(uses) == 1 and uses[0].op_type == op, f"Expected one {op} after {name}")
        return uses[0]

    def upstream(name, op):
        n = producer.get(name)
        require(n is not None and n.op_type == op, f"Expected {op} producing {name}")
        return n

    def unwrap(name, op):
        dq = upstream(name, "DequantizeLinear")
        q = upstream(dq.input[0], "QuantizeLinear")
        require(len(q.input) == 3 and q.input[1:] == dq.input[1:], f"QDQ mismatch at {name}")
        return upstream(q.input[0], op)

    bad = [name for name in initializers if not np.isfinite(value(name)).all()]
    require(len(bad) == 1 and value(bad[0]).size == 1 and np.isposinf(value(bad[0])).all(),
            f"Expected exactly one +inf sentinel scale, found {bad}")
    scale = bad[0]
    dq = only(scale, "DequantizeLinear")
    require(len(dq.input) == 3 and dq.input[1] == scale
            and value(dq.input[0]).item() == value(dq.input[2]).item() == 0, "Unexpected sentinel encoding")
    guards = consumers[dq.output[0]]
    require(guards, "Unused sentinel")
    replace = {}
    for eq in guards:
        require(eq.op_type == "Equal" and eq.input[1] == dq.output[0], f"Unexpected use of sentinel: {eq.name}")
        where = only(eq.output[0], "Where")
        x, softplus = where.input[1:]
        require(where.input[0] == eq.output[0] and eq.input[0] == softplus, f"Wrong guard direction: {where.name}")

        add = unwrap(softplus, "Add")
        relu = unwrap(add.input[0], "Relu")
        log = unwrap(add.input[1], "Log")
        plus_one = unwrap(log.input[0], "Add")
        one = upstream(plus_one.input[1], "DequantizeLinear")
        c, factor, zero = (value(key).item() for key in one.input)
        require(np.isclose((c - zero) * factor, 1.0), f"Expected log(1 + exp(...)) at {plus_one.name}")
        exp = unwrap(plus_one.input[0], "Exp")
        neg = unwrap(exp.input[0], "Neg")
        absolute = unwrap(neg.input[0], "Abs")
        require(add.name.endswith("/sp_sum") and plus_one.name.endswith("/sp_1p")
                and relu.input[0] == absolute.input[0] == x, f"Unrecognized stable softplus: {where.name}")

        # A direct DQ -> Q chain can split the HTP partition. Skip the second
        # pair only if its scalar scale and zero point are exactly identical.
        q = only(where.output[0], "QuantizeLinear")
        tail = only(q.output[0], "DequantizeLinear")
        require(len(q.input) == 3 and q.input[1:] == tail.input[1:], f"QDQ mismatch after {where.name}")
        for lhs, rhs in zip(producer[softplus].input[1:], q.input[1:]):
            a, b = value(lhs), value(rhs)
            require(a.size == 1 and a.dtype == b.dtype and np.array_equal(a, b),
                    f"Different quantization after {where.name}")
        replace[tail.output[0]] = softplus

    for node in g.node:
        for i, name in enumerate(node.input):
            if name in replace:
                node.input[i] = replace[name]
    live = {v.name for v in g.output}
    keep = []
    for node in reversed(g.node):
        if live.intersection(node.output):
            keep.append(node)
            live.update(node.input)
    require(before - len(keep) == 1 + 4 * len(guards), "Unexpected change to live graph")
    del g.node[:]
    g.node.extend(reversed(keep))
    for items in (g.value_info, g.initializer):
        for i in reversed(range(len(items))):
            if items[i].name not in live:
                del items[i]
    require(all(np.isfinite(numpy_helper.to_array(t)).all() for t in g.initializer),
            "Nonfinite initializer after cleanup")
    scales = {n.input[1] for n in g.node if n.op_type in ("QuantizeLinear", "DequantizeLinear")}
    require(all(np.all(value(name) > 0) for name in scales), "Nonpositive QDQ scale")
    return {
        "original_bad_scale": scale, "original_q_zero_point": [0, 0], "original_scale": "+inf",
        "guards_removed": len(guards), "identical_qdq_pairs_removed": len(replace),
        "nodes_before": before, "nodes_after": len(g.node), "all_initializers_finite": True,
        "positive_scales": len(scales),
    }


def clean(src: Path, out: Path) -> dict:
    import onnx

    src = src.resolve()
    require(src.name.endswith(".qdq.onnx"), "Expected a *.qdq.onnx input")
    stem = src.name.removesuffix(".qdq.onnx") + "_finite"
    dst, report_path = out / (stem + ".qdq.onnx"), out / (stem + ".json")
    for path in (dst, report_path, out / (stem + ".htp_ctx.onnx")):
        if path.exists():
            raise FileExistsError(path)
    model = onnx.load(src)
    info = strip_guards(model)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        staged = Path(tmp) / dst.name
        onnx.save(model, str(staged))
        onnx.checker.check_model(str(staged), full_check=True)
        report = {
            "source": str(src), "source_sha256": sha256(src),
            "output": str(dst.resolve()), "output_sha256": sha256(staged),
            **info, "full_check": True, "onnx": onnx.__version__,
        }
        with staged.open("rb") as reader, dst.open("xb") as writer:
            shutil.copyfileobj(reader, writer)
        with report_path.open("x", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("models", type=Path, nargs="+")
    args = parser.parse_args()
    for src in args.models:
        print(json.dumps(clean(src, args.out_dir), indent=2), flush=True)


if __name__ == "__main__":
    main()
