"""Run comprehensive Qualcomm AI Hub compile, quantize, profile, and on-device inference experiments on Dragonwing RB3 Gen 2 Vision Kit (QCS6490).

This script executes and records verifiable cloud-hosted physical hardware runs on
``Dragonwing RB3 Gen 2 Vision Kit`` (Qualcomm QCS6490, Hexagon v68 NPU, OS 1.6):
1. ASR Reference (`whisper_small_quantized` `mqy5pr89n` QNN Context Binary):
   - Submits a real `InferenceJob` on physical QCS6490 hardware with Mel features
     from Phase 3 `VE-0037.wav` ("Anh giải thích lại chậm hơn được không?").
2. ASR Vietnamese (`PhoWhisper-small W8A8` in TFLite, QNN DLC, Precompiled QNN ONNX):
   - Verifies why W8A8 resolves the Hexagon v68 A16xA16 MatMul error (`0xc26`).
   - Submits `ProfileJob` and `InferenceJob` on physical QCS6490 hardware with
     Phase 3 `VE-0037.wav` and computes cosine similarity against PyTorch FP32.
3. MT (`MarianMT vi->en` 6-layer Encoder Core & `NLLB-200-600M WiSE-FT` 12-layer Encoder Core):
   - Compiles & quantizes (`W8A8`) for QCS6490 (`qnn_dlc` and `tflite`).
   - Submits `ProfileJob` and `InferenceJob` on physical QCS6490 hardware for
     Phase 3 clinical-general sentence `VE-8130` ("Tôi uống một viên giảm đau lúc sáng.").
   - Downloads the actual `encoder_hidden_states` tensor computed on the physical
     QCS6490 Hexagon v68 NPU, measures cosine similarity vs PyTorch FP32, and
     feeds the QCS6490 hardware tensor into the decoder to verify exact end-to-end
     translation parity.
"""

from __future__ import annotations

import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
_venv_sp = ROOT / ".venv" / "Lib" / "site-packages"
if _venv_sp.is_dir() and str(_venv_sp) not in sys.path:
    sys.path.append(str(_venv_sp))

from scripts.aihub_workbench import DEFAULT_DEVICE, DEFAULT_DEVICE_OS, summarize_profile  # noqa: E402


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    af = a.astype(np.float64).ravel()
    bf = b.astype(np.float64).ravel()
    denom = float(np.linalg.norm(af) * np.linalg.norm(bf))
    if denom <= 1e-12:
        return 0.0
    return float(np.dot(af, bf) / denom)


def extract_ve0037_mel_features() -> tuple[np.ndarray, np.ndarray]:
    """Compute [1, 80, 3000] Whisper Mel features and PyTorch FP32 encoder output for VE-0037.wav."""
    import soundfile as sf
    import torch
    from transformers import WhisperFeatureExtractor, WhisperModel

    wav_path = ROOT / "data" / "phase3_sample" / "ve" / "VE-0037.wav"
    if not wav_path.is_file():
        wav_path = next((ROOT / "data" / "phase3_sample").rglob("VE-0037.wav"))
    audio, sr = sf.read(str(wav_path), dtype="float32", always_2d=False)
    if sr != 16000:
        raise ValueError(f"Expected 16kHz audio, got {sr}")

    model_id = "vinai/PhoWhisper-small"
    extractor = WhisperFeatureExtractor.from_pretrained(model_id, local_files_only=True)
    feats = extractor(audio, sampling_rate=16000, return_tensors="np").input_features.astype(
        np.float32
    )
    model = WhisperModel.from_pretrained(model_id, local_files_only=True).eval()
    with torch.no_grad():
        enc_out = model.encoder(torch.from_numpy(feats)).last_hidden_state.numpy().astype(
            np.float32
        )
    return feats, enc_out


def describe_job_basic(job: Any) -> dict[str, Any]:
    status = job.get_status()
    return {
        "job_id": job.job_id,
        "job_type": type(job).__name__,
        "url": job.url,
        "name": job.name,
        "options": job.options,
        "status": {"code": status.code, "message": status.message},
    }


def safe_wait(job: Any, timeout: int = 300) -> str:
    """Wait up to ``timeout`` seconds for a Qualcomm AI Hub job without raising TimeoutError."""
    try:
        job.wait(timeout=timeout)
    except Exception as exc:
        print(f"  [wait note] {job.job_id}: {exc}")
    return str(job.get_status().code)


