"""Render the desktop UI with synthetic demo turns (no models loaded) and save screenshots.

Used to review the point-of-care screen design without the 1-2 GB model worker:

    .venv\\Scripts\\python.exe scripts\\preview_desktop_ui.py --out .impeccable/review

Every turn shown is SYNTHETIC demo text, not a measured result. Captures:
conversation.png, single.png, blocked.png, blocked_conversation.png, listening.png,
translating.png, compact.png,
diagnostics.png.
Pass --interactive to keep the window open instead of capturing.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tkinter as tk  # noqa: E402

from src.desktop.app import MediVoiceDesktopApp, enable_windows_dpi_awareness  # noqa: E402
from src.desktop.state import (  # noqa: E402
    DesktopTranslationOutcome,
    SessionHistoryItem,
    compute_source_revision,
)

DEMO_TURNS = [
    ("vi_to_en", "Chào chị, hôm nay chị thấy trong người thế nào?", "Hello, how are you feeling today?", True, 1104),
    ("en_to_vi", "I have had a headache and a fever since yesterday.", "Tôi bị đau đầu và sốt từ hôm qua.", True, 1251),
    ("vi_to_en", "Chị có bị dị ứng với thuốc nào không?", "Are you allergic to any medication?", True, 987),
    ("en_to_vi", "Yes, I am allergic to penicillin.", "Có, tôi bị dị ứng với penicillin.", True, 1032),
    ("vi_to_en", "Uống hai viên mỗi ngày sau ăn.", "", False, 1190),
    ("vi_to_en", "Chị đo nhiệt độ được bao nhiêu độ?", "What was your temperature reading?", True, 1077),
    ("en_to_vi", "It was 38.5 degrees this morning.", "Sáng nay là 38,5 độ.", True, 1146),
]
LIVE = (
    "vi_to_en",
    "Uống 500 mg paracetamol, không quá 4 lần một ngày.",
    "Take 500 mg of paracetamol, no more than 4 times a day.",
)


def _seed(app: MediVoiceDesktopApp, *, live: bool, stage: str) -> None:
    c = app.controller
    st = c.state
    st.session_history.clear()
    for i, (direction, src, tgt, ok, lat) in enumerate(DEMO_TURNS, start=1):
        st.session_history.append(
            SessionHistoryItem(
                request_id=100 + i,
                timestamp=f"09:{40 + i // 2:02d}:{(i * 17) % 60:02d}",
                direction="VI→EN" if direction == "vi_to_en" else "EN→VI",
                origin="MODEL_RESULT" if ok else "BLOCKED",
                source_text=src,
                translated_text=tgt,
                safety_passed=ok,
                safety_issue_codes=() if ok else ("number_mismatch",),
                latency_ms=float(lat),
            )
        )
    # One advisory-gate turn (board build): served with a warning.
    st.session_history.append(
        SessionHistoryItem(
            request_id=180, timestamp="09:43:51", direction="EN→VI", origin="MODEL_RESULT",
            source_text="Take two tablets every six hours.", translated_text="Uống hai viên mỗi sáu giờ.",
            safety_passed=True, safety_issue_codes=("number_mismatch",), latency_ms=1088.0,
        )  # fmt: skip
    )
    for key in ("asr", "vinai_ct2", "tts"):
        st.model_states[key] = "READY"
    st.model_tier = "vinai_ct2"
    if not live:
        c.transcript_text = ""
        st.current_source_revision = "empty"
        st.last_outcome = None
        st.stage = stage
        return
    direction, src, tgt = LIVE
    st.direction = direction
    c.transcript_text = src
    rev = compute_source_revision(src, direction, st.effective_mt_tier)
    st.current_source_revision = rev
    st.last_asr_confidence = 0.93
    outcome = DesktopTranslationOutcome(
        request_id=200, origin="MODEL_RESULT", source_text=src, source_lang="vi", target_lang="en",
        translated_text=tgt, raw_model_text=tgt, safety_passed=True, safety_issue_codes=(),
        requires_confirmation=True, confirmed_by_user=True, from_cache=False,
        asr_confidence=0.93, asr_ms=812.0, mt_ms=402.0, norm_ms=0.3, engine_label="VinAI v2",
        source_revision=rev,
    )  # fmt: skip
    st.last_outcome = outcome
    st.session_history.append(
        SessionHistoryItem(
            request_id=200, timestamp="09:44:08", direction="VI→EN", origin="MODEL_RESULT",
            source_text=src, translated_text=tgt, safety_passed=True, safety_issue_codes=(),
            latency_ms=1214.0,
        )  # fmt: skip
    )
    st.stage = stage
    c.status_banner_text = "Đã dịch, đạt kiểm tra an toàn. Đang phát qua loa…"


def _capture(root: tk.Tk, path: Path, settle_ms: int = 900) -> None:
    from PIL import ImageGrab

    end = time.perf_counter() + settle_ms / 1000
    while time.perf_counter() < end:
        root.update()
        time.sleep(0.01)
    x, y = root.winfo_rootx(), root.winfo_rooty()
    w, h = root.winfo_width(), root.winfo_height()
    ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).save(path)
    print(f"saved {path} ({w}x{h})")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=".impeccable/review")
    ap.add_argument("--interactive", action="store_true")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    enable_windows_dpi_awareness()
    root = tk.Tk()
    app = MediVoiceDesktopApp(root, project_root=ROOT, start_worker=False)
    # Preview only: never open the microphone or start a backend listening session.
    app.controller.toggle_recording = lambda: app.controller.state.stage  # type: ignore[method-assign]
    for name in ("start_continuous", "stop_continuous"):
        if hasattr(app.controller, name):
            setattr(app.controller, name, lambda: True)
    s = app.ui_scale
    root.geometry(f"{int(1280 * s)}x{int(800 * s)}+20+20")
    root.attributes("-topmost", True)
    _seed(app, live=True, stage="PLAYING_TTS")
    app._render_now(app.controller.state)
    if args.interactive:
        root.mainloop()
        return 0

    _capture(root, out / "conversation.png", 1400)

    app.clinical_view.set_mode("single")
    _capture(root, out / "single.png")

    c = app.controller
    src = "Uống hai viên mỗi ngày sau ăn."
    c.transcript_text = src
    rev = compute_source_revision(src, "vi_to_en", c.state.effective_mt_tier)
    c.state.current_source_revision = rev
    blocked = DesktopTranslationOutcome(
        request_id=300, origin="BLOCKED", source_text=src, source_lang="vi", target_lang="en",
        translated_text="", raw_model_text="Take one tablet a day after meals.", safety_passed=False,
        safety_issue_codes=("number_mismatch",), requires_confirmation=False, confirmed_by_user=False,
        from_cache=False, asr_ms=640.0, mt_ms=388.0, source_revision=rev,
    )  # fmt: skip
    c.state.last_outcome = blocked
    c.state.add_session_history(blocked)
    c.state.stage = "SAFETY_BLOCKED"
    c.status_banner_text = (
        "Đã chặn bản dịch tự động. Sửa câu nguồn hoặc nói lại rõ hơn.\n • Số lượng thuốc trong bản dịch không khớp"
    )
    app._render_now(c.state)
    _capture(root, out / "blocked.png")

    app.clinical_view.set_mode("conversation")
    _capture(root, out / "blocked_conversation.png")

    # Continuous listening: a session that has been running for 12:41.
    view = app.clinical_view
    _seed(app, live=False, stage="RECORDING_MIC")
    if hasattr(c.state, "continuous_active"):
        c.state.continuous_active = True
        c.state.continuous_started_at = time.monotonic() - 761
    view._hands_free = not hasattr(c.state, "continuous_active")
    view._listen_t0 = time.monotonic() - 761
    app._render_now(c.state)
    _capture(root, out / "listening.png")

    c.state.stage = "TRANSLATING_MT"
    c.transcript_text = "Không được uống quá 4 viên trong 24 giờ."
    c.status_banner_text = "Đã nhận dạng giọng nói. Đang dịch và kiểm tra an toàn…"
    app._render_now(c.state)
    _capture(root, out / "translating.png")
    view._hands_free = False
    view._listen_t0 = None
    if hasattr(c.state, "continuous_active"):
        c.state.continuous_active = False
        c.state.continuous_started_at = None
    c.transcript_text = ""

    _seed(app, live=True, stage="READY_TO_PLAY")
    c.status_banner_text = "Đã phát xong. Bấm Thu âm (F1) cho lượt tiếp theo."
    root.geometry(f"{int(1020 * s)}x{int(700 * s)}")
    app._render_now(c.state)
    _capture(root, out / "compact.png")

    root.geometry(f"{int(1280 * s)}x{int(800 * s)}")
    app.show_diagnostics()
    _capture(root, out / "diagnostics.png")
    app.on_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
