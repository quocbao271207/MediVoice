import { ApiError, type Outcome, type Snapshot, type Turn } from "./api";
import {
  pairs, translate, speak, listen, canListen, getSpeechSource, micPackSize, prepareMic, cancelAudio,
  mtState, subscribeMT, prepareMT, releaseMT, type MTState,
} from "./engine.js";
import { briefIssues, correctAsrDrugs, validateTranslation } from "./safetyGuard";
import { matchTurn } from "./clinical/emergencyMatch";
import { reviewedEmergencyPhrase } from "./clinical/emergencyPhrases";
import phrasebook from "./learn/content/phrasebook.json";

type Lang = "vi" | "en";
const started = performance.now();
const listeners = new Set<() => void>();
let requestId = 0;
let operation = 0;
let micCheck = 0;
let waitingMic = false;
let requestingMic = false;
const micPreloads = new Map<Lang, Promise<void>>();
let history: Turn[] = [];
const idleRecording = { active: false, elapsed_s: 0, level: 0, max_s: 8 };
const idleConversation: Snapshot["continuous"] = { active: false, started_at: null, segments: [] };

let snap: Snapshot = {
  version: 1, platform: "web", fake: false, mic_replay: null, stage: "IDLE",
  banner: "Bản web giới hạn (Việt ⇄ Anh). Không dùng trong khám chữa bệnh. Không thay thế phiên dịch viên hay đánh giá lâm sàng.",
  worker_status: "READY", direction: "vi_to_en", pair: "vi-en", source_lang: "vi", target_lang: "en",
  model_tier: "local", effective_tier: "local", voice: "female", auto_play: false, alert_sound: false,
  models: { asr: "UNLOADED", local: "UNLOADED", tts: "UNLOADED" },
  tts_note: "Giọng đọc tùy thiết bị và kho âm thanh. Chỉ phát khi bạn yêu cầu.",
  transcript: "", asr_confidence: null, mismatch_warning: null, outcome: null,
  recording: idleRecording, speaking: false, busy: false, continuous: idleConversation, conv_run: null,
  history_count: 0, history_tail: [], batch: null, guard: null, practice: { active: false },
  pairs: [{ id: "vi-en", label: "Việt ⇄ Anh", active: true, status: "ready", note: "" }],
  translation_modes: {},
};

export function readSession() { return { snap, history }; }
export function getSnapshot() { return snap; }
export function getHistory() { return history; }
export function subscribeRuntime(fn: () => void) {
  listeners.add(fn);
  return () => { listeners.delete(fn); };
}

export function isFeedbackBusy(): boolean {
  if (snap.recording.active || snap.busy || snap.continuous.active || snap.speaking || waitingMic || requestingMic) {
    return true;
  }
  // Sign camera: requested (permission prompt, models loading) or live. The camera <video> is the
  // only one fed by a stream; practice guide videos play from a file and do not count.
  if (document.querySelector(".df-cambox.df-active")) return true;
  // Chữ → Kí microphone: its listen runs in signLocal, outside this snapshot.
  if (document.querySelector(".rv-mic-btn.is-live")) return true;
  return Array.from(document.querySelectorAll("video")).some((video) => !!video.srcObject);
}

function update(patch: Partial<Snapshot>) {
  snap = { ...snap, ...patch, version: snap.version + 1 };
  listeners.forEach((notify) => notify());
}

const source = () => snap.source_lang as Lang;
const target = () => snap.target_lang as Lang;
const label = (vi: string, en: string) => document.documentElement.lang === "en" ? en : vi;

function refreshMT() {
  const state = mtState(source(), target());
  const progress = Math.floor(Math.max(0, Math.min(1, state.progress)) * 100) / 100;
  const old = snap.mt;
  if (old && old.status === state.status && old.sizeMB === state.sizeMB &&
      old.progress === progress && old.error === state.error) return;
  const local = state.status === "idle" ? "UNLOADED" : state.status.toUpperCase();
  update({ mt: { ...state, progress }, models: { ...snap.models, local } });
}

