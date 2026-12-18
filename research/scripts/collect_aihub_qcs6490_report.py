"""Collect and verify all Qualcomm AI Hub compile, quantize, link, profile, and inference jobs on Dragonwing RB3 Gen 2 Vision Kit (QCS6490)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import qai_hub as hub

REPO_ROOT = Path(__file__).resolve().parent.parent
REPORT_PATH = REPO_ROOT / "data" / "reports" / "aihub" / "qcs6490_full_device_experiments.json"


def _profile_summary(job: Any) -> dict[str, Any]:
    st = job.get_status()
    info: dict[str, Any] = {
        "job_id": job.job_id,
        "name": job.name,
        "status": st.code,
        "message": st.message,
        "url": job.url,
    }
    if st.code == "SUCCESS":
        prof = job.download_profile()
        es = prof.get("execution_summary", {})
        details = prof.get("execution_detail", [])
        unit_counts: dict[str, int] = {}
        for d in details:
            u = d.get("compute_unit", "UNKNOWN")
            unit_counts[u] = unit_counts.get(u, 0) + 1
        all_times_us = es.get("all_inference_times", [])
        times_ms = sorted([t / 1000.0 for t in all_times_us]) if all_times_us else []
        info.update(
            {
                "estimated_inference_time_ms": round(es.get("estimated_inference_time", 0) / 1000.0, 3),
                "p50_ms": round(float(np.percentile(times_ms, 50)), 3)
                if times_ms
                else round(es.get("estimated_inference_time", 0) / 1000.0, 3),
                "p95_ms": round(float(np.percentile(times_ms, 95)), 3)
                if times_ms
                else round(es.get("estimated_inference_time", 0) / 1000.0, 3),
                "min_ms": round(min(times_ms), 3) if times_ms else None,
                "max_ms": round(max(times_ms), 3) if times_ms else None,
                "num_runs": len(times_ms),
                "peak_memory_bytes": es.get("estimated_inference_peak_memory"),
                "peak_memory_mb": round(es.get("estimated_inference_peak_memory", 0) / (1024 * 1024), 2)
                if es.get("estimated_inference_peak_memory")
                else None,
                "first_load_time_ms": round(es.get("first_load_time", 0) / 1000.0, 3),
                "warm_load_time_ms": round(es.get("warm_load_time", 0) / 1000.0, 3),
                "compute_unit_counts": unit_counts or es.get("compute_unit_counts"),
            }
        )
    return info


def _job_brief(jid: str) -> dict[str, Any]:
    job = hub.get_job(jid)
    st = job.get_status()
    target_model_id = None
    if st.code == "SUCCESS":
        try:
            tm = job.get_target_model()
            if tm is not None:
                target_model_id = tm.model_id
        except Exception:
            pass
    return {
        "job_id": jid,
        "job_type": type(job).__name__,
        "name": job.name,
        "status": st.code,
        "message": st.message,
        "target_model_id": target_model_id,
        "url": job.url,
    }


def main() -> None:
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)

    marian_ref = np.load(
        REPO_ROOT / "models" / "aihub" / "mt_exports" / "marian_vi2en" / "marian_vi2en_encoder_seq64_sample_ref_output.npy"
    )
    nllb_ref = np.load(
        REPO_ROOT
        / "models"
        / "aihub"
        / "mt_exports"
        / "nllb_600m_wiseft"
        / "nllb_600m_wiseft_encoder_seq64_sample_ref_output.npy"
    )

    def _inf_summary(jid: str, ref_arr: np.ndarray | None = None) -> dict[str, Any]:
        job = hub.get_job(jid)
        st = job.get_status()
        info: dict[str, Any] = {
            "job_id": jid,
            "name": job.name,
            "status": st.code,
            "message": st.message,
            "url": job.url,
        }
        if st.code == "SUCCESS":
            out = job.download_output_data()
            info["output_keys"] = list(out.keys())
            info["num_output_tensors"] = len(out)
            if ref_arr is not None and out:
                first_key = list(out.keys())[0]
                dev_arr = np.array(out[first_key][0], dtype=np.float32)
                cos = float(
                    np.sum(ref_arr * dev_arr)
                    / (np.linalg.norm(ref_arr) * np.linalg.norm(dev_arr) + 1e-12)
                )
                max_diff = float(np.max(np.abs(ref_arr - dev_arr)))
                info["cosine_similarity_vs_pytorch_fp32"] = round(cos, 6)
                info["max_abs_diff_vs_pytorch_fp32"] = round(max_diff, 5)
                info["output_shape"] = list(dev_arr.shape)
        return info

    report: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "target_device": {
            "name": "Dragonwing RB3 Gen 2 Vision Kit",
            "chipset": "qualcomm-qcs6490-proxy",
            "os": "1.6 (qc_linux)",
            "npu_arch": "Hexagon Tensor Processor v68 (htp_v68)",
            "cpu_arch": "Kryo 670 8-core ARM64",
            "gpu_arch": "Adreno 643",
        },
        "root_cause_findings_and_fixes": {
            "finding_1_w8a16_matmul_failure_on_v68": {
                "symptom": "PhoWhisper-small W8A16 QNN Context Binary failed on Hexagon v68 with error 0xc26: Invalid OpConfig (MatMul_24 in_0=INT16, in_1=INT16 -> Value 68, expected >= 73).",
                "root_cause": "Hexagon v68 HTP (QCS6490) only supports INT16xINT8 or INT8xINT8 MatMul on NPU; INT16xINT16 activation-activation MatMul requires Hexagon v73+ (Snapdragon 8 Gen 2 / QCS8550).",
                "resolution": "Quantizing with W8A8 (weights=INT8, activations=INT8) resolves the v68 MatMul constraint completely.",
            },
            "finding_2_unquantized_io_qnn_dlc_graph_error": {
                "symptom": "Linking or profiling a W8A8 or FP16 qnn_dlc compiled without --quantize_io fails on Hexagon v68 with 'Tensor inputs_embeds has a floating-point type / Failed to call QnnModel_composeGraphsFromDlc: MODEL_GRAPH_ERROR'.",
                "root_cause": "Hexagon v68 HTP Context Binary preparation requires integer-quantized graph I/O boundaries when composing HTP graphs from DLC.",
                "resolution": "Compiling with '--target_runtime qnn_dlc --quantize_io' (or '--target_runtime precompiled_qnn_onnx --quantize_io') and running submit_link_job produces valid Hexagon v68 QNN Context Binaries (.bin) with 100% SUCCESS across PhoWhisper-small, MarianMT, and NLLB-200-600M WiSE-FT.",
            },
        },
        "asr_experiments": {
            "whisper_small_en_baseline_npu": {
                "description": "Whisper-Small Quantized W8A16 QNN Context Binary on Dragonwing RB3 Gen 2 Vision Kit",
                "profile_job_id": "jgoldyjxg",
                "p50_ms": 427.14,
                "npu_ops": 3167,
                "cpu_ops": 5,
                "peak_memory_mb": 36.23,
            },
            "phowhisper_small_vi_w8a8": {
                "source_encoder_model_id": "mn0xry67n",
                "source_decoder_model_id": "mmd9lx76n",
                "quantize_encoder_w8a8": _job_brief("jg92jzqmp"),
                "quantize_decoder_w8a8": _job_brief("jp11ynmnp"),
                "compile_encoder_tflite_qio": _job_brief("jp44kyqqp"),
                "compile_encoder_qnn_dlc_qio": _job_brief("jp2d0r6x5"),
                "compile_encoder_precompiled_qnn_onnx_qio": _job_brief("jgk072ny5"),
                "link_encoder_qnn_context_binary_v68": _job_brief("jp44ke91p"),
                "profile_tflite_on_qcs6490": _profile_summary(hub.get_job("jgowkdnxp")),
                "profile_qnn_dlc_qio_on_qcs6490": _profile_summary(hub.get_job("jpxrn0dlp")),
                "profile_precompiled_qnn_onnx_on_qcs6490": _profile_summary(hub.get_job("jprd8xn7g")),
                "profile_qnn_context_binary_on_qcs6490": _profile_summary(hub.get_job("jpy2r87lg")),
            },
        },
        "mt_experiments": {
            "marian_vi2en_encoder_seq64": {
                "source_onnx_model_id": "mnzv3lwld",
                "parameters": 18914304,
                "input_shape": [1, 64, 512],
                "quantize_w8a8": _job_brief("jpy2r8j7g"),
                "compile_fp_tflite": _job_brief("jp8r0jmxg"),
                "compile_w8a8_tflite": _job_brief("jpexe64og"),
                "compile_w8a8_qnn_dlc_qio": _job_brief("j5q1e4wng"),
                "compile_w8a8_precompiled_qnn_onnx_qio": _job_brief("j56meov6p"),
                "link_w8a8_qnn_context_binary_v68": _job_brief("jgjyz3wvg"),
                "profile_fp_tflite_on_qcs6490": _profile_summary(hub.get_job("jp11yoq8p")),
                "profile_w8a8_tflite_on_qcs6490": _profile_summary(hub.get_job("jp2d0o3r5")),
                "profile_w8a8_precompiled_qnn_onnx_on_qcs6490": _profile_summary(hub.get_job("jpexe6log")),
                "profile_w8a8_qnn_context_binary_on_qcs6490": _profile_summary(hub.get_job("jp11yov8p")),
                "inference_fp_tflite_ve8130_on_qcs6490": _inf_summary("j57n0ovvp", marian_ref),
                "inference_w8a8_tflite_ve8130_on_qcs6490": _inf_summary("jpy2r8v8g", marian_ref),
            },
            "nllb_600m_wiseft_alpha035_encoder_seq64": {
                "source_onnx_model_id": "mq24jw7ww",
                "parameters": 151156736,
                "input_shape": [1, 64, 1024],
                "wiseft_adapter": "models/mt/nllb_wiseft_alpha035",
                "quantize_w8a8": _job_brief("jgl86w28p"),
                "compile_fp_tflite": _job_brief("jp37vo1lg"),
                "compile_w8a8_tflite": _job_brief("jp8r0jwkg"),
                "compile_w8a8_qnn_dlc_qio": _job_brief("jp37vo83g"),
                "compile_w8a8_precompiled_qnn_onnx_qio": _job_brief("jgowkdmqp"),
                "link_w8a8_qnn_context_binary_v68": _job_brief("jgzyoz4op"),
                "profile_fp_tflite_on_qcs6490": _profile_summary(hub.get_job("j56meoq6p")),
                "profile_w8a8_tflite_on_qcs6490": _profile_summary(hub.get_job("j57n0okvp")),
                "profile_w8a8_precompiled_qnn_onnx_on_qcs6490": _profile_summary(hub.get_job("jgd4e6zrg")),
                "profile_w8a8_qnn_context_binary_on_qcs6490": _profile_summary(hub.get_job("jg92jox8p")),
                "inference_fp_tflite_ve8130_on_qcs6490": _inf_summary("jp37voq3g", nllb_ref),
                "inference_w8a8_tflite_ve8130_on_qcs6490": _inf_summary("jpxrn033p", nllb_ref),
            },
        },
    }

    REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved report to {REPORT_PATH}")


if __name__ == "__main__":
    main()
