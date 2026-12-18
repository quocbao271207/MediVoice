"""Prepare a one-sample W8A8 QDQ fixture for the MT + sign scheduling probe only."""

from __future__ import annotations

import argparse
import hashlib
import tempfile
from pathlib import Path

from scripts.field_testing.marian_fixture import EXPORT, MODEL_CAP, STEM, sample_tensor
from src.pipeline.durable_file import write_durable_bytes_exclusive
from src.utils.bounded_file import read_stable_regular_file


def prepare(output: Path) -> None:
    import onnx
    from onnxruntime.quantization import CalibrationDataReader, QuantType, quantize
    from onnxruntime.quantization.execution_providers.qnn import get_qnn_qdq_config, qnn_preprocess_model

    class SmokeSample(CalibrationDataReader):
        def __init__(self):
            self.sample = {"inputs_embeds": sample_tensor("input")}

        def get_next(self):
            sample, self.sample = self.sample, None
            return sample

    source = EXPORT / f"{STEM}.onnx"
    with tempfile.TemporaryDirectory() as temp:
        staged = Path(temp) / "preprocessed.onnx"
        if qnn_preprocess_model(source, staged, fuse_layernorm=True):
            source = staged
        config = get_qnn_qdq_config(
            source, SmokeSample(), activation_type=QuantType.QUInt8, weight_type=QuantType.QUInt8
        )
        candidate = Path(temp) / "marian.qdq.onnx"
        quantize(source, candidate, config)
        payload = read_stable_regular_file(candidate, maximum_bytes=MODEL_CAP, label="QDQ model")
        model = onnx.load_model_from_string(payload)
        onnx.checker.check_model(model)
        if not {"QuantizeLinear", "DequantizeLinear"} <= {node.op_type for node in model.graph.node}:
            raise ValueError("Missing QDQ operators")
    write_durable_bytes_exclusive(output, payload, maximum_bytes=MODEL_CAP, label="Marian QDQ smoke")
    print(f"Scheduling only, calibration n=1. SHA256={hashlib.sha256(payload).hexdigest()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    prepare(parser.parse_args().output)
