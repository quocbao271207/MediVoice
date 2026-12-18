"""Run with .venv-aihub-models/Scripts/python.exe -m unittest discover -s tests -p test_asr_encoder_htp_finite.py."""

import json
import tempfile
import unittest
from pathlib import Path

from scripts.field_testing import asr_encoder_htp_finite as finite

try:
    import onnx
    from onnx import TensorProto, helper
except ImportError:
    onnx = None


def guarded_model(duplicate_scale=0.125, sentinel=float("inf"), one=8):
    nodes = []

    def op(kind, name, *inputs):
        nodes.append(helper.make_node(kind, inputs, [name], name=name))
        return name

    def block(kind, name, *inputs, scale="scale"):
        value = op(kind, name, *inputs)
        q = op("QuantizeLinear", name + "_q", value, scale, "zero")
        return op("DequantizeLinear", name + "_dq", q, scale, "zero")

    constants = [
        helper.make_tensor("scale", TensorProto.FLOAT, [], [0.125]),
        helper.make_tensor("copy", TensorProto.FLOAT, [], [duplicate_scale]),
        helper.make_tensor("inf", TensorProto.FLOAT, [], [sentinel]),
        helper.make_tensor("unit", TensorProto.UINT8, [], [one]),
        helper.make_tensor("zero", TensorProto.UINT8, [], [0]),
    ]
    invalid = op("DequantizeLinear", "sentinel", "zero", "inf", "zero")
    constant = op("DequantizeLinear", "one", "unit", "scale", "zero")
    x = "x"
    for i in (1, 2):
        prefix = f"layer{i}/"
        relu = block("Relu", prefix + "sp_relu", x)
        absolute = block("Abs", prefix + "sp_abs", x)
        neg = block("Neg", prefix + "sp_neg", absolute)
        exp = block("Exp", prefix + "sp_exp", neg)
        add = block("Add", prefix + "sp_1p", exp, constant)
        log = block("Log", prefix + "sp_log", add)
        result = block("Add", prefix + "sp_sum", relu, log)
        condition = op("Equal", prefix + "condition", result, invalid)
        x = block("Where", prefix + "guard", condition, x, result, scale="copy")
    op("Identity", "y", x)
    graph = helper.make_graph(nodes, "guarded",
                              [helper.make_tensor_value_info("x", TensorProto.FLOAT, [1])],
                              [helper.make_tensor_value_info("y", TensorProto.FLOAT, [1])], constants)
    return helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])


@unittest.skipUnless(onnx is not None, "Requires ONNX from .venv-aihub-models")
class FiniteGraphTests(unittest.TestCase):
    def test_removes_only_shared_guards_and_matching_requantizers(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "encoder_f408.a8w8.qdq.onnx"
            onnx.save(guarded_model(), src)
            initial = finite.sha256(src)
            report = finite.clean(src, Path(tmp))
            dst = Path(report["output"])
            changed = onnx.load(dst)
            self.assertEqual(report["source_sha256"], initial)
            self.assertEqual(finite.sha256(src), initial)
            self.assertEqual(report["output_sha256"], finite.sha256(dst))
            self.assertEqual(report["guards_removed"], 2)
            self.assertEqual(report["nodes_before"] - report["nodes_after"], 9)
            self.assertEqual(changed.graph.node[-1].input[0], "layer2/sp_sum_dq")
            self.assertEqual(json.loads((Path(tmp) / "encoder_f408.a8w8_finite.json").read_text()), report)
            with self.assertRaises(FileExistsError):
                finite.clean(src, Path(tmp))
            with self.assertRaisesRegex(ValueError, "sentinel"):
                finite.strip_guards(changed)

    def test_refuses_nonmatching_quantization(self):
        with self.assertRaisesRegex(ValueError, "Different quantization"):
            finite.strip_guards(guarded_model(duplicate_scale=0.25))

    def test_refuses_different_log_argument(self):
        with self.assertRaisesRegex(ValueError, "Expected log"):
            finite.strip_guards(guarded_model(one=0))

    def test_refuses_wrong_sentinel(self):
        for value in (float("nan"), float("-inf"), 0.0):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "sentinel"):
                finite.strip_guards(guarded_model(sentinel=value))

    def test_refuses_other_uses_of_infinity(self):
        model = guarded_model()
        model.graph.node.append(helper.make_node("Identity", ["sentinel"], ["also_used"]))
        with self.assertRaisesRegex(ValueError, "Unexpected use"):
            finite.strip_guards(model)

    def test_refuses_reversed_where(self):
        model = guarded_model()
        where = next(n for n in model.graph.node if n.op_type == "Where")
        where.input[1], where.input[2] = where.input[2], where.input[1]
        with self.assertRaisesRegex(ValueError, "Wrong guard direction"):
            finite.strip_guards(model)