export function mtProgressText(mt: MTState) {
  const percent = Math.round(mt.progress * 100);
  if (percent >= 100) return label("Đang khởi động AI…", "Starting AI…");
  return label("Đang chuẩn bị AI", "Preparing AI") + " · " + percent + "%";
}

export function mtFailure(mt: MTState) {
  if (mt.status === "error" || mt.error) {
    const message = label("Không nạp được mô hình AI.", "Could not load the AI model.");
    return message + (mt.error ? " " + mt.error : "") + label(" Hãy thử lại.", " Please try again.");
  }
  if (mt.status === "idle") return label(
    "AI đang được chuẩn bị cho chiều dịch này. Hãy thử bấm Dịch lại.",
    "AI is still preparing for this direction. Please try translating again.",
  );
  return label("AI chưa dịch được câu này. Thử lại với câu ngắn hơn.", "AI could not translate this sentence. Try a shorter one.");
}

export const aiReview = () => label(
  "bản dịch máy chưa kiểm tra",
  "unchecked machine translation",
);

export async function preloadMT() {
  const from = source(), to = target();
  const failed = snap.outcome?.kind === "error" ? snap.outcome : null;
  let ready: boolean;
  try {
    ready = await prepareMT(from, to);
  } catch {
    if (from === source() && to === target() && mtState(from, to).status !== "error") {
      throw new ApiError(503, label("Không tải được AI. Kiểm tra kết nối và thử lại.", "AI download failed. Check your connection and retry."));
    }
    return false;
  } finally {
    refreshMT();
  }
  if (ready && failed && snap.outcome === failed && !snap.busy && snap.transcript === failed.source_text) {
    await localRequest("/api/translate/text", { text: failed.source_text });
  }
  return ready;
}

const CLINIC_EN = [
  "Xin chào.",
  "Tôi cần gặp bác sĩ.",
  "Tôi muốn đặt lịch khám.",
  "Tôi có lịch hẹn hôm nay.",
  "Tôi phải chờ bao lâu?",
  "Bạn cảm thấy thế nào?",
  "Bạn đau ở đâu?",
  "Tôi bị đau đầu.",
  "Tôi bị sốt.",
  "Tôi bị ho.",
  "Tôi bị đau bụng.",
  "Tôi thấy chóng mặt.",
  "Bạn có thể nói chậm hơn không?",
  "Cảm ơn.",
];

// Merge pairs + phrasebook.json (deduped by lower-case Vietnamese text).
const ALL_PHRASES: Array<{ vi: string; en: string }> = (() => {
  const seen = new Set<string>();
  const out: Array<{ vi: string; en: string }> = [];
  const push = (vi?: string, en?: string) => {
    const v = (vi ?? "").trim();
    const e = (en ?? "").trim();
    if (!v || !e) return;
    const k = v.toLowerCase().replace(/[.!?]+$/g, "").trim();
    if (seen.has(k)) return;
    seen.add(k);
    out.push({ vi: v, en: e });
  };
  for (const p of pairs) push(p.vi, p.en);
  for (const p of phrasebook.phrases) push(p.vi, p.en);
  return out;
})();

export function totalPhraseCount() {
  return ALL_PHRASES.length;
}

export function currentPhrases(from = snap.source_lang, to = snap.target_lang, all = false) {
  const srcKey = from === "en" ? "en" : "vi";
  const dstKey = to === "en" ? "en" : "vi";
  if (all) {
    return ALL_PHRASES.map((item) => ({
      source: item[srcKey],
      target: item[dstKey],
    }));
  }
  const byVi = new Map<string, { vi: string; en: string }>(
    ALL_PHRASES.map((item) => [item.vi, item]),
  );
  const selected = CLINIC_EN
    .map((vi) => byVi.get(vi) ?? byVi.get(vi.replace(/\.$/, "")))
    .filter((item): item is { vi: string; en: string } => item !== undefined);
  const list = selected.length ? selected : ALL_PHRASES.slice(0, 14);
  return list.map((item) => ({
    source: item[srcKey],
    target: item[dstKey],
  })).filter((item) => item.source && item.target);
}

