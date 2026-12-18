import { useEffect, useState, useSyncExternalStore } from "react";
import type { Snapshot, Turn } from "./api";
import { getHistory, getSnapshot, startRuntime, subscribeRuntime } from "./runtime";

export interface Live {
  snap: Snapshot | null;
  history: Turn[];
  connected: boolean;
}

/** Microphone meter: single-sentence recording (`active`, `elapsed_s`, `level`) and the
 *  "Nói theo" practice recorder (`practice_level`). Levels are 0..1. */
export interface Meter {
  active: boolean;
  elapsed_s: number;
  level: number;
  practice_level: number;
}

/** Reuse `prev` wherever `next` is deep-equal to it (JSON values only). Returns `prev` itself
 *  when nothing changed. */
export function shareStructure<T>(prev: T, next: T): T {
  if (prev === next) return prev;
  if (typeof prev !== "object" || typeof next !== "object" || prev === null || next === null) return next;
  const pa = Array.isArray(prev);
  if (pa !== Array.isArray(next)) return next;
  if (pa) {
    const p = prev as unknown[];
    const n = next as unknown[];
    let same = p.length === n.length;
    const out = new Array(n.length);
    for (let i = 0; i < n.length; i++) {
      out[i] = i < p.length ? shareStructure(p[i], n[i]) : n[i];
      if (out[i] !== p[i]) same = false;
    }
    return same ? prev : (out as T);
  }
  const p = prev as Record<string, unknown>;
  const n = next as Record<string, unknown>;
  const keys = Object.keys(n);
  let same = keys.length === Object.keys(p).length;
  const out: Record<string, unknown> = {};
  for (const k of keys) {
    out[k] = k in p ? shareStructure(p[k], n[k]) : n[k];
    if (out[k] !== p[k] || !(k in p)) same = false;
  }
  return same ? prev : (out as T);
}

// ------------------------------------------------------------------ store
let live: Live = { snap: null, history: [], connected: false };
const subs = new Set<() => void>();

function setLive(patch: Partial<Live>): void {
  let changed = false;
  for (const k of Object.keys(patch) as (keyof Live)[]) {
    if (patch[k] !== live[k]) changed = true;
  }
  if (!changed) return;
  live = { ...live, ...patch };
  subs.forEach((f) => f());
}

function subscribeLive(fn: () => void): () => void {
  subs.add(fn);
  startLive();
  return () => {
    subs.delete(fn);
  };
}

const getLive = (): Live => live;

export function useLive(): Live {
  return useSyncExternalStore(subscribeLive, getLive);
}

/** One slice of the snapshot. `select` must return a primitive or a part of the snapshot
 *  itself (not a new object), so the result is stable while that part is unchanged. */
export function useSnap<T>(select: (snap: Snapshot | null) => T): T {
  return useSyncExternalStore(subscribeLive, () => select(live.snap));
}

// ------------------------------------------------------------------ meter
const METER_ZERO: Meter = { active: false, elapsed_s: 0, level: 0, practice_level: 0 };
let meter: Meter = METER_ZERO;
const meterSubs = new Set<(m: Meter) => void>();

function setMeter(next: Meter): void {
  const m = meter;
  if (m.active === next.active && m.elapsed_s === next.elapsed_s && m.level === next.level && m.practice_level === next.practice_level) {
    return;
  }
  meter = next;
  meterSubs.forEach((f) => f(next));
}

export function getMeter(): Meter {
  return meter;
}

/** Call `fn` on every meter change (not called at subscribe time; read getMeter() for the
 *  current value). Use it to write a CSS variable or a text node without a React render. */
export function subscribeMeter(fn: (m: Meter) => void): () => void {
  meterSubs.add(fn);
  return () => {
    meterSubs.delete(fn);
  };
}

const subscribeMeterStore = (fn: () => void) => subscribeMeter(fn);

/** Meter as React state, for a small leaf component (it re-renders ~12 times a second while
 *  a meter is running). */
export function useMeter(): Meter {
  return useSyncExternalStore(subscribeMeterStore, getMeter);
}

// Only the elapsed clock ticks. The local recognizer does not supply an input level.
let started = false;
let timer: number | undefined;
function syncRuntime(): void {
  const snap = getSnapshot();
  if (snap.recording.active && timer === undefined) {
    const start = performance.now();
    const tick = () => setMeter({
      ...METER_ZERO, active: true, elapsed_s: Math.min(snap.recording.max_s, (performance.now() - start) / 1000),
    });
    tick();
    timer = window.setInterval(tick, 100);
  } else if (!snap.recording.active) {
    window.clearInterval(timer);
    timer = undefined;
    setMeter(METER_ZERO);
  }
  setLive({ snap, history: getHistory(), connected: true });
}

export function startLive(): void {
  if (started) return;
  started = true;
  if (new URLSearchParams(window.location.search).has("static")) document.documentElement.classList.add("no-motion");
  subscribeRuntime(syncRuntime);
  syncRuntime();
  startRuntime();
}

/** Re-render every `ms` while `active` (timers). For an elapsed clock prefer <Elapsed> in
 *  ui.tsx, which keeps the ticking inside one small component. */
export function useTicker(active: boolean, ms = 250): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const id = window.setInterval(() => setNow(Date.now()), ms);
    return () => window.clearInterval(id);
  }, [active, ms]);
  return now;
}