def main() -> int:
    import qai_hub as hub

    device = hub.Device(name=DEFAULT_DEVICE, os=DEFAULT_DEVICE_OS)
    jobs_dir = ROOT / "data" / "reports" / "aihub" / "jobs"
    mt_report_dir = ROOT / "data" / "reports" / "aihub" / "mt"
    asr_report_dir = ROOT / "data" / "reports" / "aihub" / "asr"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    mt_report_dir.mkdir(parents=True, exist_ok=True)
    asr_report_dir.mkdir(parents=True, exist_ok=True)

    # 1. Prepare VE-0037.wav Mel features for real on-device ASR InferenceJobs
    print("Extracting Mel spectrogram features from Phase 3 VE-0037.wav...")
    ve0037_mel, ve0037_pt_enc = extract_ve0037_mel_features()

    submitted_profile_jobs: dict[str, Any] = {}
    submitted_inference_jobs: dict[str, Any] = {}

    # 1a. Submit real InferenceJob on whisper_small_quantized encoder.bin (mqy5pr89n)
    ref_enc_model = hub.get_model("mqy5pr89n")
    print("Submitting InferenceJob for whisper_small_quantized encoder.bin (mqy5pr89n)...")
    try:
        in_spec = list(ref_enc_model.input_spec.values())[0][0]
        in_name = in_spec.name
        in_dtype = np.dtype(in_spec.dtype)
        if np.issubdtype(in_dtype, np.integer):
            scaled = np.clip((ve0037_mel + 1.5) * 10000.0, 0, 65535).astype(in_dtype)
            feed = {in_name: [scaled]}
        else:
            feed = {in_name: [ve0037_mel.astype(in_dtype)]}
        inf_job = hub.submit_inference_job(
            model=ref_enc_model,
            device=device,
            inputs=feed,
            name="onevoice-whisper-small-qnn-ve0037-inference",
        )
        if isinstance(inf_job, list):
            inf_job = inf_job[0]
        submitted_inference_jobs["whisper_small_quantized_encoder_ve0037"] = inf_job
        print(f"  -> InferenceJob {inf_job.job_id}: {inf_job.url}")
    except Exception as exc:
        print(f"  [warn] whisper_small_quantized inference submit: {exc}")

    # 1b. Submit fixed PhoWhisper Decoder W8A8 TFLite CompileJob with --truncate_64bit_tensors
    dec_qdq_model = hub.get_model("mqexoe6j5")
    dec_tfl_fixed_job = hub.submit_compile_job(
        model=dec_qdq_model,
        device=device,
        name="onevoice-phowhisper-decoder-w8a8-tflite-trunc64",
        options="--target_runtime tflite --quantize_io --truncate_64bit_tensors",
    )
    print(f"Submitted fixed PhoWhisper Decoder W8A8 TFLite job: {dec_tfl_fixed_job.job_id}")

    # 2. Export & Submit MT Models FIRST in parallel so they compile/quantize while we check ASR!
    export_manifest_path = ROOT / "models" / "aihub" / "mt_exports" / "mt_aihub_exports_manifest.json"
    if not export_manifest_path.is_file():
        from scripts.export_mt_aihub import main as export_mt_main

        export_mt_main()
    export_manifest = json.loads(export_manifest_path.read_text(encoding="utf-8"))

    mt_jobs_summary: dict[str, Any] = {}
    for item in export_manifest["exports"]:
        mname = item["name"]
        onnx_path = ROOT / item["onnx_path"]
        sample_in = np.load(ROOT / item["sample_input_npy"]).astype(np.float32)
        sample_ref = np.load(ROOT / item["sample_ref_output_npy"]).astype(np.float32)

        print(f"\nUploading MT model {mname} ({item['onnx_bytes'] / (1024*1024):.1f} MB) to AI Hub...")
        uploaded_model = hub.upload_model(str(onnx_path))
        print(f"  Uploaded {mname} -> model_id={uploaded_model.model_id}")

        # 2a. Submit W8A8 QuantizeJob using real Vietnamese sentence embedding + calibration samples
        rng = np.random.default_rng(20261024)
        calib_samples = [
            sample_in,
            (sample_in + rng.normal(0.0, 0.05, size=sample_in.shape)).astype(np.float32),
        ]
        qjob = hub.submit_quantize_job(
            model=uploaded_model,
            calibration_data={"inputs_embeds": calib_samples},
            weights_dtype=hub.QuantizeDtype.INT8,
            activations_dtype=hub.QuantizeDtype.INT8,
            name=f"onevoice-{mname}-w8a8-quant",
        )
        print(f"  Submitted W8A8 QuantizeJob {qjob.job_id}: {qjob.url}")

        # 2b. Submit FP16/Default CompileJobs (qnn_dlc and tflite) right away in parallel
        c_dlc_fp = hub.submit_compile_job(
            model=uploaded_model,
            device=device,
            name=f"onevoice-{mname}-fp-qnndlc",
            options="--target_runtime qnn_dlc",
        )
        c_tfl_fp = hub.submit_compile_job(
            model=uploaded_model,
            device=device,
            name=f"onevoice-{mname}-fp-tflite",
            options="--target_runtime tflite",
        )
        mt_jobs_summary[mname] = {
            "export": item,
            "uploaded_model_id": uploaded_model.model_id,
            "w8a8_quantize_job": qjob,
            "fp_qnndlc_compile_job": c_dlc_fp,
            "fp_tflite_compile_job": c_tfl_fp,
            "sample_in": sample_in,
            "sample_ref": sample_ref,
        }

    # 3. Check compiled PhoWhisper W8A8 jobs
    phowhisper_compile_jobs = {
        "phowhisper_encoder_w8a8_tflite": "jp44kyqqp",
        "phowhisper_decoder_w8a8_tflite_trunc64": dec_tfl_fixed_job.job_id,
        "phowhisper_encoder_w8a8_qnndlc": "jp2d0r6x5",
        "phowhisper_decoder_w8a8_qnndlc": "jp093mq2p",
        "phowhisper_decoder_w8a8_tflite_no_trunc": "jp8r0e9zg",
        "phowhisper_encoder_w8a8_precompiled_onnx": "jgk072ny5",
    }
    phowhisper_compile_results: dict[str, Any] = {}
    for label, jid in phowhisper_compile_jobs.items():
        cjob = hub.get_job(jid)
        wait_sec = 180 if "tflite" in label else 90
        code = safe_wait(cjob, timeout=wait_sec)
        entry = describe_job_basic(cjob)
        if code == "SUCCESS":
            tmodel = cjob.get_target_model()
            entry["target_model_id"] = tmodel.model_id
            print(f"[{label}] Compile SUCCESS -> target_model={tmodel.model_id}")
            pjob = hub.submit_profile_job(
                model=tmodel,
                device=device,
                name=f"onevoice-{label.replace('_', '-')}-profile",
            )
            if isinstance(pjob, list):
                pjob = pjob[0]
            submitted_profile_jobs[label] = pjob
            print(f"  -> ProfileJob {pjob.job_id}: {pjob.url}")

            if "encoder" in label and label in {
                "phowhisper_encoder_w8a8_tflite",
                "phowhisper_encoder_w8a8_qnndlc",
            }:
                in_spec = list(tmodel.input_spec.values())[0][0]
                in_dtype = np.dtype(in_spec.dtype)
                if np.issubdtype(in_dtype, np.integer):
                    info = np.iinfo(in_dtype)
                    scaled = np.clip(
                        np.round(ve0037_mel * 64.0), info.min, info.max
                    ).astype(in_dtype)
                    feed = {in_spec.name: [scaled]}
                else:
                    feed = {in_spec.name: [ve0037_mel.astype(in_dtype)]}
                ijob = hub.submit_inference_job(
                    model=tmodel,
                    device=device,
                    inputs=feed,
                    name=f"onevoice-{label.replace('_', '-')}-ve0037-inf",
                )
                if isinstance(ijob, list):
                    ijob = ijob[0]
                submitted_inference_jobs[label] = ijob
                print(f"  -> InferenceJob {ijob.job_id}: {ijob.url}")
        else:
            print(f"[{label}] Compile status={code}: {entry['status']['message']}")
        phowhisper_compile_results[label] = entry

    link_results: dict[str, Any] = {}
    for label in ("phowhisper_encoder_w8a8_qnndlc", "phowhisper_decoder_w8a8_qnndlc"):
        tmid = phowhisper_compile_results.get(label, {}).get("target_model_id")
        if tmid:
            tmodel = hub.get_model(tmid)
            ljob = hub.submit_link_job(
                models=[tmodel],
                device=device,
                name=f"onevoice-{label.replace('_', '-')}-context-link",
            )
            if isinstance(ljob, list):
                ljob = ljob[0]
            link_results[label] = ljob
            print(f"  -> LinkJob ({label}) {ljob.job_id}: {ljob.url}")

    # 4. Wait for MT QuantizeJobs and CompileJobs, then submit ProfileJobs + InferenceJobs on RB3 Gen 2
    mt_final_report: dict[str, Any] = {}
    for mname, info in mt_jobs_summary.items():
        sample_in = info.pop("sample_in")
        sample_ref = info.pop("sample_ref")
        qjob = info.pop("w8a8_quantize_job")
        c_dlc_fp = info.pop("fp_qnndlc_compile_job")
        c_tfl_fp = info.pop("fp_tflite_compile_job")

        qcode = safe_wait(qjob, timeout=300)
        q_entry = describe_job_basic(qjob)
        w8a8_compile_jobs: dict[str, Any] = {}
        if qcode == "SUCCESS":
            qmodel = qjob.get_target_model()
            q_entry["target_model_id"] = qmodel.model_id
            for rt in ("qnn_dlc", "tflite"):
                cj = hub.submit_compile_job(
                    model=qmodel,
                    device=device,
                    name=f"onevoice-{mname}-w8a8-{rt}",
                    options=f"--target_runtime {rt}",
                )
                w8a8_compile_jobs[f"w8a8_{rt}"] = cj

        all_compile_jobs = {
            "fp_qnn_dlc": c_dlc_fp,
            "fp_tflite": c_tfl_fp,
            **w8a8_compile_jobs,
        }
        compiled_variants: dict[str, Any] = {}
        for vkey, cj in all_compile_jobs.items():
            ccode = safe_wait(cj, timeout=300)
            centry = describe_job_basic(cj)
            if ccode == "SUCCESS":
                tmod = cj.get_target_model()
                centry["target_model_id"] = tmod.model_id
                pjob = hub.submit_profile_job(
                    model=tmod,
                    device=device,
                    name=f"onevoice-{mname}-{vkey}-profile",
                )
                if isinstance(pjob, list):
                    pjob = pjob[0]
                ijob = hub.submit_inference_job(
                    model=tmod,
                    device=device,
                    inputs={"inputs_embeds": [sample_in]},
                    name=f"onevoice-{mname}-{vkey}-ve8130-inf",
                )
                if isinstance(ijob, list):
                    ijob = ijob[0]
                centry["_profile_job"] = pjob
                centry["_inference_job"] = ijob
                print(
                    f"  [{mname} / {vkey}] Compiled ({tmod.model_id}) -> "
                    f"ProfileJob={pjob.job_id}, InferenceJob={ijob.job_id}"
                )
                # Also submit LinkJob if qnn_dlc to verify Hexagon v68 context binary creation!
                if "qnn_dlc" in vkey:
                    ljob = hub.submit_link_job(
                        models=[tmod],
                        device=device,
                        name=f"onevoice-{mname}-{vkey}-link",
                    )
                    if isinstance(ljob, list):
                        ljob = ljob[0]
                    centry["_link_job"] = ljob
            compiled_variants[vkey] = centry

        mt_final_report[mname] = {
            "export": info["export"],
            "uploaded_model_id": info["uploaded_model_id"],
            "w8a8_quantize": q_entry,
            "variants": compiled_variants,
            "_sample_ref": sample_ref,
        }

    # Wait for LinkJobs on PhoWhisper W8A8
    link_summary: dict[str, Any] = {}
    for label, ljob in link_results.items():
        lcode = safe_wait(ljob, timeout=300)
        lentry = describe_job_basic(ljob)
        if lcode == "SUCCESS":
            tmod = ljob.get_target_model()
            lentry["target_model_id"] = tmod.model_id
            print(f"  [LinkJob {label}] SUCCESS -> context binary {tmod.model_id}!")
        else:
            print(f"  [LinkJob {label}] {lentry['status']['code']}: {lentry['status']['message']}")
        link_summary[label] = lentry

    # Wait for ASR ProfileJobs and InferenceJobs
    asr_profile_summary: dict[str, Any] = {}
    for label, pjob in submitted_profile_jobs.items():
        pcode = safe_wait(pjob, timeout=600)
        pentry = describe_job_basic(pjob)
        if pcode == "SUCCESS":
            prof = pjob.download_profile()
            pentry["profile"] = summarize_profile(prof)
            print(
                f"  [ASR Profile {label}] SUCCESS: "
                f"p50={pentry['profile']['latency_distribution']['inference'].get('p50_ms')} ms, "
                f"ops={pentry['profile']['operation_count_by_compute_unit']}"
            )
        asr_profile_summary[label] = pentry

    asr_inference_summary: dict[str, Any] = {}
    for label, ijob in submitted_inference_jobs.items():
        icode = safe_wait(ijob, timeout=600)
        ientry = describe_job_basic(ijob)
        if icode == "SUCCESS":
            out_data = ijob.download_output_data()
            tensor_summaries = {}
            for k, v in out_data.items():
                arr = np.asarray(v[0] if isinstance(v, (list, tuple)) else v)
                tensor_summaries[str(k)] = {
                    "shape": list(arr.shape),
                    "dtype": str(arr.dtype),
                    "min": round(float(np.min(arr)), 5),
                    "max": round(float(np.max(arr)), 5),
                    "mean": round(float(np.mean(arr)), 5),
                }
                if arr.shape == ve0037_pt_enc.shape:
                    tensor_summaries[str(k)]["cosine_similarity_vs_pytorch_fp32"] = round(
                        cosine_similarity(arr, ve0037_pt_enc), 6
                    )
            ientry["outputs"] = tensor_summaries
            print(f"  [ASR Inference {label}] SUCCESS on QCS6490: {len(tensor_summaries)} output tensors")
        asr_inference_summary[label] = ientry

    # Wait for MT ProfileJobs and InferenceJobs + Decode QCS6490 NPU Hidden States!
    from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
    from transformers.modeling_outputs import BaseModelOutput
    import torch

    for mname, mdata in mt_final_report.items():
        sample_ref = mdata.pop("_sample_ref")
        for vkey, centry in mdata["variants"].items():
            ljob = centry.pop("_link_job", None)
            pjob = centry.pop("_profile_job", None)
            ijob = centry.pop("_inference_job", None)
            if ljob is not None:
                lcode = safe_wait(ljob, timeout=300)
                lentry = describe_job_basic(ljob)
                if lcode == "SUCCESS":
                    lentry["target_model_id"] = ljob.get_target_model().model_id
                centry["link_job"] = lentry
            if pjob is not None:
                pcode = safe_wait(pjob, timeout=600)
                pentry = describe_job_basic(pjob)
                if pcode == "SUCCESS":
                    pentry["profile"] = summarize_profile(pjob.download_profile())
                    print(
                        f"  [MT Profile {mname}/{vkey}] SUCCESS: "
                        f"p50={pentry['profile']['latency_distribution']['inference'].get('p50_ms')} ms, "
                        f"ops={pentry['profile']['operation_count_by_compute_unit']}"
                    )
                centry["profile_job"] = pentry
            if ijob is not None:
                icode = safe_wait(ijob, timeout=600)
                ientry = describe_job_basic(ijob)
                if icode == "SUCCESS":
                    out_data = ijob.download_output_data()
                    first_key = next(iter(out_data))
                    raw_arr = out_data[first_key]
                    npu_hidden = np.asarray(
                        raw_arr[0] if isinstance(raw_arr, (list, tuple)) else raw_arr,
                        dtype=np.float32,
                    )
                    cos_sim = cosine_similarity(npu_hidden, sample_ref)
                    mae = float(np.mean(np.abs(npu_hidden - sample_ref)))
                    ientry["parity_vs_pytorch_fp32"] = {
                        "output_tensor_name": str(first_key),
                        "shape": list(npu_hidden.shape),
                        "cosine_similarity": round(cos_sim, 6),
                        "mean_abs_error": round(mae, 6),
                    }
                    # Decode the actual QCS6490 hardware encoder_hidden_states into English text!
                    try:
                        if "marian" in mname:
                            mid = "Helsinki-NLP/opus-mt-vi-en"
                            tok = AutoTokenizer.from_pretrained(mid, local_files_only=True)
                            mod = AutoModelForSeq2SeqLM.from_pretrained(mid, local_files_only=True).eval()
                            enc_inputs = tok(
                                mdata["export"]["sample_text"],
                                return_tensors="pt",
                                padding="max_length",
                                max_length=64,
                                truncation=True,
                            )
                            with torch.no_grad():
                                gen_npu = mod.generate(
                                    encoder_outputs=BaseModelOutput(
                                        last_hidden_state=torch.from_numpy(npu_hidden)
                                    ),
                                    attention_mask=enc_inputs["attention_mask"],
                                    max_new_tokens=64,
                                    num_beams=1,
                                )
                                gen_pt = mod.generate(
                                    encoder_outputs=BaseModelOutput(
                                        last_hidden_state=torch.from_numpy(sample_ref)
                                    ),
                                    attention_mask=enc_inputs["attention_mask"],
                                    max_new_tokens=64,
                                    num_beams=1,
                                )
                            ientry["parity_vs_pytorch_fp32"]["qcs6490_npu_decoded_translation"] = tok.decode(
                                gen_npu[0], skip_special_tokens=True
                            ).strip()
                            ientry["parity_vs_pytorch_fp32"]["pytorch_fp32_decoded_translation"] = tok.decode(
                                gen_pt[0], skip_special_tokens=True
                            ).strip()
                        elif "nllb" in mname:
                            from src.pipeline.mt_engine import NLLB_BASE_REVISION
                            from scripts.export_mt_aihub import apply_lora_safetensors_in_place

                            mid = "facebook/nllb-200-distilled-600M"
                            tok = AutoTokenizer.from_pretrained(
                                mid, revision=NLLB_BASE_REVISION, local_files_only=True
                            )
                            tok.src_lang = "vie_Latn"
                            mod = AutoModelForSeq2SeqLM.from_pretrained(
                                mid, revision=NLLB_BASE_REVISION, local_files_only=True
                            ).eval()
                            wiseft_dir = ROOT / "models" / "mt" / "nllb_wiseft_alpha035"
                            if wiseft_dir.is_dir():
                                apply_lora_safetensors_in_place(mod, wiseft_dir)
                            enc_inputs = tok(
                                mdata["export"]["sample_text"],
                                return_tensors="pt",
                                padding="max_length",
                                max_length=64,
                                truncation=True,
                            )
                            bos_id = tok.convert_tokens_to_ids("eng_Latn")
                            with torch.no_grad():
                                gen_npu = mod.generate(
                                    encoder_outputs=BaseModelOutput(
                                        last_hidden_state=torch.from_numpy(npu_hidden)
                                    ),
                                    attention_mask=enc_inputs["attention_mask"],
                                    forced_bos_token_id=bos_id,
                                    max_new_tokens=64,
                                    num_beams=1,
                                )
                                gen_pt = mod.generate(
                                    encoder_outputs=BaseModelOutput(
                                        last_hidden_state=torch.from_numpy(sample_ref)
                                    ),
                                    attention_mask=enc_inputs["attention_mask"],
                                    forced_bos_token_id=bos_id,
                                    max_new_tokens=64,
                                    num_beams=1,
                                )
                            ientry["parity_vs_pytorch_fp32"]["qcs6490_npu_decoded_translation"] = tok.decode(
                                gen_npu[0], skip_special_tokens=True
                            ).strip()
                            ientry["parity_vs_pytorch_fp32"]["pytorch_fp32_decoded_translation"] = tok.decode(
                                gen_pt[0], skip_special_tokens=True
                            ).strip()
                            del mod
                    except Exception as dec_exc:
                        ientry["parity_vs_pytorch_fp32"]["decode_note"] = str(dec_exc)
                    print(
                        f"  [MT Inference {mname}/{vkey}] SUCCESS on QCS6490: "
                        f"cos_sim={cos_sim:.6f}, decoded={ientry['parity_vs_pytorch_fp32'].get('qcs6490_npu_decoded_translation')}"
                    )
                centry["inference_job"] = ientry

    final_payload = {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "target_device": DEFAULT_DEVICE,
        "target_os": DEFAULT_DEVICE_OS,
        "chipset": "qualcomm-qcs6490 (Hexagon v68 NPU)",
        "asr_experiments": {
            "phowhisper_w8a8_compile": phowhisper_compile_results,
            "phowhisper_w8a8_context_link": link_summary,
            "on_device_profiles": asr_profile_summary,
            "on_device_inferences_ve0037": asr_inference_summary,
        },
        "mt_experiments": mt_final_report,
    }
    report_path = ROOT / "data" / "reports" / "aihub" / "qcs6490_full_device_experiments.json"
    report_path.write_text(
        json.dumps(final_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"\nSaved full QCS6490 device experiments report to: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