function stopped() {
  const run = snap.conv_run;
  return {
    busy: false, stage: "IDLE", speaking: false, speaking_request_id: null, recording: idleRecording, continuous: idleConversation,
    conv_run: run && run.stopped === null ? { ...run, stopped: Date.now() / 1000 } : run,
  };
}

function cancel(patch: Partial<Snapshot> = {}) {
  operation++;
  const wasRequesting = requestingMic;
  requestingMic = false;
  waitingMic = false;
  cancelAudio();
  const nextModels = (wasRequesting || snap.models.asr === "LOADING")
    ? { ...snap.models, asr: "READY" }
    : snap.models;
  update({ ...stopped(), models: nextModels, ...patch });
}

function reset() {
  history = [];
  cancel({ history_count: 0, history_tail: [], outcome: null, transcript: "", conv_run: null, mismatch_warning: null });
  window.dispatchEvent(new Event("booth-reset"));
}

export function setDraft(text: string) {
  if (snap.busy || snap.speaking || snap.continuous.active) cancel();
  update({ transcript: text, outcome: null });
}

function changeDirection(reverse: boolean) {
  const from: Lang = reverse ? "en" : "vi";
  const to: Lang = reverse ? "vi" : "en";
  if (from === source() && to === target()) return;
  const text = snap.outcome?.translated_text || snap.transcript || "";
  cancel({
    pair: "vi-en", source_lang: from, target_lang: to, direction: `${from}_to_${to}`,
    pairs: [{ id: "vi-en", label: "Việt ⇄ Anh", active: true, status: "ready", note: "" }],
    transcript: text, outcome: null, mismatch_warning: null,
  });
  refreshMT();
  void checkMic();
  void warmupActiveModels();
}

async function checkMic() {
  const check = ++micCheck;
  const lang = source();
  const available = await canListen(lang).catch(() => false);
  if (check !== micCheck || lang !== source()) return false;
  const status = !available ? "UNAVAILABLE" : (waitingMic || requestingMic) ? "LOADING" : "READY";
  if (status !== snap.models.asr) update({ models: { ...snap.models, asr: status } });
  return available;
}

function packMB(lang: Lang) {
  return micPackSize(lang);
}

export function ensureMicReady(lang: string): Promise<void> {
  const l = lang as Lang;
  if (!packMB(l)) return Promise.resolve();
  const existing = micPreloads.get(l);
  if (existing) return existing;
  const task = prepareMic(l).finally(() => {
    if (micPreloads.get(l) === task) micPreloads.delete(l);
    void checkMic();
  });
  micPreloads.set(l, task);
  return task;
}

let warmupSeq = 0;

