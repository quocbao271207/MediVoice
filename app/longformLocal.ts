import { canListen, micPackSize, listen, translate, speak, cancelAudio, mtState, subscribeMT, prepareMT } from "./engine.js";
import { getSnapshot, aiReview, mtFailure, mtProgressText, ensureMicReady } from "./runtime";
import type { LFSentence, LFState } from "./longform/api";

const label = (vi: string, en: string) => document.documentElement.lang === "en" ? en : vi;
const silent = { active: false, sentence_id: null };

function empty(): LFState {
  return {
    version: 0, phase: "idle", active: false, source: "", file_name: "",
    lang: "", target: "", pair: "", fake: false, mic_replay: false,
    started_at: null, finished_at: null, elapsed_s: 0, total_s: null, speed: 1, level: 0,
    sentences: [], tail: "", warning: "", error: "", reading: silent, live_read: false,
    stats: {
      audio_s: 0, sentences: 0, revised: 0, engine: "local", simulated: false,
      asr_rtf: null, rtf: null, mt_p50_ms: null, lag_p50_s: null, lag_p90_s: null,
    },
  };
}

let state = empty();
let session = 0;
let clock: number | undefined;
let stopProgress: (() => void) | undefined;
const listeners = new Set<() => void>();
export const getLongForm = () => state;
export function subscribeLongForm(fn: () => void) {
  listeners.add(fn);
  return () => { listeners.delete(fn); };
}

function update(patch: Partial<LFState>) {
  state = { ...state, ...patch, version: state.version + 1 };
  listeners.forEach((fn) => fn());
}

export function stopLongForm() {
  session++;
  window.clearInterval(clock);
  stopProgress?.();
  stopProgress = undefined;
  if (!state.active && !state.reading.active && state.phase !== "loading") return;
  cancelAudio();
  update({
    active: false, phase: state.sentences.length ? "done" : "idle",
    finished_at: Date.now() / 1000, reading: silent, tail: "", warning: "",
  });
}

function reset() {
  stopLongForm();
  update(empty());
}
if (typeof window !== "undefined") {
  window.addEventListener("booth-reset", reset);
  window.addEventListener("pagehide", reset);
}

export function longFormText(lf: LFState) {
  return lf.sentences.map((s) =>
    s.no + ". [" + lf.lang + "] " + s.text + "\r\n   [" + lf.target + "] " +
    (s.translation || label("[Chưa dịch được]", "[Translation unavailable]"))
  ).join("\r\n\r\n");
}

function median(times: number[]): number {
  const sorted = [...times].sort((a, b) => a - b);
  const i = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[i] : (sorted[i - 1] + sorted[i]) / 2;
}

