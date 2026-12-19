// Calls to /api/learn/* and the one shared "what is playing" state of the module.
// Route requests to the in-memory learning module.
import { useSyncExternalStore } from "react";
import { cancelAudio } from "../engine.js";
import type { Lang, SpeakResult } from "./types";

export class LearnError extends Error {
  status: number;
  reason: string;
  constructor(status: number, message: string, reason = "") {
    super(message);
    this.status = status;
    this.reason = reason;
  }
}

/** 409: the pipeline is held by a translation, a batch or another learner action. */
export const isBusy = (e: unknown): boolean => e instanceof LearnError && e.status === 409;
/** 404 session_gone: the server restarted, the session is too old or the learner switched. */
export const isGone = (e: unknown): boolean => e instanceof LearnError && e.reason === "session_gone";
export const errText = (e: unknown): string =>
  e instanceof Error ? e.message : typeof e === "string" ? e : "Có lỗi chưa rõ. Thử lại sau giây lát.";

let visit = 0;
if (typeof window !== "undefined") {
  window.addEventListener("booth-reset", () => {
    visit++;
    setPlaying(null);
  });
}
async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const start = visit;
  const { learnRequest } = await import("../learnLocal");
  if (start !== visit) throw new LearnError(404, "Phiên đã kết thúc.", "session_gone");
  try {
    const result = await learnRequest(path, method === "DELETE" ? { remove:true } : body);
    if (start !== visit) throw new LearnError(404, "Phiên đã kết thúc.", "session_gone");
    return result as T;
  } catch (e) {
    const gone = e instanceof Error && "reason" in e && e.reason === "session_gone";
    throw new LearnError(gone ? 404 : 400, e instanceof Error ? e.message : "Hãy thử lại.", gone ? "session_gone" : "");
  }
}
export const lget = <T>(path: string): Promise<T> => call<T>("GET", path);
export const lpost = <T>(path: string, body: unknown = {}): Promise<T> => call<T>("POST", path, body);
export const ldel = <T>(path: string): Promise<T> => call<T>("DELETE", path);

// ------------------------------------------------------------------ audio
// The laptop has one pair of speakers and the server plays one sound at a time (a second
// request gets 409), so the module keeps one "now playing" key. A play call lasts as long as
// the sound does: the key is the real playing state, not a guess.
let playing: string | null = null;
const subs = new Set<() => void>();
function setPlaying(key: string | null): void {
  if (playing === key) return;
  playing = key;
  subs.forEach((f) => f());
}
const subscribe = (fn: () => void) => {
  subs.add(fn);
  return () => {
    subs.delete(fn);
  };
};
/** Key of the sound being played by this window, or null. */
export function usePlaying(): string | null {
  return useSyncExternalStore(subscribe, () => playing);
}
export const isPlaying = (): boolean => playing !== null;

export interface PlayOutcome {
  ok: boolean;
  /** Nothing was sent: another sound of this window is still playing. */
  skipped?: boolean;
  busy?: boolean;
  gone?: boolean;
  message?: string;
  seconds?: number;
}

/** Run one play call under `key`. Never throws: the outcome says what happened. */
export async function play(key: string, run: () => Promise<SpeakResult & { aborted?: boolean }>): Promise<PlayOutcome> {
  if (playing !== null) {
    // A second tap on the sound that is playing stops it; the first call then ends as "skipped".
    if (playing === key) cancelAudio();
    return { ok: false, skipped: true };
  }
  setPlaying(key);
  try {
    const r = await run();
    // Stopped by the learner (or by leaving the screen): not a failure, so no message.
    if (!r.ok && r.aborted) return { ok: false, skipped: true };
    if (!r.ok) return { ok: false, message: r.message || "Không phát được âm thanh." };
    return { ok: true, seconds: r.seconds };
  } catch (e) {
    return { ok: false, busy: isBusy(e), gone: isGone(e), message: errText(e) };
  } finally {
    setPlaying(null);
  }
}

export type SpeakWhat = { ref: string } | { text: string } | { card_id: string };

export const speakItem = (key: string, lang: Lang, what: SpeakWhat, slow = false): Promise<PlayOutcome> =>
  play(key, () => lpost<SpeakResult>("/api/learn/speak", { lang, slow, ...what }));

export const speakExercise = (key: string, sessionId: string, exerciseId: string, slow = false, part?: string): Promise<PlayOutcome> =>
  play(key, () => lpost<SpeakResult>(`/api/learn/session/${sessionId}/speak`, { exercise_id: exerciseId, slow, part }));

export const playAttempt = (key: string): Promise<PlayOutcome> =>
  play(key, () => lpost<SpeakResult>("/api/learn/attempt/play"));