function isOnTranslateRoute() {
  const h = window.location.hash.replace(/^#\/?/, "");
  return !h || h === "dich";
}

function isAppleTouch() {
  return typeof navigator !== "undefined" && (
    /iPhone|iPad|iPod/.test(navigator.userAgent || "") ||
    (navigator.platform === "MacIntel" && (navigator.maxTouchPoints ?? 0) > 1)
  );
}

function isLowBandwidth() {
  const conn = (navigator as Navigator & { connection?: { saveData?: boolean; effectiveType?: string } }).connection;
  return Boolean(conn?.saveData || conn?.effectiveType === "2g" || conn?.effectiveType === "slow-2g");
}

async function warmupActiveModels() {
  if (typeof window === "undefined" || document.hidden || !isOnTranslateRoute() || isLowBandwidth()) return;
  const seq = ++warmupSeq;
  const from = source(), to = target();
  await prepareMT(from, to).catch(() => {});
  refreshMT();
  if (seq !== warmupSeq || document.hidden || from !== source() || !isOnTranslateRoute()) return;
  // Only the mic state is refreshed here. The offline speech pack (33-41 MB, browsers without
  // SpeechRecognition) is never downloaded on its own: record() fetches it after the first mic tap.
  await checkMic();
}

export function micLabel(s: Snapshot, conversation = false) {
  if (requestingMic) return label("Đang xin quyền micro…", "Requesting mic access…");
  if (s.models.asr === "LOADING") return label("Đang khởi động micro…", "Starting mic…");
  if (s.models.asr === "UNAVAILABLE") return label("Mic chưa hỗ trợ", "Mic unavailable");
  return conversation ? "Bắt đầu nghe" : "Nhấn để nói";
}

export function startRuntime() {
  subscribeMT(refreshMT);
  refreshMT();
  void checkMic();
  const initialDelay = isAppleTouch() ? 1200 : 250;
  window.setTimeout(() => void warmupActiveModels(), initialDelay);
  window.addEventListener("pagehide", reset);
  window.addEventListener("hashchange", () => {
    cancel();
    if (isOnTranslateRoute()) {
      window.setTimeout(() => void warmupActiveModels(), isAppleTouch() ? 600 : 120);
    } else {
      warmupSeq++;
      releaseMT();
    }
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      if (snap.continuous.active || snap.stage !== "TRANSLATING_MT") cancel();
      if (isAppleTouch()) {
        warmupSeq++;
        releaseMT();
      }
    }
  });
}

async function play(requested?: unknown, slow = false) {
  const outcome = requested === undefined ? snap.outcome : history.find((t) => t.request_id === requested);
  if (!outcome?.translated_text || outcome.kind === "blocked" || outcome.kind === "error") {
    throw new ApiError(409, label("Chưa có bản dịch để phát.", "No translation to play."));
  }
  const id = ++operation;
  cancelAudio();
  update({ ...stopped(), stage: "SPEAKING_TTS", speaking: true, speaking_request_id: outcome.request_id });
  try {
    await speak(outcome.translated_text, outcome.target_lang as Lang, slow);
    if (id !== operation) return;
    update({
      ...stopped(), models: { ...snap.models, tts: "READY" },
      outcome: snap.outcome?.request_id === outcome.request_id
        ? { ...snap.outcome, confirmed: true, needs_confirm: false } : snap.outcome,
    });
  } catch {
    if (id !== operation) return;
    update({ ...stopped(), models: { ...snap.models, tts: "UNLOADED" } });
    // In-app browsers (Zalo, Messenger, Facebook…) often ship without speech synthesis.
    if (!globalThis.speechSynthesis) throw new ApiError(422, label(
      "Trình duyệt này không có giọng đọc. Hãy mở bằng Chrome hoặc Safari.",
      "This browser has no voice playback. Please open it in Chrome or Safari.",
    ));
    throw new ApiError(422, label(
      "Máy này chưa phát được giọng đích. Bạn có thể đọc bản dịch trên màn hình.",
      "No local voice available. You can still read the translation.",
    ));
  }
}

function segment(phase: string, text = ""): Snapshot["continuous"] {
  return snap.continuous.active ? { ...snap.continuous, segments: [{ phase, source_text: text }] } : idleConversation;
}

/** The red "Cảnh báo cấp cứu" result of a turn (the app's matcher, ported to the browser);
 *  null when nothing is mentioned or the browser cannot run it. */
function emergencyOf(sourceText: string, translated: string, from: Lang, to: Lang): Outcome["emergency"] {
  try {
    return matchTurn(sourceText, translated, from, to);
  } catch {
    return null;
  }
}