async function capture(id: number, lang: string, target: string, pair: string) {
  if (!await canListen(lang)) {
    if (id === session) throw new Error(label(
      "Thiết bị chưa hỗ trợ nhận giọng ngoại tuyến cho tiếng này. Hãy thử ngôn ngữ khác.",
      "Offline recognition for this language is unavailable. Try another language.",
    ));
    return;
  }
  if (id !== session) return;
  void prepareMT(lang, target).catch(() => {});
  if (micPackSize(lang)) {
    await ensureMicReady(lang).catch(() => {
      throw new Error(label("Không khởi động được nhận giọng. Hãy thử lại.", "Speech recognition failed to start. Try again."));
    });
    if (id !== session) return;
  }

  let began = performance.now();
  let listeningStarted = false;
  const elapsed = () => (listeningStarted ? (performance.now() - began) / 1000 : 0);
  const times: number[] = [];

  const activateListening = () => {
    if (listeningStarted || id !== session) return;
    listeningStarted = true;
    began = performance.now();
    update({
      ...empty(), lang, target, pair, phase: "listening", active: true,
      source: "mic", started_at: Date.now() / 1000,
    });
    clock = window.setInterval(() => {
      if (id === session) update({ elapsed_s: elapsed() });
    }, 500);
    const showProgress = () => {
      if (id !== session || !state.tail) return;
      const mt = mtState(lang, target);
      const warning = mt.status === "loading" ? mtProgressText(mt) : "";
      if (state.warning !== warning) update({ warning });
    };
    stopProgress = subscribeMT(showProgress);
  };

  while (id === session) {
    const start = elapsed();
    let text = "";
    let micErrCode = "";
    try {
      text = (await listen(
        lang,
        activateListening,
        undefined,
        () => {
          if (id === session) {
            update({
              warning: label(
                "Đang dùng gói offline Vosk (mở bằng Chrome hoặc Safari để nhận giọng chuẩn hơn).",
                "Using offline Vosk fallback (open in Chrome or Safari for better accuracy).",
              ),
            });
          }
        },
      )).trim();
    } catch (err) {
      micErrCode = (err as { code?: string } | null)?.code || "";
    }
    if (id !== session) return;
    if (micErrCode === "not-allowed" || micErrCode === "service-not-allowed") {
      throw new Error(label(
        "Bạn chưa cấp quyền micro. Hãy cho phép truy cập micro trong trình duyệt để bắt đầu ghi âm.",
        "Microphone permission is required. Please allow microphone access to start recording.",
      ));
    }
    if (micErrCode === "audio-capture") {
      throw new Error(label(
        "Không tìm thấy micro trên thiết bị. Hãy kiểm tra micro rồi thử lại.",
        "No microphone detected on this device.",
      ));
    }
    const end = elapsed();
    if (!text) {
      stopLongForm();
      update({ warning: label(
        "Đã dừng vì chưa nhận được câu nói. Hãy thử nói từng câu ngắn rõ hơn.",
        "Stopped because no speech was detected. Try speaking a short sentence clearly.",
      ) });
      return;
    }
    update({ tail: text });
    const mtNow = mtState(lang, target);
    if (mtNow.status === "loading") update({ warning: mtProgressText(mtNow) });
    const t = performance.now();
    const answer = await translate(text, lang, target).catch(() => null);
    if (id !== session) return;
    const mt = performance.now() - t;
    const translation = answer?.text?.trim() ?? "";
    if (translation) times.push(mt);
    const no = state.sentences.length + 1;
    const advisory = answer?.mode === "device";
    const sentence: LFSentence = {
      no, id: no, paragraph: 1, text, translation, revision: 0, status: "final",
      kind: !translation ? "error" : advisory ? "advisory" : "ok",
      reasons: advisory ? [aiReview()] : [],
      start_s: start, end_s: end, mt_ms: translation ? mt : null, lag_s: null, reason: "",
    };
    update({
      sentences: [...state.sentences, sentence], tail: "", warning: "", elapsed_s: elapsed(),
      stats: { ...state.stats, sentences: no, mt_p50_ms: times.length ? median(times) : null },
    });
    if (!translation) {
      // Never prompt for the same model on another sentence after a decline or failure.
      stopLongForm();
      update({ phase: "error", error: mtFailure(mtState(lang, target)) });
      return;
    }
  }
}

function start(lang: unknown) {
  const snap = getSnapshot();
  const pair = snap.pair || "vi-en";
  const langs = pair.split("-");
  const from = typeof lang === "string" && langs.includes(lang) ? lang : snap.source_lang;
  const target = langs.find((l) => l !== from);
  if (!target || !langs.includes(from) || state.active || state.phase === "loading" || document.hidden || snap.busy || snap.continuous.active) {
    throw new Error(label("Chưa thể bắt đầu nghe.", "Cannot start listening right now."));
  }
  stopLongForm();
  const id = session;
  update({ active: false, phase: "loading", warning: label("Đang xin quyền micro…", "Requesting microphone access…"), error: "" });
  void capture(id, from, target, pair).catch((e) => {
    if (id !== session) return;
    stopLongForm();
    update({ active: false, phase: "error", warning: "", error: e instanceof Error ? e.message : label("Không mở được micro.", "Microphone unavailable.") });
  });
}

async function read() {
  const { sentences, target } = state;
  if (state.active || state.reading.active || document.hidden || !sentences.length ||
      sentences.some((s) => !s.translation || (s.kind !== "ok" && s.kind !== "advisory"))) {
    throw new Error(label("Chưa có bản dịch đầy đủ để đọc.", "A complete translation is required."));
  }
  const id = ++session;
  try {
    for (const sentence of sentences) {
      update({ reading: { active: true, sentence_id: sentence.id } });
      await speak(sentence.translation, target);
      if (id !== session) return;
    }
  } catch {
    if (id === session) throw new Error(label("Máy chưa có giọng đọc phù hợp.", "No local voice available."));
  } finally {
    if (id === session) update({ reading: silent });
  }
}

export async function longformRequest(path: string, body?: unknown): Promise<unknown> {
  switch (path) {
    case "/api/longform/state": return state;
    case "/api/longform/start": start((body as { lang?: unknown } | null)?.lang); break;
    case "/api/longform/stop": stopLongForm(); break;
    case "/api/longform/stop_audio": if (state.reading.active) stopLongForm(); break;
    case "/api/longform/read": await read(); break;
    case "/api/longform/export.txt": return longFormText(state);
    case "/api/longform/clear": reset(); break;
    default: return undefined;
  }
  return { ok: true };
}
