// The "Quay kí hiệu" build (pnpm build:quay → web/dist-quay, Run_MediVoice_Quay_Ki_Hieu.bat):
// in Tập kí the signer presses Quay, signs, presses Kết thúc, and the take is saved by the
// server (src/web/sign_recordings.py) into its own folder as "<sign> - lần N.webm" plus the
// landmarks of every frame ("… - lần N.json"), to be uploaded and reviewed: reference videos of
// real signers for the guide, and data to fine-tune the sign models. Nothing in the app changes
// from a take. The normal builds (dist, dist-android) have no Quay button.

import type { FrameObs } from "./types.ts";

/** True only in the Quay kí hiệu build (web/.env.quay). */
export const RECORD_BUILD = import.meta.env.VITE_SIGN_RECORD === "1";
/** A take stops by itself after this long (a forgotten Kết thúc must not fill the disk). */
export const MAX_TAKE_MS = 30_000;
const MAX_FRAMES = 3600;
const MIMES = ["video/webm;codecs=vp9", "video/webm;codecs=vp8", "video/webm", "video/mp4"];

/** The best video format this browser records, or null when it cannot record. */
export function recorderMime(): string | null {
  if (typeof MediaRecorder === "undefined") return null;
  return MIMES.find((m) => MediaRecorder.isTypeSupported(m)) ?? null;
}

export interface Take {
  blob: Blob;
  mime: string;
  ms: number;
  /** Landmarks seen during the take; t in ms from the start of the video. */
  frames: FrameObs[];
  width: number;
  height: number;
}

/** One camera recording at a time, with the landmarks the live loop saw meanwhile. */
export class TakeRecorder {
  private rec: MediaRecorder | null = null;
  private chunks: Blob[] = [];
  private frames: FrameObs[] = [];
  private t0 = 0;
  private size = { width: 0, height: 0 };

  get recording(): boolean {
    return !!this.rec;
  }
  get frameCount(): number {
    return this.frames.length;
  }
  /** Frames with at least one hand so far. */
  handFrames = 0;

  start(stream: MediaStream, mime: string): void {
    this.cancel();
    const track = stream.getVideoTracks()[0];
    const s = track?.getSettings() ?? {};
    this.size = { width: s.width ?? 0, height: s.height ?? 0 };
    // the video only: a take never records sound
    const rec = new MediaRecorder(new MediaStream(track ? [track] : []), { mimeType: mime, videoBitsPerSecond: 4_000_000 });
    const chunks: Blob[] = [];
    this.chunks = chunks;
    this.frames = [];
    this.handFrames = 0;
    rec.ondataavailable = (e) => {
      if (e.data.size) chunks.push(e.data);
    };
    this.t0 = performance.now();
    rec.start(250);
    this.rec = rec;
  }

  addFrame(f: FrameObs): void {
    if (!this.rec || this.frames.length >= MAX_FRAMES) return;
    this.frames.push({ ...f, t: Math.round(f.t - this.t0) });
    if (f.hands.length) this.handFrames++;
  }

  /** Ends the take; resolves when the recorder has handed over the last of the video. */
  stop(): Promise<Take> {
    const rec = this.rec;
    if (!rec) return Promise.reject(new Error("chưa quay"));
    this.rec = null;
    const ms = performance.now() - this.t0;
    const frames = this.frames;
    const chunks = this.chunks;
    const size = this.size;
    return new Promise((resolve, reject) => {
      const done = () => resolve({ blob: new Blob(chunks, { type: rec.mimeType }), mime: rec.mimeType, ms, frames, ...size });
      rec.onerror = () => reject(new Error("camera dừng giữa chừng"));
      if (rec.state === "inactive") done();
      else {
        rec.onstop = done;
        rec.stop();
      }
    });
  }

  /** Drops the take (nothing is saved). */
  cancel(): void {
    const rec = this.rec;
    this.rec = null;
    this.chunks = [];
    this.frames = [];
    this.handFrames = 0;
    if (rec && rec.state !== "inactive") {
      rec.ondataavailable = null;
      rec.onstop = null;
      rec.stop();
    }
  }
}

/** The frames of a take between the first and the last frame with a hand (a few frames of margin):
 *  what the model reads, without the reach for the Quay and Kết thúc buttons around it. */
export function signedSpan(frames: FrameObs[], margin = 3): FrameObs[] {
  let a = -1;
  let b = -1;
  frames.forEach((f, i) => {
    if (!f.hands.length) return;
    if (a < 0) a = i;
    b = i;
  });
  return a < 0 ? [] : frames.slice(Math.max(0, a - margin), b + margin + 1);
}

// ------------------------------------------------------------------ server (sign_recordings.py)
const API = "/api/sign/recordings";

export interface RecordingsInfo {
  enabled: boolean;
  folder: string | null;
}
export interface TakeInfo {
  take: number;
  name: string;
  video: string | null;
  bytes: number;
}
export interface SavedTake {
  indexed?: boolean;
  take: number;
  name: string;
  video: string;
  bytes: number;
  frames: number;
  folder: string;
  read_right: boolean;
}
export interface TakePayload {
  pack: string;
  label: string;
  set: string;
  signer: string;
  consent: true;
  mime: string;
  width: number;
  height: number;
  duration_ms: number;
  frames: FrameObs[];
  reading: { label: string; p: number }[];
  model: Record<string, string>;
}

async function json<T>(r: Response): Promise<T> {
  const d = (await r.json().catch(() => null)) as (T & { detail?: string }) | null;
  if (!r.ok) throw new Error(d?.detail || `HTTP ${r.status}`);
  return d as T;
}

export async function recordingsInfo(): Promise<RecordingsInfo> {
  try {
    return await json<RecordingsInfo>(await fetch(`${API}/info`, { cache: "no-store" }));
  } catch {
    return { enabled: false, folder: null };
  }
}

export async function recordingProgress(pack: string): Promise<Record<string, number>> {
  const q = new URLSearchParams({ pack });
  return json(await fetch(`${API}/progress?${q}`, { cache: "no-store" }));
}

export async function listTakes(pack: string, label: string): Promise<{ takes: TakeInfo[]; folder: string }> {
  const q = new URLSearchParams({ pack, label });
  return json(await fetch(`${API}/takes?${q}`, { cache: "no-store" }));
}

function base64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).replace(/^data:[^,]*,/, ""));
    r.onerror = () => reject(r.error ?? new Error("không đọc được video"));
    r.readAsDataURL(blob);
  });
}

export async function saveTake(take: Take, meta: Omit<TakePayload, "mime" | "width" | "height" | "duration_ms" | "frames">): Promise<SavedTake> {
  const body = {
    ...meta,
    mime: take.mime,
    width: take.width,
    height: take.height,
    duration_ms: Math.round(take.ms),
    frames: take.frames,
    video: await base64(take.blob),
  };
  return json(await fetch(`${API}/takes`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }));
}

export async function deleteTake(pack: string, label: string, take: number): Promise<void> {
  const q = new URLSearchParams({ pack, label, take: String(take) });
  await json(await fetch(`${API}/takes?${q}`, { method: "DELETE" }));
}

export async function openFolder(pack?: string, label?: string): Promise<void> {
  await json(await fetch(`${API}/open`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pack, label }) }));
}