async function translateTurn(rawText: string, id: number, captureMs: number | null = null) {
  const from = source(), to = target();
  const origin = snap.continuous.active ? "conversation" : captureMs === null ? "text" : "mic";
  const text = origin === "mic" || origin === "conversation" ? correctAsrDrugs(rawText, from) : rawText;
  update({
    busy: true, stage: "TRANSLATING_MT", transcript: text, outcome: null, recording: idleRecording,
    continuous: segment("translating", text),
  });
  const start = performance.now();
  // A bare emergency phrase ("Lịm đi.", "Seizing.") is too short for the model: the reviewed
  // wording is used when the whole utterance is one of them.
  const reviewed = reviewedEmergencyPhrase(text, from, to);
  const answer = reviewed !== null
    ? { text: reviewed, mode: "phrase" as const }
    : await translate(text, from, to).catch(() => null);
  if (id !== operation) return;
  const mt = performance.now() - start;
  refreshMT();
  const translated = answer?.text?.trim() ?? "";
  const unverified = answer?.mode === "device";
  const error = translated ? "" : mtFailure(mtState(from, to));

  // A reviewed phrase needs no automatic comparison (its wording was checked by hand; the
  // number check would misread "one side" as the number 1).
  const safety = translated && reviewed === null
    ? validateTranslation(text, translated, from, to)
    : { passed: true, issues: [], warnings: [] };
  const reasons: string[] = [];
  const codes: string[] = [];
  if (unverified) reasons.push(aiReview());
  if (!safety.passed) {
    codes.push("SAFETY_MISMATCH");
    // A few words per issue: the screens show them in one small line under the translation.
    reasons.push(...briefIssues(safety.issues, document.documentElement.lang === "en"));
  }

  const outcome: Outcome = {
    request_id: ++requestId, source_text: text, translated_text: translated, source_lang: from, target_lang: to,
    kind: !translated ? "error" : (!safety.passed || unverified) ? "advisory" : "ok",
    origin, engine: answer?.mode ?? "",
    error, codes, reasons,
    emergency: emergencyOf(text, translated, from, to),
    asr_ms: captureMs, mt_ms: mt, total_ms: (captureMs ?? 0) + mt, tts_first_ms: null, asr_confidence: null,
    is_current: true, confirmed: false, needs_confirm: !!translated,
  };
  const time = new Date().toTimeString().slice(0, 8);
  history = [...history, { ...outcome, time }];
  update({
    outcome, busy: false, stage: "IDLE", history_tail: history.slice(-10), history_count: history.length,
    // The note under the translation says it once; no second banner above the source box.
    mismatch_warning: null,
  });
  return outcome;
}

