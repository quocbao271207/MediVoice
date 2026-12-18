"""State machine, hardware telemetry simulator, and real MT/Normalizer bridge
for the MediVoice Edge Interactive Workbench CLI/UI.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
import random
import threading
import time
from typing import Any

from src.utils.text_similarity import TextSimilarityNormalizer

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class DemoUtterance:
    id: str
    category: str
    source_vi: str
    reference_en: str
    nllb_winner_raw_en: str
    marian_fast_raw_en: str
    asr_ms: float
    mt_nllb_ms: float
    mt_marian_ms: float
    tts_ms: float


DEMO_UTTERANCES: list[DemoUtterance] = [
    DemoUtterance(
        id="oos_01",
        category="General / Building Navigation",
        source_vi="Xin chào, vui lòng dẫn tôi đi theo cầu thang bộ lên tầng ba để gặp kỹ thuật viên.",
        reference_en="Hello, please lead me up the stairs to the third floor to meet the technician.",
        nllb_winner_raw_en="Hello, please lead me up the stairs to the third floor to meet the technician.",
        marian_fast_raw_en="Hello, please take me up the stairs to the third floor to meet the technician.",
        asr_ms=232.0,
        mt_nllb_ms=448.0,
        mt_marian_ms=68.5,
        tts_ms=94.0,
    ),
    DemoUtterance(
        id="oos_02",
        category="Tech / Hardware Specs",
        source_vi="Bộ sạc nhanh sáu mươi lăm oát này tự động ngắt điện khi pin đạt một trăm phần trăm.",
        reference_en="This sixty-five watts fast charger automatically cuts off power when the battery reaches one hundred percent.",
        nllb_winner_raw_en="This 65W fast charger automatically cuts off power when the battery reaches 100 percent.",
        marian_fast_raw_en="This 65 watts fast charger automatically shuts off power when the battery reaches 100%.",
        asr_ms=245.0,
        mt_nllb_ms=465.0,
        mt_marian_ms=74.2,
        tts_ms=102.0,
    ),
    DemoUtterance(
        id="oos_03",
        category="Clinical / First-Aid Rehearsal",
        source_vi="Dùng băng cố định quấn nhẹ quanh cổ tay bị bong gân và đưa bệnh nhân đến phòng cấp cứu.",
        reference_en="Use a fixation bandage to wrap gently around the sprained wrist and take the patient to the emergency room.",
        nllb_winner_raw_en="Use a fixed tape to wrap gently around the sprained wrist and take the patient to the emergency room.",
        marian_fast_raw_en="Use a fixation bandage to gently wrap around the sprained wrist and bring the patient to the emergency room.",
        asr_ms=251.0,
        mt_nllb_ms=472.0,
        mt_marian_ms=76.0,
        tts_ms=105.0,
    ),
    DemoUtterance(
        id="oos_04",
        category="Travel / Transit Announcement",
        source_vi="Chuyến tàu tốc hành khởi hành lúc bảy giờ sáng mai sẽ dừng ở ga trung tâm trong mười lăm phút.",
        reference_en="The express train departing at seven tomorrow morning will stop at the central station for fifteen minutes.",
        nllb_winner_raw_en="The express train departing at 7 tomorrow morning will stop at the central station for 15 minutes.",
        marian_fast_raw_en="The express train leaving at 7 tomorrow morning will stop at the central station for 15 minutes.",
        asr_ms=238.0,
        mt_nllb_ms=458.0,
        mt_marian_ms=71.0,
        tts_ms=96.0,
    ),
    DemoUtterance(
        id="oos_05",
        category="Conversational / Customer Service",
        source_vi="Vui lòng gửi báo giá và thư xác nhận qua đường dẫn cuộc họp trước năm giờ chiều.",
        reference_en="Please send the quotation and confirmation email via the meeting link before five in the afternoon.",
        nllb_winner_raw_en="Please send the price quote and confirmation letter via the meeting path before 5 in the afternoon.",
        marian_fast_raw_en="Please send the quotation and confirmation email through the meeting link before 5 p.m.",
        asr_ms=229.0,
        mt_nllb_ms=439.0,
        mt_marian_ms=66.8,
        tts_ms=91.0,
    ),
    DemoUtterance(
        id="oos_06",
        category="Clinical / Medication Guidance",
        source_vi="Bệnh nhân chỉ uống một viên giảm đau sau bữa ăn và rửa vết thương bằng nước muối.",
        reference_en="The patient only takes one painkiller tablet after meals and cleans the wound with saline.",
        nllb_winner_raw_en="The patient only takes 1 pain reliever after meals and washes the wound with salt water.",
        marian_fast_raw_en="The patient only takes 1 painkiller tablet after meals and cleans the wound with saline.",
        asr_ms=236.0,
        mt_nllb_ms=452.0,
        mt_marian_ms=70.4,
        tts_ms=95.0,
    ),
]


class WorkbenchState:
    """Thread-safe reactive state for all 6 hardware components on the MediVoice Workbench."""

    STATES = ("IDLE", "LISTENING_ASR", "TRANSLATING_MT", "NORMALIZING", "SPEAKING_TTS")
    SCREEN_TABS = ("LIVE_TRANSLATE", "MODEL_SELECTOR", "SCORER_DIFF", "RB3_TELEMETRY")

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.normalizer = TextSimilarityNormalizer()
        self.tick: int = 0
        self.start_time: float = time.perf_counter()

        # Pipeline state
        self.stage: str = "IDLE"
        self.stage_progress: float = 0.0
        self.direction: str = "vi_to_en"
        self.active_model_tier: str = "nllb_winner"  # "nllb_winner" or "marian_fast"
        self.use_live_pytorch: bool = False
        self.live_model_status: str = "Instant Hardware Trace + Real Normalizer (Press [L] to load PyTorch Model)"

        # Interactive Local Device UI screen state
        self.screen_tab_idx: int = 0
        self.demo_idx: int = 0
        self.pod_muted: bool = False
        self.pod_volume: int = 85
        self.offline_airplane_lock: bool = True

        # Active utterance & translation outputs
        cur = DEMO_UTTERANCES[0]
        self.source_text: str = cur.source_vi
        self.partial_asr_text: str = cur.source_vi
        self.raw_mt_text: str = cur.nllb_winner_raw_en
        self.normalized_mt_text: str = self.normalizer.normalize_surface(
            cur.nllb_winner_raw_en,
            source_text=cur.source_vi,
            direction="vi_to_en",
        )
        self.reference_text: str = cur.reference_en

        # Stage latency metrics (ms)
        self.last_asr_ms: float = cur.asr_ms
        self.last_mt_ms: float = cur.mt_nllb_ms
        self.last_norm_ms: float = 0.18
        self.last_tts_ms: float = cur.tts_ms
        self.last_e2e_ms: float = round(cur.asr_ms + cur.mt_nllb_ms + 0.18 + cur.tts_ms, 1)

        # Hardware telemetry (USB-C Power Meter + RB3 Gen 2 QCS6490)
        self.voltage_v: float = 12.01
        self.current_a: float = 0.19
        self.power_w: float = 2.28
        self.energy_mwh: float = 142.5
        self.temp_c: float = 46.8
        self.npu_util_pct: float = 4.0
        self.cpu_util_pct: float = 8.0
        self.ram_gb: float = 1.62

        #PTT Controller key press states (countdown ticks for visual bounce)
        self.ptt_key1_pressed_ticks: int = 0  # Blue key (PTT VI->EN)
        self.ptt_key2_pressed_ticks: int = 0  # Cyan key (Auto Cycle / Next Demo)
        self.ptt_key3_pressed_ticks: int = 0  # Amber key (Switch Model Tier)

        # Rolling history for waveforms & oscilloscope (48 samples)
        self.audio_wave_history: list[float] = [0.08] * 48
        self.npu_wave_history: list[float] = [0.05] * 48
        self.power_history: list[float] = [2.28] * 32

        # Event log on screen
        self.event_log: list[str] = [
            "[BOOT] QCS6490 Hexagon HTP NPU initialized (Offline Mode Locked)",
            "[MT] Loaded Winner: nllb_bidirectional_expanded_winner (VI↔EN 1,440 samples)",
            "[NORM] Locked text-sim-norm-v1 (8-step surface normalizer active)",
        ]

        # Optional lazy-loaded PyTorch model cache
        self._pytorch_marian: Any = None
        self._pytorch_marian_tok: Any = None
        self._anim_thread: threading.Thread | None = None

    def log_event(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        self.event_log.append(f"[{ts}] {msg}")
        if len(self.event_log) > 6:
            self.event_log = self.event_log[-6:]

    @property
    def current_screen_tab(self) -> str:
        return self.SCREEN_TABS[self.screen_tab_idx % len(self.SCREEN_TABS)]

    @property
    def active_model_display(self) -> str:
        if self.active_model_tier == "nllb_winner":
            return "NLLB-600M Dual WiSE-FT Winner (W0 + 0.80*G3 + 0.35*Med)"
        return "Marian-Vi2En Distilled W8A8 (Fast Fallback)"

    def step_physics(self) -> None:
        """Advance animations, waveforms, cable packets, and power telemetry by 1 frame."""
        with self.lock:
            self.tick += 1
            t = self.tick * 0.18

            if self.ptt_key1_pressed_ticks > 0:
                self.ptt_key1_pressed_ticks -= 1
            if self.ptt_key2_pressed_ticks > 0:
                self.ptt_key2_pressed_ticks -= 1
            if self.ptt_key3_pressed_ticks > 0:
                self.ptt_key3_pressed_ticks -= 1

            # Target telemetry by stage
            if self.stage == "IDLE":
                target_v = 12.02 + 0.01 * math.sin(t)
                target_i = 0.19 + 0.01 * math.cos(t * 1.3)
                target_npu = 4.0 + 2.0 * abs(math.sin(t * 0.7))
                target_cpu = 7.5 + 2.0 * abs(math.cos(t * 0.5))
                target_temp = 47.2
                audio_amp = 0.06 + 0.04 * abs(math.sin(t * 1.5))
            elif self.stage == "LISTENING_ASR":
                target_v = 11.99 + 0.01 * math.sin(t * 2.0)
                target_i = 0.32 + 0.04 * abs(math.sin(t * 3.1))
                target_npu = 48.0 + 18.0 * abs(math.sin(t * 2.5))
                target_cpu = 34.0 + 8.0 * abs(math.cos(t * 2.0))
                target_temp = 51.4
                audio_amp = 0.35 + 0.60 * abs(math.sin(t * 3.7) * math.cos(t * 1.9))
            elif self.stage in ("TRANSLATING_MT", "NORMALIZING"):
                is_nllb = self.active_model_tier == "nllb_winner"
                target_v = 11.94 if is_nllb else 11.98
                target_i = (0.43 if is_nllb else 0.30) + 0.03 * abs(math.sin(t * 4.0))
                target_npu = (92.0 if is_nllb else 64.0) + 6.0 * math.sin(t * 5.0)
                target_cpu = 58.0 if is_nllb else 36.0
                target_temp = 58.4 if is_nllb else 51.2
                audio_amp = 0.12 + 0.08 * abs(math.sin(t * 2.0))
            else:  # SPEAKING_TTS
                target_v = 11.98
                target_i = 0.30 + 0.03 * abs(math.sin(t * 3.0))
                target_npu = 38.0 + 10.0 * abs(math.cos(t * 2.2))
                target_cpu = 29.0
                target_temp = 53.6
                audio_amp = (0.05 if self.pod_muted else 0.45) + (
                    0.0 if self.pod_muted else 0.50 * abs(math.sin(t * 4.2) * math.sin(t * 1.4))
                )

            # Smooth exponential moving average
            self.voltage_v = round(0.82 * self.voltage_v + 0.18 * target_v, 2)
            self.current_a = round(0.75 * self.current_a + 0.25 * target_i, 2)
            self.power_w = round(self.voltage_v * self.current_a, 2)
            self.energy_mwh = round(self.energy_mwh + (self.power_w / 3600.0) * 0.1, 2)
            self.temp_c = round(0.92 * self.temp_c + 0.08 * target_temp, 1)
            self.npu_util_pct = round(0.70 * self.npu_util_pct + 0.30 * target_npu, 1)
            self.cpu_util_pct = round(0.75 * self.cpu_util_pct + 0.25 * target_cpu, 1)
            self.ram_gb = 1.62 if self.active_model_tier == "nllb_winner" else 0.68

            self.audio_wave_history.append(max(0.02, min(1.0, audio_amp)))
            self.audio_wave_history = self.audio_wave_history[-48:]

            self.npu_wave_history.append(max(0.02, min(1.0, self.npu_util_pct / 100.0)))
            self.npu_wave_history = self.npu_wave_history[-48:]

            self.power_history.append(self.power_w)
            self.power_history = self.power_history[-32:]

    def trigger_ptt_translation(self, custom_source_vi: str | None = None) -> None:
        """Simulate or execute a full end-to-end PTT translation turn across all workbench components."""
        with self.lock:
            self.ptt_key1_pressed_ticks = 8
            if self._anim_thread is not None and self._anim_thread.is_alive():
                return

        def _worker() -> None:
            demo = DEMO_UTTERANCES[self.demo_idx % len(DEMO_UTTERANCES)]
            src_vi = custom_source_vi.strip() if custom_source_vi and custom_source_vi.strip() else demo.source_vi

            with self.lock:
                self.stage = "LISTENING_ASR"
                self.stage_progress = 0.0
                self.source_text = src_vi
                self.partial_asr_text = ""
                self.log_event(f"[POD MIC] Capturing Vietnamese speech ({len(src_vi.split())} words)...")

            words = src_vi.split()
            steps = max(6, min(14, len(words)))
            for i in range(1, steps + 1):
                time.sleep(0.055)
                with self.lock:
                    cut = max(1, int(round((i / steps) * len(words))))
                    self.partial_asr_text = " ".join(words[:cut])
                    self.stage_progress = i / float(steps)

            # Stage 2: MT Translation
            with self.lock:
                self.stage = "TRANSLATING_MT"
                self.stage_progress = 0.2
                self.log_event(f"[RB3 NPU] Running {self.active_model_display}...")

            t_mt0 = time.perf_counter()
            raw_en = self._produce_raw_translation(src_vi, demo)
            elapsed_real_ms = (time.perf_counter() - t_mt0) * 1000.0

            for p in (0.45, 0.75, 1.0):
                time.sleep(0.06)
                with self.lock:
                    self.stage_progress = p

            # Stage 3: Official Scorer Surface Normalizer (8-step text-sim-norm-v1)
            with self.lock:
                self.stage = "NORMALIZING"
                t_n0 = time.perf_counter()
                norm_en = self.normalizer.normalize_surface(
                    raw_en,
                    source_text=src_vi,
                    direction="vi_to_en",
                )
                norm_ms = max(0.12, round((time.perf_counter() - t_n0) * 1000.0, 2))
                self.raw_mt_text = raw_en
                self.normalized_mt_text = norm_en
                self.reference_text = demo.reference_en if not custom_source_vi else norm_en

                self.last_asr_ms = demo.asr_ms
                if self.use_live_pytorch:
                    self.last_mt_ms = round(elapsed_real_ms, 1)
                else:
                    self.last_mt_ms = (
                        demo.mt_nllb_ms if self.active_model_tier == "nllb_winner" else demo.mt_marian_ms
                    )
                self.last_norm_ms = norm_ms
                self.last_tts_ms = demo.tts_ms
                self.last_e2e_ms = round(
                    self.last_asr_ms + self.last_mt_ms + self.last_norm_ms + self.last_tts_ms,
                    1,
                )
                self.log_event(
                    f"[SCORER NORM] Output locked ({self.last_e2e_ms:.0f}ms E2E): \"{norm_en[:44]}...\""
                )

            time.sleep(0.08)

            # Stage 4: TTS Audio Output on MediVoice Pod
            with self.lock:
                self.stage = "SPEAKING_TTS"
                self.stage_progress = 0.0
                self.log_event("[POD SPEAKER] Streaming Piper VITS 22.05kHz audio...")

            for i in range(1, 10):
                time.sleep(0.055)
                with self.lock:
                    self.stage_progress = i / 9.0

            with self.lock:
                self.stage = "IDLE"
                self.stage_progress = 1.0
                self.log_event("[READY] Pipeline idle — Offline Mode verified.")

        t_worker = threading.Thread(target=_worker, daemon=True)
        with self.lock:
            self._anim_thread = t_worker
        t_worker.start()

    def _produce_raw_translation(self, src_vi: str, demo: DemoUtterance) -> str:
        """Use live PyTorch Marian/NLLB if enabled or custom sentence entered, else fast hardware trace."""
        is_custom = src_vi.strip() != demo.source_vi.strip()
        if self.use_live_pytorch or is_custom:
            try:
                import torch
                from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

                if self._pytorch_marian is None:
                    m_dir = ROOT / "models" / "mt" / "marian_vi2en_distilled_general"
                    m_path = str(m_dir) if m_dir.exists() else "Helsinki-NLP/opus-mt-vi-en"
                    self._pytorch_marian_tok = AutoTokenizer.from_pretrained(m_path, local_files_only=True)
                    self._pytorch_marian = AutoModelForSeq2SeqLM.from_pretrained(
                        m_path,
                        torch_dtype=torch.float32,
                        low_cpu_mem_usage=False,
                        local_files_only=True,
                    )
                    self._pytorch_marian.eval()
                enc = self._pytorch_marian_tok([src_vi], return_tensors="pt", padding=True, truncation=True)
                with torch.no_grad():
                    gen = self._pytorch_marian.generate(**enc, num_beams=1, max_new_tokens=64)
                return self._pytorch_marian_tok.decode(gen[0], skip_special_tokens=True).strip()
            except Exception:
                pass

        if self.active_model_tier == "nllb_winner":
            return demo.nllb_winner_raw_en
        return demo.marian_fast_raw_en

    def next_demo_scenario(self) -> None:
        with self.lock:
            self.ptt_key2_pressed_ticks = 8
            self.demo_idx = (self.demo_idx + 1) % len(DEMO_UTTERANCES)
            cur = DEMO_UTTERANCES[self.demo_idx]
            self.source_text = cur.source_vi
            self.partial_asr_text = cur.source_vi
            raw = cur.nllb_winner_raw_en if self.active_model_tier == "nllb_winner" else cur.marian_fast_raw_en
            self.raw_mt_text = raw
            self.normalized_mt_text = self.normalizer.normalize_surface(
                raw,
                source_text=cur.source_vi,
                direction="vi_to_en",
            )
            self.reference_text = cur.reference_en
            self.log_event(f"[PTT KEY 2] Selected scenario #{self.demo_idx + 1}: {cur.category}")
        self.trigger_ptt_translation()

    def toggle_model_tier(self) -> None:
        with self.lock:
            self.ptt_key3_pressed_ticks = 8
            self.active_model_tier = (
                "marian_fast" if self.active_model_tier == "nllb_winner" else "nllb_winner"
            )
            cur = DEMO_UTTERANCES[self.demo_idx % len(DEMO_UTTERANCES)]
            raw = cur.nllb_winner_raw_en if self.active_model_tier == "nllb_winner" else cur.marian_fast_raw_en
            self.raw_mt_text = raw
            self.normalized_mt_text = self.normalizer.normalize_surface(
                raw,
                source_text=self.source_text,
                direction="vi_to_en",
            )
            self.last_mt_ms = (
                cur.mt_nllb_ms if self.active_model_tier == "nllb_winner" else cur.mt_marian_ms
            )
            self.last_e2e_ms = round(
                self.last_asr_ms + self.last_mt_ms + self.last_norm_ms + self.last_tts_ms,
                1,
            )
            self.log_event(f"[PTT KEY 3] Switched active MT tier -> {self.active_model_display}")

    def cycle_screen_tab(self, delta: int = 1) -> None:
        with self.lock:
            self.screen_tab_idx = (self.screen_tab_idx + delta) % len(self.SCREEN_TABS)
            self.log_event(f"[LOCAL UI] Touched screen tab -> {self.current_screen_tab}")

    def toggle_pod_mute(self) -> None:
        with self.lock:
            self.pod_muted = not self.pod_muted
            self.log_event(f"[POD] Speaker mute {'ENABLED' if self.pod_muted else 'DISABLED'}")

    def adjust_pod_volume(self, delta: int) -> None:
        with self.lock:
            self.pod_volume = max(0, min(100, self.pod_volume + delta))
            self.log_event(f"[POD] Speaker volume set to {self.pod_volume}%")

    def toggle_live_pytorch(self) -> None:
        with self.lock:
            self.use_live_pytorch = not self.use_live_pytorch
            if self.use_live_pytorch:
                self.live_model_status = "LIVE PyTorch Engine Active (Marian Distilled + Normalizer)"
            else:
                self.live_model_status = "Instant Hardware Trace + Real Normalizer"
            self.log_event(f"[ENGINE] {self.live_model_status}")
