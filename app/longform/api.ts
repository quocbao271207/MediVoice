import { useEffect, useSyncExternalStore } from "react";
import type { Emergency, Kind } from "../api";
import { getLongForm, stopLongForm, subscribeLongForm } from "../longformLocal";

export interface LFSentence {
  id: number;
  no: number;
  paragraph: number;
  text: string;
  translation: string;
  /** provisional: translated at a pause, may still change once; open: the speaker went on,
   *  being heard again; final. */
  status: "provisional" | "open" | "final";
  revision: number;
  kind: Kind | "pending";
  reasons: string[];
  emergency?: Emergency | null;
  lag_s: number | null;
  mt_ms: number | null;
  start_s: number;
  end_s: number;
  reason: string;
  term_hits?: string[];
}

export interface LFStats {
  audio_s: number;
  sentences: number;
  revised: number;
  engine: string;
  asr_rtf: number | null;
  rtf: number | null;
  mt_p50_ms: number | null;
  lag_p50_s: number | null;
  lag_p90_s: number | null;
  decodes?: number;
  simulated: boolean;
}

export interface LFState {
  version: number;
  phase: "idle" | "loading" | "listening" | "finishing" | "done" | "error";
  active: boolean;
  source: "" | "mic" | "file" | "replay" | "simulated";
  file_name: string;
  lang: string;
  target: string;
  pair: string;
  fake: boolean;
  mic_replay: boolean;
  started_at: number | null;
  finished_at: number | null;
  elapsed_s: number;
  total_s: number | null;
  speed: number;
  level: number;
  sentences: LFSentence[];
  tail: string;
  stats: LFStats;
  warning: string;
  error: string;
  reading: { active: boolean; sentence_id: number | null };
  live_read: boolean;
}

export function useLongForm(pair: string): LFState {
  const state = useSyncExternalStore(subscribeLongForm, getLongForm);
  useEffect(() => {
    const hide = () => { if (document.hidden) stopLongForm(); };
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("hashchange", stopLongForm);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("hashchange", stopLongForm);
      stopLongForm();
    };
  }, [pair]);
  return state;
}

export function secs(v: number | null | undefined, digits = 1): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return `${v.toFixed(digits).replace(".", ",")} s`;
}

export function num(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return v.toFixed(digits).replace(".", ",");
}