async function record(conversation: boolean) {
  if (waitingMic || requestingMic) {
    cancel();
    return;
  }
  cancel();
  const id = operation;
  const lang = source();
  const available = snap.models.asr === "READY" ? true : await checkMic();
  if (id !== operation) return;
  if (!available) throw new ApiError(422, label(
    "Máy chưa có nhận giọng ngoại tuyến cho ngôn ngữ này. Hãy gõ hoặc chọn câu mẫu.",
    "Offline recognition is unavailable for this language. Type or use a sample.",
  ));
  if (packMB(lang)) {
    waitingMic = true;
    update({ busy: true, models: { ...snap.models, asr: "LOADING" } });
    try {
      await ensureMicReady(lang);
    } catch {
      if (id === operation) {
        cancel();
        throw new ApiError(503, label("Không khởi động được nhận giọng. Hãy thử lại hoặc gõ câu.", "Could not start speech recognition. Try again or type."));
      }
      return;
    } finally {
      waitingMic = false;
      await checkMic();
    }
    if (id !== operation) return;
  }

  let firstTurn = true;
  do {
    let captureStart = performance.now();
    if (firstTurn) {
      requestingMic = true;
      update({ busy: true, models: { ...snap.models, asr: "LOADING" } });
    } else {
      update({
        recording: { ...idleRecording, active: true }, busy: true, stage: "RECORDING_MIC",
        continuous: segment("listening"), outcome: null,
      });
    }
    const onCaptureStart = () => {
      if (id !== operation) return;
      requestingMic = false;
      captureStart = performance.now();
      if (conversation && !snap.continuous.active) {
        const now = Date.now() / 1000;
        update({
          continuous: { active: true, started_at: now, segments: [{ phase: "listening", source_text: "" }] },
          conv_run: { after: requestId, started: now, stopped: null },
          recording: { ...idleRecording, active: true }, busy: true, stage: "RECORDING_MIC", outcome: null,
          transcript: "", mismatch_warning: null, models: { ...snap.models, asr: "READY" },
        });
      } else {
        update({
          recording: { ...idleRecording, active: true }, busy: true, stage: "RECORDING_MIC",
          continuous: segment("listening"), outcome: null,
          transcript: "", mismatch_warning: null, models: { ...snap.models, asr: "READY" },
        });
      }
    };
    firstTurn = false;

    let text = "";
    let micErrorCode = "";
    const onInterim = (liveText: string) => {
      if (id !== operation || !liveText) return;
      update({
        transcript: liveText,
        continuous: segment("listening", liveText),
      });
    };
    const onFallback = () => {
      if (id !== operation) return;
      update({
        mismatch_warning: label(
          "Đang dùng gói offline Vosk (mở bằng Chrome hoặc Safari để nhận giọng chuẩn hơn)",
          "Using offline Vosk fallback (open in Chrome or Safari for better accuracy)",
        ),
      });
    };
    try {
      text = (await listen(lang, onCaptureStart, onInterim, onFallback)).trim();
    } catch (err) {
      micErrorCode = (err as { code?: string } | null)?.code || "";
    }
    requestingMic = false;
    if (id !== operation) return;
    if (micErrorCode === "not-allowed" || micErrorCode === "service-not-allowed") {
      cancel({ models: { ...snap.models, asr: "READY" } });
      throw new ApiError(403, label(
        "Bạn chưa cấp quyền micro. Hãy cho phép truy cập micro trong trình duyệt để bắt đầu ghi âm.",
        "Microphone permission is required. Please allow microphone access to start recording.",
      ));
    }
    if (micErrorCode === "audio-capture") {
      cancel({ models: { ...snap.models, asr: "READY" } });
      throw new ApiError(422, label(
        "Không tìm thấy micro trên thiết bị. Hãy kiểm tra micro rồi thử lại.",
        "No microphone detected on this device.",
      ));
    }
    if (!text || text.length > 500) {
      cancel({ models: { ...snap.models, asr: "READY" } });
      throw new ApiError(422, label(
        "Chưa nhận được câu nói. Hãy thử nói rõ hơn hoặc gõ chữ.",
        "No usable speech. Speak a short phrase clearly or type.",
      ));
    }
    const result = await translateTurn(text, id, performance.now() - captureStart);
    if (id !== operation) return;
    if (result?.error) {
      cancel();
      if (conversation) throw new ApiError(422, result.error);
      return;
    }
  } while (conversation && snap.continuous.active && id === operation);
}

