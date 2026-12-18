#!/usr/bin/env python3
"""MediVoice Edge — Interactive Hardware Workbench CLI & Graphical TUI.

Inspired by the physical Dragonwing RB3 Gen 2 workbench setup:
  1. [Top-Left]     Oscilloscope & Stage Latency Analyzer (Live CH1 Audio / CH2 NPU traces)
  2. [Top-Right]    LOCAL DEVICE UI (Interactive Touch Screen: Offline Airplane Badge,
                    Live VI->EN Subtitles, Raw vs Scorer-Normalized Diff, Waveform)
  3. [Mid-Left]     USB-C Inline Power Meter (Yellow/Black OLED: V, A, W, mWh, °C)
  4. [Center]       Qualcomm Dragonwing RB3 Gen 2 Board (QCS6490 SoC, HTP NPU, animated cables)
  5. [Bottom-Left]  MediVoice Pod (360° Speakerphone with rotating Cyan NeoPixel LED ring)
  6. [Bottom-Right] PTT Controller (3-Key Mechanical Macro Pad: Blue, Cyan, Amber + LEDs)

Usage:
  # Interactive Terminal TUI (24-bit ANSI TrueColor in terminal):
  python scripts/medivoice_bench_tui.py

  # Interactive Graphical Workbench Window (Clickable Canvas + Touch Screen + PTT Keys):
  python scripts/medivoice_bench_tui.py --gui

  # Automated Animated Tour (for non-interactive terminals / CI verification):
  python scripts/medivoice_bench_tui.py --demo-tour --frames 45
"""
from __future__ import annotations

import argparse
import math
import os
from pathlib import Path
import sys
import time
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.ui.workbench_state import DEMO_UTTERANCES, WorkbenchState

# ANSI 24-bit TrueColor helpers
ESC = "\x1b"
RESET = f"{ESC}[0m"
BOLD = f"{ESC}[1m"
DIM = f"{ESC}[2m"


def fg(r: int, g: int, b: int) -> str:
    return f"{ESC}[38;2;{r};{g};{b}m"


def bg(r: int, g: int, b: int) -> str:
    return f"{ESC}[48;2;{r};{g};{b}m"


C_MAT_BG = bg(14, 42, 68)
C_PANEL_BG = bg(18, 24, 34)
C_SCREEN_BG = bg(10, 15, 24)
C_CYAN = fg(0, 240, 255)
C_BLUE = fg(50, 140, 255)
C_AMBER = fg(255, 185, 0)
C_YELLOW = fg(255, 230, 50)
C_GREEN = fg(40, 235, 130)
C_RED = fg(255, 85, 95)
C_PURPLE = fg(190, 120, 255)
C_WHITE = fg(240, 246, 252)
C_GRAY = fg(135, 150, 170)
C_DARK = fg(75, 90, 110)

WAVE_CHARS = " ▁▂▃▄▅▆▇█"


def sparkline(values: list[float], width: int = 36, lo: float = 0.0, hi: float = 1.0) -> str:
    if not values:
        return "▁" * width
    vals = values[-width:]
    if len(vals) < width:
        vals = [vals[0]] * (width - len(vals)) + vals
    span = max(hi - lo, 1e-6)
    out = []
    for v in vals:
        norm = max(0.0, min(1.0, (v - lo) / span))
        idx = int(round(norm * (len(WAVE_CHARS) - 1)))
        out.append(WAVE_CHARS[idx])
    return "".join(out)


def pad_ansi(text: str, width: int) -> str:
    """Pad or truncate a string containing ANSI escape codes to an exact visible width."""
    vis = 0
    i = 0
    out: list[str] = []
    while i < len(text):
        if text[i] == "\x1b" and i + 1 < len(text) and text[i + 1] == "[":
            j = text.find("m", i)
            if j != -1:
                out.append(text[i : j + 1])
                i = j + 1
                continue
        if vis < width:
            out.append(text[i])
            vis += 1
        i += 1
    if vis < width:
        out.append(" " * (width - vis))
    return "".join(out)


def animated_cable(tick: int, length: int, active: bool, color: str, reverse: bool = False) -> str:
    """Render an animated wire with moving signal packets."""
    if not active:
        return f"{C_DARK}{'─' * length}{RESET}"
    chars = ["─"] * length
    pos = (tick * 2) % max(length, 1)
    if reverse:
        pos = (length - 1) - pos
    for offset, sym in ((0, "◈"), (-1, "•"), (1, "•")):
        p = (pos + offset) % max(length, 1)
        chars[p] = sym
    return f"{color}{''.join(chars)}{RESET}"


def render_pod_ring_ascii(state: WorkbenchState) -> list[str]:
    """Render the circular MediVoice Pod with animated Cyan NeoPixel LED ring."""
    tick = state.tick
    st = state.stage

    if state.pod_muted:
        ring_col = C_RED
        center_icon = "🔇 MUTE"
    elif st == "LISTENING_ASR":
        ring_col = C_CYAN
        center_icon = "🎙️ REC "
    elif st in ("TRANSLATING_MT", "NORMALIZING"):
        ring_col = C_PURPLE
        center_icon = "⚡ NPU "
    elif st == "SPEAKING_TTS":
        ring_col = C_GREEN
        center_icon = "🔊 TTS "
    else:
        ring_col = C_CYAN if (tick % 6 < 4) else C_BLUE
        center_icon = " ● POD "

    # 8 LED segments around the ring that rotate when active
    leds = ["●"] * 8
    if st != "IDLE":
        active_led = tick % 8
        for i in range(8):
            leds[i] = "◉" if i == active_led or (i == (active_led - 1) % 8) else "∙"
    else:
        pulse = "●" if (tick % 4 < 2) else "○"
        leds = [pulse] * 8

    vol_bar = "█" * int(round(state.pod_volume / 12.5)) + "░" * (8 - int(round(state.pod_volume / 12.5)))
    return [
        f"       {ring_col}╭──── {leds[0]} ──── {leds[1]} ────╮{RESET}",
        f"     {ring_col}╭─╯   {C_GRAY}🎙️{ring_col}        {C_GRAY}🔊+{ring_col}   ╰─╮{RESET}",
        f"    {ring_col}│  {leds[7]}   {BOLD}{C_WHITE}[{center_icon}]{RESET}{ring_col}   {leds[2]}  │{RESET}",
        f"     {ring_col}╰─╮   {C_GRAY}🔇{ring_col}        {C_GRAY}🔉-{ring_col}   ╭─╯{RESET}",
        f"       {ring_col}╰──── {leds[6]} ──── {leds[5]} ────╯{RESET}",
        f"     {C_GRAY}Vol:{RESET} {C_CYAN}{vol_bar}{RESET} {C_WHITE}{state.pod_volume:3d}%{RESET}  {C_GRAY}[P]Mute [+/-]Vol{RESET}",
    ]


