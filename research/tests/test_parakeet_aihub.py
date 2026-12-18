"""Small synthetic graphs only. Run in .venv-aihub-models, without uploading anything."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

import numpy as np

if importlib.util.find_spec("onnx") is None:
    raise unittest.SkipTest("The AI Hub environment is required")

import onnx
from onnx import TensorProto, helper, numpy_helper
from onnx.reference import ReferenceEvaluator

from scripts.field_testing.parakeet_aihub import export


def _encoder(path, broken=False):
    nodes, initializers = [], []
    for stage, op, source, shape, options in (
        ("c", "ConvInteger", "audio_signal", (1, 128, 1), {"strides": [8]}),
        ("m", "MatMulInteger", "time_first", (1, 1024), {}),
    ):
        def k(key):
            return stage + "_" + key

        initializers.extend([
            numpy_helper.from_array(np.full(shape, 5, dtype=np.uint8), k("w")),
            numpy_helper.from_array(np.array(3, dtype=np.uint8), k("zero")),
            numpy_helper.from_array(np.array(0.25, dtype=np.float32), k("scale")),
        ])
        nodes.extend([
            helper.make_node("DynamicQuantizeLinear", [source], [k("x"), k("xs"), k("xz")]),
            helper.make_node(op, [k("x"), k("w"), k("xz"), k("zero")], [k("i")], name=stage, **options),
            helper.make_node("Cast", [k("i")], [k("f")], to=TensorProto.FLOAT),
            helper.make_node("Mul", [k("scale"), k("xs")], [k("s")]),
            helper.make_node("Add" if broken else "Mul", [k("s"), k("f")], [k("out")]),
        ])
        if stage == "c":
            nodes.append(helper.make_node("Transpose", ["c_out"], ["time_first"], perm=[0, 2, 1]))
    nodes.extend([
        helper.make_node("Transpose", ["m_out"], ["outputs"], perm=[0, 2, 1]),
        helper.make_node("Identity", ["length"], ["encoded_lengths"]),
    ])
    graph = helper.make_graph(
        nodes, "test",
        [helper.make_tensor_value_info("audio_signal", TensorProto.FLOAT, [1, 128, "frames"]),
         helper.make_tensor_value_info("length", TensorProto.INT64, [1])],
        [helper.make_tensor_value_info("outputs", TensorProto.FLOAT, [1, 1024, "encoded_frames"]),
         helper.make_tensor_value_info("encoded_lengths", TensorProto.INT64, [1])],
        initializer=initializers,
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.metadata_props.add(key="origin", value="local-only")
    onnx.save(model, path)


class ParakeetExportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "encoder.int8.onnx"

    def test_float_weights_strides_and_no_overwrite(self):
        _encoder(self.source)
        result = export(self.source, self.root, 9)
        folder = self.root / "parakeet_f9.onnx"
        self.assertEqual({f.name for f in folder.iterdir()}, {"encoder.onnx", "encoder.data"})
        self.assertEqual(result["exported_operators"], {"Conv": 1, "MatMul": 1, "Transpose": 2})
        model = onnx.load(folder / "encoder.onnx")
        self.assertFalse(model.metadata_props)
        x = np.ones((1, 128, 9), dtype=np.float32)
        x[:, :, -1] = -1
        y, = ReferenceEvaluator(model).run(None, {"audio_signal": x})
        self.assertEqual(y.shape, (1, 1024, 2))
        np.testing.assert_allclose(y[0, :, 0], 32.0)
        np.testing.assert_allclose(y[0, :, 1], -32.0)
        with self.assertRaises(FileExistsError):
            export(self.source, self.root, 9)

    def test_rejects_unknown_dynamic_chain(self):
        _encoder(self.source, broken=True)
        with self.assertRaisesRegex(ValueError, "quantization chain"):
            export(self.source, self.root, 8)
        self.assertFalse((self.root / "parakeet_f8.onnx").exists())

    def test_truncated_graph_and_invalid_windows(self):
        self.source.write_bytes(b"\x3a\x45\x01")
        with self.assertRaisesRegex(ValueError, "Truncated"):
            export(self.source, self.root, 8)
        for frames in (0, 1501):
            with self.assertRaisesRegex(ValueError, "window"):
                export(self.source, self.root, frames)