function systemInfo() {
  const turns = history.filter(t => !!t.translated_text);
  function stats(field: "total_ms" | "asr_ms" | "mt_ms") {
    const data = turns.map(t => t[field]).filter((v): v is number => v !== null).sort((a, b) => a - b);
    const n = data.length;
    if (!n) return null;
    const p50 = (data[Math.floor((n - 1) / 2)] + data[Math.floor(n / 2)]) / 2;
    return { p50, p95: data[Math.ceil(0.95 * n) - 1], max: data[n - 1], n };
  }
  const speechSrc = getSpeechSource(source());
  const asrName = speechSrc === "browser" ? "Trình duyệt (ưu tiên)" : speechSrc === "vosk" ? "Vosk cục bộ" : "Không hỗ trợ";
  const labels: Record<string, string> = {
    asr: asrName,
    local: "Dịch AI · " + snap.source_lang.toUpperCase() + " → " + snap.target_lang.toUpperCase(),
    tts: "Giọng cục bộ",
  };
  return {
    fake: false, app_version: "2.2.0 · Web VI⇄EN", release_banner: snap.banner, hardware: "Trình duyệt trên thiết bị",
    manifest_verifying: false, model_states: snap.models,
    models: Object.entries(snap.models).map(([id, state]) => ({
      id, name: labels[id], short: labels[id], state, exists: state === "READY",
      device: "web", dtype: "", sha: "", verified: false, size_mb: null,
    })),
    tiers: [{ id: "local", label: labels.local }],
    settings: { auto_play: false, voice: snap.voice, model_tier: "local", safety_gate: "client_vi_en", numbers_as_words: false },
    offline: { bind: "MT & VSL trên máy", hf_hub_offline: false, transformers_offline: false, external_assets: false },
    latency: {
      total: stats("total_ms"), tts_first: null, asr: stats("asr_ms"), mt: stats("mt_ms"),
      under_2s: turns.filter(t => t.total_ms != null && t.total_ms < 2000).length, simulated: false,
    },
    host: { platform: navigator.platform || "Web" }, worker_log_tail: [],
    audit: history.slice(-20).map(t => [t.time, t.source_text.length + " ký tự", Math.round(t.total_ms ?? 0) + " ms"].join(" · ")),
    uptime_s: Math.floor((performance.now() - started) / 1000), turn_log_dir: "",
  };
}

export async function localRequest(path: string, body?: unknown): Promise<unknown> {
  const args = body && typeof body === "object" ? body as Record<string, unknown> : {};
  switch (path) {
    case "/api/state": return snap;
    case "/api/history": return { items: history };
    case "/api/system": return systemInfo();
    case "/api/system/reverify": await checkMic(); break;
    case "/api/settings":
      if (args.auto_play === true) throw new ApiError(422, label(
        "Bản web chỉ phát khi bạn nhấn Nghe cho từng câu.",
        "The web demo plays audio only when you tap Play.",
      ));
      if (args.voice !== undefined && args.voice !== snap.voice) throw new ApiError(422, label(
        "Bản web dùng giọng có sẵn, chưa hỗ trợ đổi giọng.", "Voice selection is not available on the web demo.",
      ));
      if (typeof args.alert_sound === "boolean") update({ alert_sound: args.alert_sound });
      break;
    case "/api/session/reset": reset(); break;
    case "/api/translate/pair":
      changeDirection(typeof args.reverse === "boolean" ? args.reverse : source() !== "vi");
      break;
    case "/api/translate/direction": {
      const direction = args.direction ?? (source() === "vi" ? "en_to_vi" : "vi_to_en");
      if (direction !== "vi_to_en" && direction !== "en_to_vi") throw new ApiError(422, "Chiều dịch không hợp lệ.");
      changeDirection(direction === "en_to_vi");
      break;
    }
    case "/api/translate/text": {
      const text = typeof args.text === "string" ? args.text.trim() : "";
      if (!text || text.length > 500) throw new ApiError(422, label("Nhập một câu từ 1 đến 500 ký tự.", "Enter 1 to 500 characters."));
      cancel();
      await translateTurn(text, operation);
      break;
    }
    case "/api/translate/record":
      if (args.action === "stop" || snap.recording.active || waitingMic || requestingMic) cancel();
      else await record(false);
      break;
    case "/api/conversation/start":
      if (!snap.continuous.active) await record(true);
      break;
    case "/api/translate/replay":
    case "/api/translate/confirm":
      await play(args.request_id, args.slow === true);
      break;
    case "/api/translate/cancel":
    case "/api/conversation/stop":
    case "/api/translate/stop_audio": cancel(); break;
    default: return undefined;
  }
  return { ok: true };
}