def render_ptt_controller_ascii(state: WorkbenchState) -> list[str]:
    """Render the 3-Key Mechanical PTT Macro Pad with key bounce and status LEDs."""
    k1_down = state.ptt_key1_pressed_ticks > 0 or state.stage == "LISTENING_ASR"
    k2_down = state.ptt_key2_pressed_ticks > 0
    k3_down = state.ptt_key3_pressed_ticks > 0

    b1_top = "╭──────────╮" if not k1_down else "┌──────────┐"
    b2_top = "╭──────────╮" if not k2_down else "┌──────────┐"
    b3_top = "╭──────────╮" if not k3_down else "┌──────────┐"

    b1_lbl = "│ ▓ VI->EN │" if not k1_down else "│ ▒ ACTIVE │"
    b2_lbl = "│ ▓ SCENAR │" if not k2_down else "│ ▒ NEXT>> │"
    b3_lbl = "│ ▓ MODEL  │" if not k3_down else "│ ▒ SWITCH │"

    led1 = f"{C_BLUE}● ON {RESET}" if (k1_down or state.stage != "IDLE") else f"{C_DARK}○{RESET}    "
    led2 = f"{C_CYAN}● ACT{RESET}" if (k2_down or state.tick % 4 == 0) else f"{C_DARK}○{RESET}    "
    led3 = (
        f"{C_AMBER}● NLLB{RESET}"
        if state.active_model_tier == "nllb_winner"
        else f"{C_GREEN}● FAST{RESET}"
    )

    return [
        f"  {C_BLUE}{b1_top}{RESET}  {C_CYAN}{b2_top}{RESET}  {C_AMBER}{b3_top}{RESET}",
        f"  {C_BLUE}{b1_lbl}{RESET}  {C_CYAN}{b2_lbl}{RESET}  {C_AMBER}{b3_lbl}{RESET}",
        f"  {C_BLUE}│  [Phím 1]│{RESET}  {C_CYAN}│  [Phím 2]│{RESET}  {C_AMBER}│  [Phím 3]│{RESET}",
        f"  {C_BLUE}╰──────────╯{RESET}  {C_CYAN}╰──────────╯{RESET}  {C_AMBER}╰──────────╯{RESET}",
        f"     LED:{led1}     LED:{led2}    LED:{led3}",
        f"  {C_GRAY}[1/Space] Dịch PTT  [2/D] Đổi câu mẫu  [3/M] Đổi Model{RESET}",
    ]


