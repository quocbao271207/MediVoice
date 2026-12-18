"""Prepare the app's English Parakeet encoder for a synthetic AI Hub latency test.

This is an offline export, not a quantizer. The source uses ORT dynamic integer
operators, while Hub's quantize job expects a floating-point ONNX model. Read
one protobuf tensor at a time and keep the expanded weights in a single external
file. No speech, decoded text, application configuration or credentials are read.
Every frame is valid. This fixed-length benchmark is not a drop-in ASR engine.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import BinaryIO

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper


def _varint(stream: BinaryIO) -> int:
    value = 0
    for shift in range(0, 70, 7):
        raw = stream.read(1)
        if not raw:
            raise ValueError("Truncated protobuf varint")
        value |= (raw[0] & 127) << shift
        if raw[0] < 128:
            return value
    raise ValueError("Invalid protobuf varint")


def _fields(stream: BinaryIO, start: int, size: int):
    """Yield protobuf field number, payload position and size (or inline varint)."""
    end = start + size
    stream.seek(start)
    while stream.tell() < end:
        tag = _varint(stream)
        field, wire = tag >> 3, tag & 7
        if not field or wire not in (0, 1, 2, 5):
            raise ValueError("Invalid ONNX field")
        if wire == 0:
            value = _varint(stream)
            if stream.tell() > end:
                raise ValueError("Truncated ONNX field")
            yield field, None, value
            continue
        length = _varint(stream) if wire == 2 else {1: 8, 5: 4}[wire]
        offset = stream.tell()
        if offset + length > end:
            raise ValueError("Truncated ONNX field")
        yield field, offset, length
        stream.seek(offset + length)


def _external(name: str, array: np.ndarray, data: BinaryIO) -> TensorProto:
    """Write only the weight bytes. Never attach the full array to the model."""
    array = np.ascontiguousarray(array, dtype="<f4")
    tensor = TensorProto(name=name, dims=array.shape, data_type=TensorProto.FLOAT)
    tensor.data_location = TensorProto.EXTERNAL
    for k, v in (("location", "encoder.data"), ("offset", data.tell()), ("length", array.nbytes)):
        tensor.external_data.add(key=k, value=str(v))
    data.write(memoryview(array).cast("B"))
    return tensor


def _read_graph(stream: BinaryIO, size: int, data: BinaryIO):
    # ModelProto, GraphProto and TensorProto field numbers from onnx.proto.
    model = onnx.ModelProto()
    graph = model.graph
    graph.name = "parakeet-tdt-0.6b-v2"
    refs, original = {}, Counter()
    for field, offset, length in _fields(stream, 0, size):
        if field == 1:
            model.ir_version = length
        elif field == 8:
            model.opset_import.add().ParseFromString(stream.read(length))
        elif field == 7:
            for key, pos, n in _fields(stream, offset, length):
                if key == 5:
                    for attr, _, count in _fields(stream, pos, n):
                        if attr == 8:
                            name = stream.read(count).decode("utf-8")
                            if not name or name in refs:
                                raise ValueError("Invalid or duplicate ONNX initializer")
                            refs[name] = (pos, n)
                            break
                    else:
                        raise ValueError("Unnamed ONNX initializer")
                elif key in (11, 12):
                    target = graph.input if key == 11 else graph.output
                    target.add().ParseFromString(stream.read(n))
                elif key == 1:
                    if n > 48 * 1024**2:
                        raise ValueError("Unexpectedly large node")
                    node = onnx.NodeProto.FromString(stream.read(n))
                    original[node.op_type] += 1
                    node.ClearField("doc_string")
                    node.ClearField("metadata_props")
                    if any(a.t.external_data for a in node.attribute):
                        raise ValueError("Expected a self-contained source encoder")
                    if n > 1024**2:
                        # The exported positional embedding is a 39 MiB Constant.
                        if node.op_type != "Constant" or node.attribute[0].t.data_type != TensorProto.FLOAT:
                            raise ValueError("Unexpected large node type")
                        table = numpy_helper.to_array(node.attribute[0].t)
                        graph.initializer.append(_external(node.output[0], table, data))
                        del table
                    else:
                        graph.node.append(node)
    return model, refs, original


def _rewrite(nodes, load, data):
    """Replace each complete integer chain at its final scale multiply."""
    producer = {out: n for n in nodes for out in n.output}
    consumers = defaultdict(list)
    for node in nodes:
        for name in node.input:
            consumers[name].append(node)
    rewritten, tensors = {}, {}
    for node in nodes:
        if node.op_type not in ("MatMulInteger", "ConvInteger"):
            continue
        x, weight, x_zero, w_zero = node.input
        quant = producer[x]
        cast, = consumers[node.output[0]]
        mul, = consumers[cast.output[0]]
        scale, = [i for i in mul.input if i != cast.output[0]]
        scales = producer[scale]
        if (quant.op_type != "DynamicQuantizeLinear" or quant.output[2] != x_zero
                or cast.op_type != "Cast" or mul.op_type != "Mul" or scales.op_type != "Mul"
                or quant.output[1] not in scales.input):
            raise ValueError(f"Unexpected quantization chain at {node.name}")
        w_scale, = [i for i in scales.input if i != quant.output[1]]
        if weight not in tensors:
            # Both the zero point and scale are scalar in the sherpa-onnx export.
            matrix = numpy_helper.to_array(load(weight)).astype(np.float32)
            matrix -= numpy_helper.to_array(load(w_zero)).item()
            matrix *= numpy_helper.to_array(load(w_scale)).item()
            tensors[weight] = _external(weight + "_fp32", matrix, data)
            del matrix
        op = node.op_type.removesuffix("Integer")
        replacement = helper.make_node(op, [quant.input[0], tensors[weight].name], mul.output, name=node.name + "_fp32")
        replacement.attribute.extend(node.attribute)
        rewritten[mul.output[0]] = replacement
    return rewritten, list(tensors.values())


def _fix_window(graph, frames: int):
    if {i.name for i in graph.input} != {"audio_signal", "length"} or {o.name for o in graph.output} != {
        "outputs", "encoded_lengths"
    }:
        raise ValueError("Expected the two inputs and two outputs of the Parakeet TDT v2 encoder")
    del graph.input[:]
    del graph.output[:]
    graph.input.append(helper.make_tensor_value_info("audio_signal", TensorProto.FLOAT, [1, 128, frames]))
    # Three stride-two convolutions, kernel size 3 and padding 1.
    graph.output.append(helper.make_tensor_value_info("outputs", TensorProto.FLOAT, [1, 1024, (frames + 7) // 8]))
    graph.initializer.append(numpy_helper.from_array(np.array([frames], dtype=np.int64), "length"))


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _build(source: Path, folder: Path, frames: int) -> dict:
    folder.mkdir()
    with source.open("rb") as stream, (folder / "encoder.data").open("xb") as data:
        model, refs, original = _read_graph(stream, source.stat().st_size, data)
        graph = model.graph
        _fix_window(graph, frames)

        def load(name):
            offset, length = refs[name]
            if length > 16 * 1024**2:
                raise ValueError("Unexpectedly large integer tensor")
            stream.seek(offset)
            tensor = TensorProto.FromString(stream.read(length))
            if tensor.external_data or tensor.name != name:
                raise ValueError(f"Expected embedded tensor {name}")
            return tensor

        replacements, weights = _rewrite(graph.node, load, data)
        graph.initializer.extend(weights)
        needed, kept = {"outputs"}, []
        for node in reversed(graph.node):
            if needed.intersection(node.output):
                live = replacements.get(node.output[0], node)
                kept.append(live)
                needed.update(live.input)
        del graph.node[:]
        graph.node.extend(reversed(kept))
        for name in refs:
            if name in needed:
                graph.initializer.append(load(name))
        remaining = {n.op_type for n in graph.node} & {"DynamicQuantizeLinear", "ConvInteger", "MatMulInteger"}
        if remaining or not weights:
            raise ValueError(f"Unsupported integer graph: {remaining}")

    path = folder / "encoder.onnx"
    path.write_bytes(model.SerializeToString())
    onnx.checker.check_model(str(path))
    onnx.shape_inference.infer_shapes(model, strict_mode=True, check_type=True, data_prop=True)
    return {
        "source_sha256": _digest(source),
        "frames": frames,
        "inputs": {"audio_signal": [1, 128, frames]},
        "outputs": {"outputs": [1, 1024, (frames + 7) // 8]},
        "source_operators": dict(original),
        "exported_operators": dict(Counter(n.op_type for n in graph.node)),
        "files": {f.name: {"sha256": _digest(f), "bytes": f.stat().st_size} for f in sorted(folder.iterdir())},
    }


def export(source: Path, out: Path, frames: int) -> dict:
    if not 8 <= frames <= 1500:
        raise ValueError("Expected a fixed speech window between 8 and 1500 frames")
    out.mkdir(parents=True, exist_ok=True)
    folder = out / f"parakeet_f{frames}.onnx"
    manifest = folder.with_suffix(".json")
    if folder.exists() or manifest.exists():
        raise FileExistsError(f"Use a fresh output directory for {folder.name}")
    if shutil.disk_usage(out).free < 4 * source.stat().st_size + 100_000_000:
        raise OSError("Insufficient space for external FP32 weights")
    # A failed conversion must not leave an uploadable, incomplete .onnx directory.
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        staged = Path(tmp) / folder.name
        result = _build(source, staged, frames)
        staged.rename(folder)
    with manifest.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(result, indent=2) + "\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--frames", type=int, default=400)
    args = parser.parse_args()
    print(json.dumps(export(args.source, args.out, args.frames), indent=2))
