"""Point-of-care state machine, revision tracking, model readiness, and privacy-safe logging."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
import hashlib
import re
import threading
import time

VALID_STAGES = (
    "IDLE",
    "RECORDING_MIC",
    "TRANSCRIBING_ASR",
    "REVIEWING_TRANSCRIPT",
    "TRANSLATING_MT",
    "CANCELLING",
    "SAFETY_BLOCKED",
    "AWAITING_CONFIRMATION",
    "READY_TO_PLAY",
    "LOADING_TTS",
    "SYNTHESIZING_TTS",
    "PLAYING_TTS",
    "MIC_ERROR",
    "PIPELINE_ERROR",
)

VALID_ORIGINS = (
    "NONE",
    "MODEL_RESULT",
    "FLASH_CACHE",
    "REHEARSAL_SAMPLE",
    "BLOCKED",
    "ERROR",
)

VALID_MODEL_STATES = (
    "NOT_LOADED",
    "LOADING",
    "READY",
    "ERROR",
)

FRIENDLY_SAFETY_MESSAGES: dict[str, str] = {
    "number_mismatch": "Sai lệch chữ số / liều lượng giữa câu gốc và bản dịch",
    "unit_mismatch": "Sai lệch đơn vị đo lường y tế (mg, ml, mcg, viên, giờ...)",
    "quantity_mismatch": "Sai lệch định lượng / liều dùng gắn với đơn vị",
    "quantity_binding_mismatch": "Sai lệch liều lượng gắn với thuật ngữ thuốc/lâm sàng",
    "quantity_binding_ambiguous": "Cấu trúc liều lượng mơ hồ, cần kiểm tra thủ công",
    "negation_mismatch": "Mất hoặc đảo ngược từ phủ định (không, chưa, đừng / not, never, without)",
    "negation_binding_mismatch": "Từ phủ định gắn sai vị trí thuật ngữ lâm sàng",
    "timing_mismatch": "Sai thời điểm dùng thuốc (trước/sau ăn, trước khi ngủ)",
    "terminology_missing": "Thiếu hoặc dịch sai thuật ngữ y khoa bắt buộc trong từ điển",
    "identifier_mismatch": "Sai lệch mã định danh y tế (B12, T3, COVID-19...)",
    "empty_translation": "Bản dịch rỗng hoặc không hợp lệ",
    "identity_fallback_blocked": "Bản dịch giống hệt câu gốc — hãy kiểm tra chiều dịch (Đổi chiều, F2)",
    "empty_asr_transcript": "Không nhận diện được giọng nói rõ ràng từ Microphone",
    "source_text_too_long": "Câu đầu vào vượt quá giới hạn an toàn (tối đa 500 ký tự / 96 token) — Không cắt bớt âm thầm",
    "audio_duration_exceeded": "Thời lượng thu âm vượt quá giới hạn an toàn (tối đa 15 giây) — Không cắt bớt âm thầm",
    "model_not_ready": "Model đang chọn chưa sẵn sàng hoặc đang nạp — Từ chối trả kết quả giả lập",
    "worker_busy": "Hệ thống đang xử lý lượt dịch trước đó — Vui lòng đợi hoặc bấm Hủy",
}

_VI_DIACRITIC_RE = re.compile(
    r"[àáảãạăằắẳẵặâầấẩẫậđèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵ]",
    re.IGNORECASE,
)
_EN_COMMON_WORDS = {
    "the",
    "and",
    "take",
    "patient",
    "doctor",
    "with",
    "without",
    "tablet",
    "tablets",
    "hours",
    "every",
    "after",
    "before",
    "meals",
    "allergy",
    "pain",
    "blood",
    "pressure",
    "please",
    "have",
    "has",
    "not",
    "more",
    "than",
}


MT_TIERS = ("vinai_ct2", "marian_fast", "nllb_candidate")
DEFAULT_MT_TIER = "vinai_ct2"


def resolve_mt_tier(direction: str, model_tier: str) -> str:
    """Engine that actually serves a request.

    VinAI (CTranslate2 int8) serves both directions; MarianMT is VI->EN only, so
    EN->VI falls back to NLLB when Marian is selected.
    """
    if model_tier == "vinai_ct2":
        return "vinai_ct2"
    if direction == "en_to_vi" or model_tier in ("nllb_candidate", "nllb_winner"):
        return "nllb_candidate"
    return "marian_fast"


def compute_source_revision(
    text: str,
    direction: str = "vi_to_en",
    model_tier: str = DEFAULT_MT_TIER,
) -> str:
    """Compute a deterministic SHA-256 revision token binding text + direction + model_tier."""
    cleaned = (text or "").strip()
    if not cleaned:
        return "empty"
    effective_tier = resolve_mt_tier(direction, model_tier)
    payload = f"{direction}|{effective_tier}|{cleaned}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def detect_language_mismatch_warning(text: str, direction: str) -> str | None:
    """Return a user-friendly warning if source text language appears to mismatch direction."""
    cleaned = (text or "").strip()
    if len(cleaned) < 4:
        return None
    has_vi_diacritics = bool(_VI_DIACRITIC_RE.search(cleaned))
    if direction == "en_to_vi" and has_vi_diacritics:
        return (
            "Câu nguồn có dấu tiếng Việt nhưng đang dịch Anh → Việt. Bấm Đổi chiều (F2) nếu cần."
        )
    if direction == "vi_to_en" and not has_vi_diacritics:
        words = [w.casefold() for w in re.findall(r"[A-Za-z]+", cleaned)]
        if len(words) >= 3 and sum(1 for w in words if w in _EN_COMMON_WORDS) >= 2:
            return (
                "Câu nguồn có vẻ là tiếng Anh nhưng đang dịch Việt → Anh. Bấm Đổi chiều (F2) nếu cần."
            )
    return None


def format_safety_block_reason(issue_codes: list[str] | tuple[str, ...]) -> str:
    """Format stable safety issue codes into clear Vietnamese clinical warnings."""
    if not issue_codes:
        return "Bị chặn bởi cổng kiểm tra quy tắc an toàn (unknown_safety_issue)"
    descriptions = [
        FRIENDLY_SAFETY_MESSAGES.get(code, f"Vi phạm quy tắc an toàn ({code})")
        for code in issue_codes
    ]
    return " • " + "\n • ".join(descriptions)


@dataclass(frozen=True)
class DesktopTranslationOutcome:
    """Immutable, safety-verified result returned to the desktop controller/UI.

    `confirmed_by_user` and `source_revision` live directly on this dataclass so there
    is only one source of truth for confirmation and input-output binding.
    """

    request_id: int
    origin: str  # "MODEL_RESULT", "FLASH_CACHE", "REHEARSAL_SAMPLE", "BLOCKED", "ERROR"
    source_text: str
    source_lang: str
    target_lang: str
    translated_text: str
    raw_model_text: str
    safety_passed: bool
    safety_issue_codes: tuple[str, ...]
    requires_confirmation: bool
    confirmed_by_user: bool
    from_cache: bool
    playback_token: str | None = None
    playback_available: bool = False
    degraded_mode: str | None = "text_only"
    degradation_code: str | None = None
    asr_confidence: float | None = None
    asr_ms: float = 0.0
    mt_ms: float = 0.0
    norm_ms: float = 0.0
    tts_ms: float = 0.0
    engine_label: str = ""
    error_code: str | None = None
    error_message: str | None = None
    source_revision: str = ""
    model_tier_used: str = DEFAULT_MT_TIER

    def __post_init__(self) -> None:
        if self.origin not in VALID_ORIGINS:
            raise ValueError(f"Invalid result origin: {self.origin}")
        # Fail-closed invariant: if safety_passed is False, translated_text MUST be empty!
        if not self.safety_passed and self.translated_text:
            raise ValueError(
                "Fail-closed violation: unsafe outcome must not carry translated_text"
            )
        # Identity-fallback ban: MODEL_RESULT must never be an untranslated copy when source_text is non-empty
        if (
            self.origin == "MODEL_RESULT"
            and self.safety_passed
            and self.source_lang != self.target_lang
            and len(self.source_text.strip().split()) >= 2
            and self.translated_text.strip().casefold()
            == self.source_text.strip().casefold()
        ):
            raise ValueError(
                "Fail-closed violation: identity fallback detected in MODEL_RESULT"
            )
        if not self.source_revision and self.source_text.strip():
            direction = (
                "vi_to_en"
                if (self.source_lang == "vi" and self.target_lang == "en")
                else "en_to_vi"
            )
            object.__setattr__(
                self,
                "source_revision",
                compute_source_revision(
                    self.source_text, direction, self.model_tier_used
                ),
            )

    def with_confirmation(self, confirmed: bool = True) -> DesktopTranslationOutcome:
        """Return a new immutable outcome with `confirmed_by_user` updated."""
        if not self.safety_passed or not self.translated_text.strip():
            raise ValueError("Cannot confirm an unsafe or empty translation outcome")
        return dataclasses.replace(self, confirmed_by_user=bool(confirmed))

    def is_current_for(self, current_revision: str) -> bool:
        """Return True only if this outcome matches the active source revision."""
        return bool(
            self.source_revision
            and current_revision
            and self.source_revision == current_revision
        )

    def is_ready_for_copy_or_play(self, current_revision: str) -> bool:
        """Copy/Play are allowed only when safety passed, revision matches, and confirmed if required."""
        if not self.safety_passed or not self.translated_text.strip():
            return False
        if not self.is_current_for(current_revision):
            return False
        return (not self.requires_confirmation) or bool(self.confirmed_by_user)


@dataclass(frozen=True)
class PrivacySafeLogEntry:
    """Audit log entry that strictly omits PHI/clinical text by default."""

    timestamp: str
    request_id: int
    event: str
    stage: str
    origin: str
    source_lang: str
    target_lang: str
    source_chars: int
    output_chars: int
    safety_passed: bool
    safety_issue_codes: tuple[str, ...]
    latency_ms: float
    error_code: str | None = None

    def format_line(self) -> str:
        codes_str = (
            ",".join(self.safety_issue_codes) if self.safety_issue_codes else "none"
        )
        err_str = f" err={self.error_code}" if self.error_code else ""
        return (
            f"[{self.timestamp}] req={self.request_id} event={self.event} stage={self.stage} "
            f"origin={self.origin} dir={self.source_lang}->{self.target_lang} "
            f"src_len={self.source_chars} out_len={self.output_chars} "
            f"safe={self.safety_passed} issues=[{codes_str}] "
            f"lat_ms={self.latency_ms:.1f}{err_str}"
        )


# In-memory only (cleared by "Phiên mới"). Large enough for a 30-minute continuous
# conversation test, which the "Hội thoại" view shows as one transcript.
SESSION_HISTORY_LIMIT = 600


@dataclass
class SessionHistoryItem:
    """In-memory session history item (cleared on Reset or explicit Clear History)."""

    request_id: int
    timestamp: str
    direction: str
    origin: str
    source_text: str
    translated_text: str
    safety_passed: bool
    safety_issue_codes: tuple[str, ...]
    latency_ms: float


class DesktopAppState:
    """Thread-safe state machine for the OneVoice Desktop Point-of-Care & Diagnostics UI."""

    def __init__(self, *, redact_logs: bool = True) -> None:
        self.lock = threading.Lock()
        self.redact_logs = bool(redact_logs)

        self.stage: str = "IDLE"
        self.direction: str = "vi_to_en"  # "vi_to_en" or "en_to_vi"
        self.model_tier: str = DEFAULT_MT_TIER  # one of MT_TIERS
        self.tts_voice: str = "female"  # "female" | "male"
        self.rehearsal_mode: bool = False
        self.auto_translate_after_asr: bool = True
        # Speed-first: a translation that passes the safety gate is spoken straight away
        # (no "Tôi đã đối chiếu" click); the play button becomes "Phát lại". Blocked
        # translations are never spoken. Toggle in the "Tùy chọn" menu.
        self.auto_play_after_translate: bool = True

        self.active_job_id: int = 0
        self.cancelled_jobs: set[int] = set()

        # Explicit per-component state machine: NOT_LOADED | LOADING | READY | ERROR
        self.model_states: dict[str, str] = {
            "vinai_ct2": "NOT_LOADED",
            "marian_fast": "NOT_LOADED",
            "nllb_candidate": "NOT_LOADED",
            "asr": "NOT_LOADED",
            "tts": "NOT_LOADED",
        }
        self.tts_degraded_reason: str = "Chưa nạp Piper TTS (Chế độ Text-Only)"

        self.current_source_revision: str = "empty"
        self.language_mismatch_warning: str | None = None
        self.last_asr_confidence: float | None = None
        self.last_outcome: DesktopTranslationOutcome | None = None

        self.audit_log: list[PrivacySafeLogEntry] = []
        self.session_history: list[SessionHistoryItem] = []

    @property
    def effective_mt_tier(self) -> str:
        return resolve_mt_tier(self.direction, self.model_tier)

    @property
    def active_model_state(self) -> str:
        return self.model_states.get(self.effective_mt_tier, "NOT_LOADED")

    @property
    def is_active_model_ready(self) -> bool:
        return self.active_model_state == "READY"

    @property
    def worker_ready_marian(self) -> bool:
        return self.model_states.get("marian_fast") == "READY"

    @worker_ready_marian.setter
    def worker_ready_marian(self, val: bool) -> None:
        self.model_states["marian_fast"] = "READY" if val else "NOT_LOADED"

    @property
    def worker_ready_nllb(self) -> bool:
        return self.model_states.get("nllb_candidate") == "READY"

    @worker_ready_nllb.setter
    def worker_ready_nllb(self, val: bool) -> None:
        self.model_states["nllb_candidate"] = "READY" if val else "NOT_LOADED"

    @property
    def worker_ready_asr(self) -> bool:
        return self.model_states.get("asr") == "READY"

    @worker_ready_asr.setter
    def worker_ready_asr(self, val: bool) -> None:
        self.model_states["asr"] = "READY" if val else "NOT_LOADED"

    @property
    def tts_ready(self) -> bool:
        return self.model_states.get("tts") == "READY"

    @tts_ready.setter
    def tts_ready(self, val: bool) -> None:
        self.model_states["tts"] = "READY" if val else "NOT_LOADED"

    @property
    def source_lang(self) -> str:
        return "vi" if self.direction == "vi_to_en" else "en"

    @property
    def target_lang(self) -> str:
        return "en" if self.direction == "vi_to_en" else "vi"

    def set_component_state(self, component: str, state_value: str) -> None:
        if state_value not in VALID_MODEL_STATES:
            raise ValueError(f"Invalid model state: {state_value}")
        with self.lock:
            self.model_states[component] = state_value

    def next_job_id(self) -> int:
        with self.lock:
            self.active_job_id += 1
            return self.active_job_id

    def cancel_active_job(self) -> int:
        with self.lock:
            self.cancelled_jobs.add(self.active_job_id)
            self.active_job_id += 1
            self.stage = "IDLE"
            return self.active_job_id

    def is_job_active(self, job_id: int) -> bool:
        with self.lock:
            return job_id == self.active_job_id and job_id not in self.cancelled_jobs

    def clear_session_history(self) -> None:
        with self.lock:
            self.session_history.clear()

    def record_audit_event(
        self,
        *,
        request_id: int,
        event: str,
        stage: str,
        origin: str = "NONE",
        source_text: str = "",
        translated_text: str = "",
        safety_passed: bool = False,
        safety_issue_codes: tuple[str, ...] = (),
        latency_ms: float = 0.0,
        error_code: str | None = None,
    ) -> PrivacySafeLogEntry:
        entry = PrivacySafeLogEntry(
            timestamp=time.strftime("%H:%M:%S"),
            request_id=request_id,
            event=event,
            stage=stage,
            origin=origin,
            source_lang=self.source_lang,
            target_lang=self.target_lang,
            source_chars=len(source_text),
            output_chars=len(translated_text),
            safety_passed=safety_passed,
            safety_issue_codes=tuple(safety_issue_codes),
            latency_ms=float(latency_ms),
            error_code=error_code,
        )
        with self.lock:
            self.audit_log.append(entry)
            if len(self.audit_log) > 100:
                self.audit_log = self.audit_log[-100:]
        return entry

    def add_session_history(self, outcome: DesktopTranslationOutcome) -> None:
        item = SessionHistoryItem(
            request_id=outcome.request_id,
            timestamp=time.strftime("%H:%M:%S"),
            direction=f"{outcome.source_lang.upper()}→{outcome.target_lang.upper()}",
            origin=outcome.origin,
            source_text=outcome.source_text,
            translated_text=outcome.translated_text,
            safety_passed=outcome.safety_passed,
            safety_issue_codes=outcome.safety_issue_codes,
            latency_ms=outcome.mt_ms + outcome.asr_ms,
        )
        with self.lock:
            self.session_history.append(item)
            if len(self.session_history) > SESSION_HISTORY_LIMIT:
                self.session_history = self.session_history[-SESSION_HISTORY_LIMIT:]