def render_local_device_screen_ascii(state: WorkbenchState, width: int = 58) -> list[str]:
    """Render the interactive LOCAL DEVICE UI touch screen (top-right in photo)."""
    st = state.stage
    tick = state.tick
    tab = state.current_screen_tab

    # Status badge in center of screen
    if st == "IDLE":
        badge = f"{C_RED}╭───╮  ✈️  OFFLINE READY   ╭───╮{RESET}"
        sub_badge = f"{C_GRAY}╰───╯  Zero Cloud Traffic  ╰───╯{RESET}"
    elif st == "LISTENING_ASR":
        rip = "(((" if tick % 2 == 0 else " ( "
        r2 = ")))" if tick % 2 == 0 else " ) "
        badge = f"{C_CYAN}{rip} 🎙️  LISTENING VIETNAMESE {r2}{RESET}"
        sub_badge = f"{C_YELLOW}Whisper-Base QNN HTP (VAD Active){RESET}"
    elif st in ("TRANSLATING_MT", "NORMALIZING"):
        spin = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[tick % 10]
        badge = f"{C_PURPLE}⚡ {spin} TRANSLATING ON QCS6490 NPU {spin} ⚡{RESET}"
        sub_badge = f"{C_CYAN}{state.active_model_display[:46]}{RESET}"
    else:
        waves = ")))" if tick % 2 == 0 else ") )"
        badge = f"{C_GREEN}🔊 {waves} SPEAKING ENGLISH (PIPER TTS) {waves}{RESET}"
        sub_badge = f"{C_AMBER}Normalized Official Scorer Output Locked{RESET}"

    # Tabs bar on the screen
    tab_pills = []
    for idx, tname in enumerate(state.SCREEN_TABS):
        short = tname.split("_")[0]
        if idx == state.screen_tab_idx:
            tab_pills.append(f"{C_CYAN}{BOLD}[{short}]{RESET}")
        else:
            tab_pills.append(f"{C_GRAY}{short}{RESET}")
    tabs_line = " ".join(tab_pills) + f" {C_DARK}(Tab){RESET}"

    wave_str = sparkline(state.audio_wave_history, width=width - 6, lo=0.0, hi=1.0)
    wave_col = C_CYAN if st != "SPEAKING_TTS" else C_GREEN

    lines: list[str] = [
        f"{C_WHITE}{BOLD}▶ MediVoice Edge v1.0 - Offline{RESET}   {C_RED}✈️ AIRPLANE{RESET}",
        f"Tabs: {tabs_line}",
        f"{C_DARK}{'─' * (width - 4)}{RESET}",
    ]

    if tab == "LIVE_TRANSLATE":
        src_disp = state.partial_asr_text if st == "LISTENING_ASR" else state.source_text
        en_disp = state.normalized_mt_text
        lines.extend(
            [
                f"  {badge}",
                f"  {sub_badge}",
                f"  {C_WHITE}{BOLD}Vietnamese (Tiếng Việt) ──▶ English (English){RESET}",
                f"  {C_GRAY}VI:{RESET} {C_YELLOW}{src_disp[:width - 9]}{RESET}",
                f"  {C_GRAY}   {RESET} {C_YELLOW}{src_disp[width - 9 : 2 * (width - 9)]}{RESET}",
                f"  {C_GRAY}EN:{RESET} {C_GREEN}{BOLD}{en_disp[:width - 9]}{RESET}",
                f"  {C_GRAY}   {RESET} {C_GREEN}{en_disp[width - 9 : 2 * (width - 9)]}{RESET}",
                f"  {C_GRAY}QCS6490 NPU | E2E:{RESET} {C_CYAN}{state.last_e2e_ms:.0f}ms{RESET} "
                f"{C_GRAY}(ASR:{state.last_asr_ms:.0f} MT:{state.last_mt_ms:.0f} TTS:{state.last_tts_ms:.0f}ms){RESET}",
                f"  {wave_col}{wave_str}{RESET}",
            ]
        )
    elif tab == "MODEL_SELECTOR":
        m1_mark = f"{C_GREEN}◉ ACTIVE{RESET}" if state.active_model_tier == "nllb_winner" else f"{C_GRAY}○ Select{RESET}"
        m2_mark = f"{C_GREEN}◉ ACTIVE{RESET}" if state.active_model_tier == "marian_fast" else f"{C_GRAY}○ Select{RESET}"
        lines.extend(
            [
                f"  {C_AMBER}{BOLD}CHỌN MODEL TRONG PIPELINE (Nhấn [3] hoặc [M]):{RESET}",
                f"  1. {m1_mark} {C_WHITE}{BOLD}NLLB-600M Dual WiSE-FT Winner{RESET}",
                f"     {C_GRAY}Formula: W0 + 0.80*General_G3 + 0.35*Medical{RESET}",
                f"     {C_CYAN}Val chrF2: 60.57 | Blind chrF2: 61.40 | MT: ~461ms{RESET}",
                f"  2. {m2_mark} {C_WHITE}{BOLD}MarianMT Distilled W8A8 (Fallback){RESET}",
                f"     {C_GRAY}Sequence-distilled from NLLB Winner + 256-calib{RESET}",
                f"     {C_CYAN}Val chrF2: 57.49 | Speed: ~72ms/câu | RAM: 248MB{RESET}",
                f"  {C_GRAY}Engine:{RESET} {C_YELLOW}{state.live_model_status[:width - 12]}{RESET}",
                f"  {wave_col}{wave_str}{RESET}",
            ]
        )
    elif tab == "SCORER_DIFF":
        raw_s = state.raw_mt_text
        norm_s = state.normalized_mt_text
        ref_s = state.reference_text
        lines.extend(
            [
                f"  {C_AMBER}{BOLD}SO SÁNH RAW MODEL vs OFFICIAL SCORER NORMALIZER:{RESET}",
                f"  {C_GRAY}1. Raw Model Output:{RESET}",
                f"     {C_WHITE}{raw_s[:width - 8]}{RESET}",
                f"  {C_GRAY}2. Normalized Output (text-sim-norm-v1 -> Bộ chấm):{RESET}",
                f"     {C_GREEN}{BOLD}{norm_s[:width - 8]}{RESET}",
                f"  {C_GRAY}3. Reference chuẩn:{RESET}",
                f"     {C_CYAN}{ref_s[:width - 8]}{RESET}",
                f"  {C_GRAY}Normalizer Latency:{RESET} {C_GREEN}{state.last_norm_ms:.2f} ms{RESET} (NFC + Num/Unit + Glossary)",
                f"  {wave_col}{wave_str}{RESET}",
            ]
        )
    else:  # RB3_TELEMETRY
        lines.extend(
            [
                f"  {C_AMBER}{BOLD}DRAGONWING RB3 GEN 2 (QCS6490) BOARD TELEMETRY:{RESET}",
                f"  {C_GRAY}• SoC:{RESET} Qualcomm QCS6490 (Kryo 670 + Hexagon 770 12 TOPS)",
                f"  {C_GRAY}• NPU Load:{RESET} {C_CYAN}{state.npu_util_pct:5.1f}%{RESET}   "
                f"{C_GRAY}CPU Load:{RESET} {C_BLUE}{state.cpu_util_pct:5.1f}%{RESET}",
                f"  {C_GRAY}• Memory:{RESET}   {C_GREEN}{state.ram_gb:.2f} GB / 6.00 GB LPDDR5{RESET}",
                f"  {C_GRAY}• Thermal:{RESET}  {C_YELLOW}{state.temp_c:.1f} °C{RESET} (Passive Heatsink < 65°C Gate)",
                f"  {C_GRAY}• Power:{RESET}    {C_AMBER}{state.voltage_v:.2f}V  {state.current_a:.2f}A  ({state.power_w:.2f}W){RESET}",
                f"  {C_GRAY}• Blind Set Lock:{RESET} {C_GREEN}CONFIRMED WINNER (61.40 chrF2){RESET}",
                f"  {C_GRAY}• Quantization:{RESET}   {C_CYAN}W8A16 (99.3% parity) / W8A8 Calib-256{RESET}",
                f"  {wave_col}{wave_str}{RESET}",
            ]
        )

    return lines


def render_workbench_frame(state: WorkbenchState) -> str:
    """Assemble the complete 2-column ANSI workbench frame matching the photo."""
    with state.lock:
        tick = state.tick
        st = state.stage
        left_w = 50
        right_w = 60

        # Top Left: Oscilloscope & Stage Pipeline
        osc_audio = sparkline(state.audio_wave_history, width=34, lo=0.0, hi=1.0)
        osc_npu = sparkline(state.npu_wave_history, width=34, lo=0.0, hi=1.0)

        st_asr = f"{C_CYAN}{BOLD}[ASR]{RESET}" if st == "LISTENING_ASR" else f"{C_GRAY}ASR{RESET}"
        st_mt = f"{C_PURPLE}{BOLD}[MT-NPU]{RESET}" if st == "TRANSLATING_MT" else f"{C_GRAY}MT{RESET}"
        st_nm = f"{C_AMBER}{BOLD}[NORM]{RESET}" if st == "NORMALIZING" else f"{C_GRAY}NORM{RESET}"
        st_tts = f"{C_GREEN}{BOLD}[TTS]{RESET}" if st == "SPEAKING_TTS" else f"{C_GRAY}TTS{RESET}"

        osc_lines = [
            f"{C_AMBER}{BOLD}📊 BENCH OSCILLOSCOPE & STAGE ANALYZER{RESET}",
            f"  CH1 Audio : {C_CYAN}{osc_audio}{RESET}",
            f"  CH2 HTP   : {C_PURPLE}{osc_npu}{RESET}",
            f"  Pipeline  : {st_asr} ──▶ {st_mt} ──▶ {st_nm} ──▶ {st_tts}",
            f"  Scenario  : {C_WHITE}#{state.demo_idx + 1}/{len(DEMO_UTTERANCES)} {DEMO_UTTERANCES[state.demo_idx].category[:26]}{RESET}",
        ]

        # Mid Left: USB-C Inline Power Meter (Yellow/Black tester)
        pwr_spark = sparkline(state.power_history, width=22, lo=1.5, hi=6.0)
        cable_pwr = animated_cable(tick, 14, st != "IDLE", C_YELLOW)
        meter_lines = [
            f"{C_YELLOW}{BOLD}⚡ USB-C INLINE POWER METER{RESET} {cable_pwr}▶",
            f"  ╭────────────────────────────────────────╮",
            f"  │ {C_CYAN}{BOLD}{state.voltage_v:5.2f} V{RESET}   {C_AMBER}{BOLD}{state.power_w:5.2f} W{RESET}   "
            f"{C_GREEN}{state.temp_c:4.1f} °C{RESET} │",
            f"  │ {C_PURPLE}{BOLD}{state.current_a:5.2f} A{RESET}   {C_WHITE}{state.energy_mwh:6.1f} mWh{RESET}  "
            f"{C_YELLOW}{pwr_spark[:10]}{RESET} │",
            f"  ╰────────────────────────────────────────╯",
        ]

        # Center-Left / Center: RB3 Gen 2 Board + Animated Cables
        c_pod_to_rb3 = animated_cable(tick, 10, st in ("LISTENING_ASR", "SPEAKING_TTS"), C_CYAN, reverse=(st == "SPEAKING_TTS"))
        c_ptt_to_rb3 = animated_cable(tick, 10, state.ptt_key1_pressed_ticks > 0 or st != "IDLE", C_BLUE)
        c_rb3_to_ui = animated_cable(tick, 10, True, C_GREEN if st != "IDLE" else C_CYAN)
        npu_glow = f"{C_PURPLE}{BOLD}██ HTP 12 TOPS ACTIVE ██{RESET}" if st in ("TRANSLATING_MT", "LISTENING_ASR") else f"{C_CYAN}▒▒ QCS6490 NPU READY ▒▒{RESET}"

        rb3_lines = [
            f"{C_GREEN}{BOLD}🟩 QUALCOMM DRAGONWING RB3 GEN 2 (QCS6490){RESET}",
            f"  ╭───[GPIO 40-PIN HEADER]───[MIPI-DSI]{c_rb3_to_ui}▶",
            f"  │  ┌──────────────────────────────┐  LED:{C_GREEN}●{RESET}PWR │",
            f"  │  │ {npu_glow} │  LED:{C_CYAN if st != 'IDLE' else C_DARK}●{RESET}NPU │",
            f"  │  │ Kryo 670 CPU │ LPDDR5 {state.ram_gb:.1f}GB │  LED:{C_AMBER if st == 'SPEAKING_TTS' else C_DARK}●{RESET}AUD │",
            f"  │  └──────────────────────────────┘            │",
            f"  ╰──[USB-A]{c_pod_to_rb3}◀──[USB-C]{c_ptt_to_rb3}◀──╯",
        ]

        pod_lines = render_pod_ring_ascii(state)
        ptt_lines = render_ptt_controller_ascii(state)
        screen_lines = render_local_device_screen_ascii(state, width=right_w)

        # Combine Left Column (Oscilloscope + Power Meter + Pod) and Right Column (Local Device UI + RB3 + PTT)
        left_col: list[str] = []
        left_col.extend(osc_lines)
        left_col.append(f"{C_DARK}{'─' * (left_w - 2)}{RESET}")
        left_col.extend(meter_lines)
        left_col.append(f"{C_DARK}{'─' * (left_w - 2)}{RESET}")
        left_col.append(f"{C_CYAN}{BOLD}🔊 MEDIVOICE POD (360° MIC & SPEAKER){RESET}")
        left_col.extend(pod_lines)

        right_col: list[str] = []
        right_col.append(f"{C_CYAN}{BOLD}🖥️  LOCAL DEVICE UI (TOUCH SCREEN — INTERACTIVE){RESET}")
        for sl in screen_lines:
            right_col.append(sl)
        right_col.append(f"{C_DARK}{'─' * (right_w - 2)}{RESET}")
        right_col.extend(rb3_lines[:4])
        right_col.append(f"{C_DARK}{'─' * (right_w - 2)}{RESET}")
        right_col.append(f"{C_AMBER}{BOLD}🎛️  PTT CONTROLLER (3-KEY MACRO PAD){RESET}")
        right_col.extend(ptt_lines)

        max_rows = max(len(left_col), len(right_col))
        while len(left_col) < max_rows:
            left_col.append("")
        while len(right_col) < max_rows:
            right_col.append("")

        out_lines: list[str] = []
        total_w = left_w + right_w + 5
        out_lines.append(
            f"{C_CYAN}{BOLD}╔{'═' * (total_w - 2)}╗{RESET}"
        )
        hdr = (
            f"  {C_WHITE}{BOLD}ONEVOICE / MEDIVOICE EDGE — INTERACTIVE HARDWARE WORKBENCH SIMULATOR{RESET}   "
            f"{C_AMBER}[Stage: {st}]{RESET}   {C_GREEN}[Winner: 61.40 chrF2]{RESET}"
        )
        out_lines.append(f"{C_CYAN}║{RESET}{pad_ansi(hdr, total_w - 2)}{C_CYAN}║{RESET}")
        out_lines.append(
            f"{C_CYAN}╠{'═' * left_w}╦{'═' * (right_w + 2)}╣{RESET}"
        )

        for l_str, r_str in zip(left_col, right_col):
            l_pad = pad_ansi(" " + l_str, left_w)
            r_pad = pad_ansi(" " + r_str, right_w + 2)
            out_lines.append(f"{C_CYAN}║{RESET}{l_pad}{C_CYAN}║{RESET}{r_pad}{C_CYAN}║{RESET}")

        out_lines.append(
            f"{C_CYAN}╠{'═' * left_w}╩{'═' * (right_w + 2)}╣{RESET}"
        )
        # Event log & Interactive Controls bar at bottom
        last_log = state.event_log[-1] if state.event_log else ""
        ctrl_1 = (
            f" {C_WHITE}{BOLD}ĐIỀU KHIỂN:{RESET} "
            f"{C_BLUE}[1/Space]{RESET} Nhấn PTT Dịch  "
            f"{C_CYAN}[2/D]{RESET} Câu mẫu kế tiếp  "
            f"{C_AMBER}[3/M]{RESET} Đổi Model (NLLB/Marian)  "
            f"{C_GREEN}[Tab]{RESET} Chuyển Tab Màn hình  "
            f"{C_PURPLE}[I]{RESET} Nhập câu Tiếng Việt"
        )
        ctrl_2 = (
            f" {C_GRAY}Log:{RESET} {C_YELLOW}{last_log[:74]:74s}{RESET} "
            f"{C_CYAN}[P/+/-]{RESET} Pod Audio  {C_GREEN}[G]{RESET} Mở Cửa sổ Đồ họa  {C_RED}[Q]{RESET} Thoát"
        )
        out_lines.append(f"{C_CYAN}║{RESET}{pad_ansi(ctrl_1, total_w - 2)}{C_CYAN}║{RESET}")
        out_lines.append(f"{C_CYAN}║{RESET}{pad_ansi(ctrl_2, total_w - 2)}{C_CYAN}║{RESET}")
        out_lines.append(
            f"{C_CYAN}{BOLD}╚{'═' * (total_w - 2)}╝{RESET}"
        )
        return "\n".join(out_lines)


def poll_key_nonblocking() -> str | None:
    """Read a single keypress without blocking on Windows or POSIX."""
    if os.name == "nt":
        import msvcrt

        if msvcrt.kbhit():
            ch = msvcrt.getwch()
            if ch in ("\x00", "\xe0"):
                ch2 = msvcrt.getwch()
                return f"SPECIAL_{ord(ch2)}"
            return ch
        return None
    else:
        import select

        dr, _, _ = select.select([sys.stdin], [], [], 0.0)
        if dr:
            return sys.stdin.read(1)
        return None


def launch_graphical_workbench(state: WorkbenchState) -> None:
    """Open an interactive Graphical Hardware Workbench Window (Tkinter Canvas) modeled after the photo."""
    import tkinter as tk
    from tkinter import simpledialog

    root = tk.Tk()
    root.title("MediVoice Edge v1.0 — Interactive Hardware Workbench (Dragonwing RB3 Gen 2)")
    root.geometry("1220x780")
    root.configure(bg="#0b2239")

    canvas = tk.Canvas(root, width=1220, height=780, bg="#0d2b45", highlightthickness=0)
    canvas.pack(fill="both", expand=True)

    def on_key(event: Any) -> None:
        k = (event.keysym or "").lower()
        if k in ("1", "space"):
            state.trigger_ptt_translation()
        elif k in ("2", "d"):
            state.next_demo_scenario()
        elif k in ("3", "m"):
            state.toggle_model_tier()
        elif k == "tab":
            state.cycle_screen_tab(1)
        elif k == "p":
            state.toggle_pod_mute()
        elif k in ("plus", "equal"):
            state.adjust_pod_volume(10)
        elif k == "minus":
            state.adjust_pod_volume(-10)
        elif k == "i":
            prompt_custom_sentence()
        elif k == "q":
            root.destroy()

    def prompt_custom_sentence() -> None:
        ans = simpledialog.askstring(
            "Nhập câu Tiếng Việt (Local Device UI)",
            "Nhập câu Tiếng Việt bất kỳ để dịch và chuẩn hóa trên Workbench:",
            initialvalue=state.source_text,
            parent=root,
        )
        if ans and ans.strip():
            state.trigger_ptt_translation(ans.strip())

    root.bind("<Key>", on_key)

    def on_canvas_click(event: Any) -> None:
        x, y = event.x, event.y
        # Check PTT Key 1 (Blue): x in [830..925], y in [545..645]
        if 830 <= x <= 925 and 545 <= y <= 645:
            state.trigger_ptt_translation()
        # Check PTT Key 2 (Cyan): x in [945..1040], y in [545..645]
        elif 945 <= x <= 1040 and 545 <= y <= 645:
            state.next_demo_scenario()
        # Check PTT Key 3 (Amber): x in [1060..1155], y in [545..645]
        elif 1060 <= x <= 1155 and 545 <= y <= 645:
            state.toggle_model_tier()
        # Check Local Device UI Screen Tabs / Area: x in [650..1180], y in [40..390]
        elif 650 <= x <= 1180 and 40 <= y <= 390:
            if 75 <= y <= 110 and 980 <= x <= 1165:
                prompt_custom_sentence()
            else:
                state.cycle_screen_tab(1)
        # Check MediVoice Pod (Bottom-Left circle): center (210, 560), radius 135
        elif (x - 210) ** 2 + (y - 560) ** 2 <= 135**2:
            state.toggle_pod_mute()

    canvas.bind("<Button-1>", on_canvas_click)

    def draw_frame() -> None:
        state.step_physics()
        canvas.delete("all")

        # 0. Blue Silicone Workbench Mat Grid
        canvas.create_rectangle(20, 20, 1200, 760, fill="#0f3556", outline="#1c5685", width=3)
        for gx in range(50, 1180, 60):
            canvas.create_line(gx, 25, gx, 755, fill="#133d63", width=1)
        for gy in range(50, 750, 60):
            canvas.create_line(25, gy, 1195, gy, fill="#133d63", width=1)

        with state.lock:
            tick = state.tick
            st = state.stage

            # =================================================================
            # 1. OSCILLOSCOPE & STAGE ANALYZER (Top-Left: 45, 40 -> 610, 225)
            # =================================================================
            canvas.create_rectangle(45, 40, 610, 225, fill="#161d26", outline="#3c4c63", width=3)
            canvas.create_text(
                65, 58, anchor="w",
                text="BENCH OSCILLOSCOPE — QCS6490 SIGNAL & STAGE LATENCY",
                fill="#ffb900", font=("Consolas", 11, "bold"),
            )
            # Oscilloscope screen
            canvas.create_rectangle(60, 75, 595, 185, fill="#08121a", outline="#1e3a4c", width=2)
            # Audio waveform (CH1 Cyan)
            pts_audio: list[float] = []
            for idx, val in enumerate(state.audio_wave_history):
                px = 68 + idx * 11.0
                py = 130 - math.sin(idx * 0.7 + tick * 0.45) * (val * 42.0)
                pts_audio.extend([px, py])
            if len(pts_audio) >= 4:
                canvas.create_line(*pts_audio, fill="#00f0ff", width=2, smooth=True)

            # NPU waveform (CH2 Purple)
            pts_npu: list[float] = []
            for idx, val in enumerate(state.npu_wave_history):
                px = 68 + idx * 11.0
                py = 172 - val * 55.0
                pts_npu.extend([px, py])
            if len(pts_npu) >= 4:
                canvas.create_line(*pts_npu, fill="#be78ff", width=2, smooth=True)

            canvas.create_text(
                65, 205, anchor="w",
                text=f"Stage: {st:15s} | ASR: {state.last_asr_ms:.0f}ms | MT: {state.last_mt_ms:.0f}ms | Norm: {state.last_norm_ms:.2f}ms | TTS: {state.last_tts_ms:.0f}ms",
                fill="#9ec5e8", font=("Consolas", 10, "bold"),
            )

            # =================================================================
            # 2. USB-C INLINE POWER METER (Mid-Left: 180, 260 -> 485, 360)
            # =================================================================
            # Yellow cable left & right sleeves
            canvas.create_line(70, 310, 180, 310, fill="#ffd800", width=8)
            canvas.create_line(485, 310, 560, 390, fill="#ffd800", width=8)
            # Moving power electrons along the yellow cable
            for e_i in range(4):
                prog = ((tick * 4 + e_i * 25) % 100) / 100.0
                ex = 485 + prog * (560 - 485)
                ey = 310 + prog * (390 - 310)
                canvas.create_oval(ex - 4, ey - 4, ex + 4, ey + 4, fill="#ffffff", outline="#ff5500")

            canvas.create_rectangle(180, 260, 485, 360, fill="#d4aa00", outline="#ffea40", width=2)
            canvas.create_rectangle(195, 270, 470, 350, fill="#070b10", outline="#222", width=2)
            canvas.create_text(
                210, 292, anchor="w",
                text=f"{state.voltage_v:5.2f}V   {state.power_w:5.2f}W",
                fill="#00f0ff", font=("Consolas", 14, "bold"),
            )
            canvas.create_text(
                210, 325, anchor="w",
                text=f"{state.current_a:5.2f}A   {state.energy_mwh:6.1f}mWh  {state.temp_c:4.1f}°C",
                fill="#ffb900", font=("Consolas", 12, "bold"),
            )
            canvas.create_text(
                332, 375, anchor="center",
                text="USB-C INLINE POWER METER",
                fill="#ffea70", font=("Consolas", 10, "bold"),
            )

            # =================================================================
            # 3. LOCAL DEVICE UI SCREEN (Top-Right: 645, 40 -> 1180, 390)
            # =================================================================
            canvas.create_rectangle(645, 40, 1180, 390, fill="#1c222b", outline="#7a8b9e", width=4)
            canvas.create_rectangle(660, 55, 1165, 370, fill="#09101a", outline="#1e2d40", width=2)

            # Header bar on screen
            canvas.create_text(
                675, 72, anchor="w",
                text=f"▶ MediVoice Edge v1.0 - Offline   [{state.current_screen_tab}] (Click Screen to Switch Tab)",
                fill="#dce6f2", font=("Consolas", 10, "bold"),
            )
            # Custom input button on screen
            canvas.create_rectangle(995, 60, 1155, 86, fill="#163b5c", outline="#00f0ff", width=1)
            canvas.create_text(
                1075, 73, anchor="center",
                text="⌨ Nhập câu [I]",
                fill="#00f0ff", font=("Consolas", 9, "bold"),
            )

            # Center circular icon (Airplane / Mic / NPU / Speaker)
            cx_s, cy_s = 912, 138
            ring_r = 30 + (4 if (st != "IDLE" and tick % 2 == 0) else 0)
            ring_col = (
                "#ff5560" if st == "IDLE"
                else "#00f0ff" if st == "LISTENING_ASR"
                else "#be78ff" if st in ("TRANSLATING_MT", "NORMALIZING")
                else "#28eb82"
            )
            canvas.create_oval(
                cx_s - ring_r, cy_s - ring_r, cx_s + ring_r, cy_s + ring_r,
                outline=ring_col, width=3,
            )
            center_sym = (
                "✈️" if st == "IDLE"
                else "🎙️" if st == "LISTENING_ASR"
                else "⚡" if st in ("TRANSLATING_MT", "NORMALIZING")
                else "🔊"
            )
            canvas.create_text(cx_s, cy_s, text=center_sym, fill="#ffffff", font=("Segoe UI Emoji", 20))

            # Language banner & live text on Local Device UI
            canvas.create_text(
                912, 188, anchor="center",
                text="Vietnamese (Tiếng Việt)  ──▶  English (English)",
                fill="#ffffff", font=("Consolas", 12, "bold"),
            )

            if state.current_screen_tab == "SCORER_DIFF":
                canvas.create_text(
                    678, 218, anchor="w", width=470,
                    text=f"RAW MT : {state.raw_mt_text}",
                    fill="#9ec5e8", font=("Consolas", 10),
                )
                canvas.create_text(
                    678, 258, anchor="w", width=470,
                    text=f"SCORER : {state.normalized_mt_text}",
                    fill="#28eb82", font=("Consolas", 10, "bold"),
                )
            elif state.current_screen_tab == "MODEL_SELECTOR":
                canvas.create_text(
                    678, 220, anchor="w", width=470,
                    text=f"Active Primary Model: {state.active_model_display}\n"
                         f"• Locked Validation: 60.57 chrF2 (+2.15 vs Base, CI95 >= 0)\n"
                         f"• Locked Blind Test: 61.40 chrF2 (#1 Confirmed Winner)\n"
                         f"• Quantization Gate: W8A16 (99.3% parity) / W8A8 Calib-256",
                    fill="#ffea70", font=("Consolas", 10),
                )
            else:
                vi_show = state.partial_asr_text if st == "LISTENING_ASR" else state.source_text
                canvas.create_text(
                    678, 216, anchor="w", width=470,
                    text=f"VI: {vi_show}",
                    fill="#ffd866", font=("Consolas", 10),
                )
                canvas.create_text(
                    678, 258, anchor="w", width=470,
                    text=f"EN: {state.normalized_mt_text}",
                    fill="#28eb82", font=("Consolas", 10, "bold"),
                )

            canvas.create_text(
                678, 304, anchor="w",
                text=f"QCS6490 NPU ({state.npu_util_pct:.0f}%) | E2E: {state.last_e2e_ms:.0f}ms | RAM: {state.ram_gb:.2f}GB | {state.active_model_tier.upper()}",
                fill="#8796aa", font=("Consolas", 9),
            )

            # Bottom waveform inside Local Device UI screen
            pts_scr: list[float] = []
            for idx, val in enumerate(state.audio_wave_history):
                px = 678 + idx * 10.0
                py = 342 - math.sin(idx * 0.8 + tick * 0.5) * (val * 22.0)
                pts_scr.extend([px, py])
            if len(pts_scr) >= 4:
                canvas.create_line(*pts_scr, fill=ring_col, width=2, smooth=True)

            canvas.create_text(
                912, 408, anchor="center",
                text="LOCAL DEVICE UI (CLICK TO SWITCH VIEW)",
                fill="#ffffff", font=("Consolas", 12, "bold"),
            )

            # =================================================================
            # 4. QUALCOMM DRAGONWING RB3 GEN 2 BOARD (Center: 420, 415 -> 760, 655)
            # =================================================================
            # Animated cables connecting Pod -> RB3, PTT -> RB3, RB3 -> Screen
            canvas.create_line(345, 560, 420, 560, fill="#1a2430", width=10)
            canvas.create_line(760, 580, 815, 580, fill="#1a2430", width=10)
            canvas.create_line(690, 415, 760, 390, fill="#1a2430", width=8)

            # Moving packets on cables
            for p_i in range(3):
                u = ((tick * 5 + p_i * 33) % 100) / 100.0
                if st in ("LISTENING_ASR", "SPEAKING_TTS"):
                    du = (1.0 - u) if st == "SPEAKING_TTS" else u
                    px = 345 + du * (420 - 345)
                    canvas.create_oval(px - 5, 555, px + 5, 565, fill="#00f0ff", outline="")
                if st != "IDLE" or state.ptt_key1_pressed_ticks > 0:
                    px2 = 815 - u * (815 - 760)
                    canvas.create_oval(px2 - 5, 575, px2 + 5, 585, fill="#328cff", outline="")
                px3 = 690 + u * (760 - 690)
                py3 = 415 + u * (390 - 415)
                canvas.create_oval(px3 - 4, py3 - 4, px3 + 4, py3 + 4, fill="#28eb82", outline="")

            # PCB Board
            canvas.create_rectangle(420, 415, 760, 655, fill="#16221c", outline="#c5a040", width=3)
            # Gold mounting holes
            for mx, my in ((435, 430), (745, 430), (435, 640), (745, 640)):
                canvas.create_oval(mx - 7, my - 7, mx + 7, my + 7, fill="#0f3556", outline="#e6b840", width=3)
            # Central Black Finned Heatsink (QCS6490 SoC + Hexagon NPU)
            hs_outline = "#be78ff" if st in ("TRANSLATING_MT", "NORMALIZING") else "#4a5a6a"
            canvas.create_rectangle(505, 465, 665, 595, fill="#15191f", outline=hs_outline, width=3)
            for fy in range(475, 590, 12):
                canvas.create_line(512, fy, 658, fy, fill="#2a323d", width=3)
            canvas.create_text(
                585, 520, anchor="center",
                text="Qualcomm Dragonwing\nQCS6490 SoC\nHexagon NPU 12 TOPS",
                fill="#ffffff", font=("Consolas", 10, "bold"), justify="center",
            )
            # Status LEDs on RB3 PCB
            canvas.create_oval(725, 595, 737, 607, fill="#28eb82", outline="")
            canvas.create_oval(725, 612, 737, 624, fill="#00f0ff" if st != "IDLE" else "#224433", outline="")
            canvas.create_text(
                590, 675, anchor="center",
                text="DRAGONWING RB3 GEN 2 VISION KIT",
                fill="#dce6f2", font=("Consolas", 11, "bold"),
            )

            # =================================================================
            # 5. MEDIVOICE POD (Bottom-Left: center 210, 560, radius 135)
            # =================================================================
            cx_p, cy_p = 210, 560
            canvas.create_oval(cx_p - 135, cy_p - 135, cx_p + 135, cy_p + 135, fill="#171c22", outline="#384656", width=4)
            canvas.create_oval(cx_p - 92, cy_p - 92, cx_p + 92, cy_p + 92, fill="#101419", outline="#222a34", width=2)

            # Animated 24-segment NeoPixel LED ring around the Pod
            for seg in range(24):
                ang = (seg / 24.0) * 2.0 * math.pi
                lx = cx_p + math.cos(ang) * 82.0
                ly = cy_p + math.sin(ang) * 82.0
                if state.pod_muted:
                    seg_col = "#ff4455"
                elif st == "IDLE":
                    seg_col = "#00d8ee" if (seg + tick) % 4 != 0 else "#006688"
                elif st == "LISTENING_ASR":
                    dist = (seg - (tick % 24)) % 24
                    seg_col = "#00ffff" if dist < 6 else "#004466"
                elif st in ("TRANSLATING_MT", "NORMALIZING"):
                    dist = (seg - (tick * 2 % 24)) % 24
                    seg_col = "#d288ff" if dist < 8 else "#3a1c5c"
                else:  # SPEAKING_TTS
                    seg_col = "#28eb82" if (seg + tick) % 2 == 0 else "#0c6b3c"
                canvas.create_oval(lx - 5, ly - 5, lx + 5, ly + 5, fill=seg_col, outline="")

            # Center button of MediVoice Pod
            canvas.create_oval(cx_p - 46, cy_p - 46, cx_p + 46, cy_p + 46, fill="#1d242c", outline="#3a4856", width=2)
            pod_txt = "MUTE" if state.pod_muted else st.split("_")[0]
            canvas.create_text(cx_p, cy_p, text=f"🎙️\n{pod_txt}", fill="#00f0ff", font=("Consolas", 10, "bold"), justify="center")
            canvas.create_text(
                cx_p, 715, anchor="center",
                text=f"MediVoice Pod (Vol: {state.pod_volume}% — Click to Mute)",
                fill="#ffffff", font=("Consolas", 11, "bold"),
            )

            # =================================================================
            # 6. PTT CONTROLLER (Bottom-Right: 815, 520 -> 1175, 675)
            # =================================================================
            canvas.create_rectangle(815, 520, 1175, 675, fill="#14181f", outline="#3a4454", width=3)

            keys_spec = [
                ("PTT VI→EN\n[Key 1]", 832, 928, "#1068eb", "#4da3ff", state.ptt_key1_pressed_ticks > 0 or st == "LISTENING_ASR"),
                ("NEXT DEMO\n[Key 2]", 948, 1044, "#00a896", "#40f5e0", state.ptt_key2_pressed_ticks > 0),
                ("SWITCH MT\n[Key 3]", 1064, 1160, "#d98200", "#ffc44d", state.ptt_key3_pressed_ticks > 0),
            ]
            for label, kx1, kx2, col_body, col_hi, is_down in keys_spec:
                y_off = 6 if is_down else 0
                # Key shadow/base
                canvas.create_rectangle(kx1, 548, kx2, 636, fill="#090c10", outline="#222")
                # Translucent glowing keycap
                canvas.create_rectangle(
                    kx1 + 4, 540 + y_off, kx2 - 4, 628 + y_off,
                    fill=col_body, outline=col_hi, width=2,
                )
                canvas.create_text(
                    (kx1 + kx2) / 2, 584 + y_off,
                    text=label, fill="#ffffff", font=("Consolas", 10, "bold"), justify="center",
                )
                # Front status LED under each key
                led_on = is_down or (st != "IDLE")
                canvas.create_oval(
                    (kx1 + kx2) / 2 - 6, 650, (kx1 + kx2) / 2 + 6, 662,
                    fill=col_hi if led_on else "#2a3442", outline="",
                )

            canvas.create_text(
                995, 705, anchor="center",
                text="PTT CONTROLLER (CLICK KEYS OR PRESS 1 / 2 / 3)",
                fill="#ffffff", font=("Consolas", 11, "bold"),
            )

            # Bottom status bar
            last_ev = state.event_log[-1] if state.event_log else ""
            canvas.create_text(
                610, 742, anchor="center",
                text=f"{last_ev}   |   Hotkeys: [1/Space] PTT Translate   [2/D] Next Demo   [3/M] Switch Model   [I] Custom VI Text   [Tab] Screen View",
                fill="#a8d1f0", font=("Consolas", 10, "bold"),
            )

        root.after(45, draw_frame)

    # Trigger an initial translation animation on launch so the user sees everything come alive immediately!
    root.after(300, state.trigger_ptt_translation)
    draw_frame()
    root.mainloop()


def run_terminal_tui(state: WorkbenchState, *, demo_tour: bool = False, max_frames: int = 0) -> int:
    """Run the 24-bit ANSI TrueColor interactive CLI workbench in the terminal."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    # Enable Windows virtual terminal sequences
    if os.name == "nt":
        os.system("")

    frame_count = 0
    if demo_tour:
        state.trigger_ptt_translation()

    try:
        sys.stdout.write(f"{ESC}[?25l{ESC}[2J")  # Hide cursor & clear screen
        sys.stdout.flush()

        while True:
            state.step_physics()
            frame_str = render_workbench_frame(state)
            sys.stdout.write(f"{ESC}[H{frame_str}\n")
            sys.stdout.flush()

            frame_count += 1
            if demo_tour:
                if frame_count == 18:
                    state.cycle_screen_tab(1)
                elif frame_count == 28:
                    state.toggle_model_tier()
                    state.cycle_screen_tab(1)
                elif frame_count == 36:
                    state.cycle_screen_tab(1)
                if max_frames > 0 and frame_count >= max_frames:
                    break

            key = poll_key_nonblocking()
            if key is not None:
                kl = key.lower()
                if kl in ("q", "\x03", "\x1b"):
                    break
                elif kl in ("1", " "):
                    state.trigger_ptt_translation()
                elif kl in ("2", "d"):
                    state.next_demo_scenario()
                elif kl in ("3", "m"):
                    state.toggle_model_tier()
                elif kl in ("\t", "s"):
                    state.cycle_screen_tab(1)
                elif kl == "p":
                    state.toggle_pod_mute()
                elif kl in ("+", "="):
                    state.adjust_pod_volume(10)
                elif kl in ("-", "_"):
                    state.adjust_pod_volume(-10)
                elif kl == "l":
                    state.toggle_live_pytorch()
                elif kl == "g":
                    sys.stdout.write(f"{ESC}[?25h\nLaunching Graphical Workbench Window...\n")
                    sys.stdout.flush()
                    launch_graphical_workbench(state)
                    sys.stdout.write(f"{ESC}[?25l{ESC}[2J")
                elif kl == "i":
                    # Show cursor & prompt for custom Vietnamese sentence right in the CLI
                    sys.stdout.write(f"{ESC}[?25h\n{C_CYAN}{BOLD}⌨ Nhập câu Tiếng Việt cần dịch (Enter để chạy): {RESET}")
                    sys.stdout.flush()
                    try:
                        custom_line = input().strip()
                    except EOFError:
                        custom_line = ""
                    sys.stdout.write(f"{ESC}[?25l{ESC}[2J")
                    if custom_line:
                        state.trigger_ptt_translation(custom_line)

            time.sleep(0.07)
    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout.write(f"{ESC}[?25h{RESET}\n")
        sys.stdout.flush()
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--gui",
        action="store_true",
        help="Open the interactive Graphical Hardware Workbench window (Tkinter Canvas).",
    )
    parser.add_argument(
        "--demo-tour",
        action="store_true",
        help="Run an automated animated tour across states and tabs.",
    )
    parser.add_argument(
        "--frames",
        type=int,
        default=0,
        help="Stop after N frames (useful with --demo-tour for non-interactive verification).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    state = WorkbenchState()
    if args.gui:
        launch_graphical_workbench(state)
        return 0
    return run_terminal_tui(state, demo_tour=args.demo_tour, max_frames=args.frames)


if __name__ == "__main__":
    raise SystemExit(main())
