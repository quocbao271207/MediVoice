// Pure helpers of the sign screen (kept out of the React files so tests can import them).

import { compose, type Token } from "./compose.ts";
import type { GuideSign } from "./guideDraw.js";
import { CONCEPT, CONCEPTS, type Lang, type Pack } from "./lexicon.ts";
import type { FrameObs } from "./types.ts";

/** How a sentence signed in `pack` reaches a listener who speaks `out`:
 *  "speak" (same language, text-to-speech only), "pipeline" (one side is Vietnamese: the
 *  app's translation pipeline with its safety gate and visit record), or "phrase-only"
 *  (no direct model for this pair: curated phrases only). */
export function route(pack: Pack, out: Lang): { kind: "speak" | "pipeline" | "phrase-only"; pair?: string; direction?: string } {
  if (out === pack.spoken) return { kind: "speak" };
  if (out === "vi" || pack.spoken === "vi") {
    const foreign = out === "vi" ? pack.spoken : out;
    return { kind: "pipeline", pair: `vi-${foreign}`, direction: `${pack.spoken}_to_${out}` };
  }
  return { kind: "phrase-only" };
}

/** Keep names and numbers literal. Look up isolated signs by their concept,
 *  not a string guess: the word "năm" can refer to a year or the number five. */
export function directSignText(items: Token[], out: Lang, vocabulary: ReadonlyMap<string, GuideSign>): string | null {
  if (!items.length) return null;
  const target = compose(items, out);
  if (target.method === "phrase" || items.every((t) => t.kind === "word" || t.kind === "number")) return target.text;
  if (items.length !== 1 || items[0].kind !== "sign") return null;
  const id = items[0].concept;
  if (CONCEPT[id]) return target.text;
  const entry = vocabulary.get(id);
  if (entry?.forms.length && (out === "vi" || out === "en")) return entry[out] || null;
  return null;
}

/** Concepts named in a sentence, in order (word-boundary match for Latin script, substring for
 *  Chinese / Korean; the longest match wins where two overlap: "khó thở" over "thở"). */
export function conceptsIn(text: string, lang: Lang): string[] {
  const low = text.toLocaleLowerCase("vi");
  const hits: { id: string; at: number; len: number }[] = [];
  for (const k of CONCEPTS) {
    const w = k.m[lang].toLocaleLowerCase("vi");
    if (!w || (w.length < 2 && lang !== "zh")) continue;
    let at = -1;
    if (lang === "zh" || lang === "ko") at = low.indexOf(w);
    else {
      const re = new RegExp(`(^|[^\\p{L}])${w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?=$|[^\\p{L}])`, "u");
      const m = re.exec(low);
      at = m ? m.index + m[1].length : -1;
    }
    if (at >= 0) hits.push({ id: k.id, at, len: w.length });
  }
  hits.sort((a, b) => a.at - b.at || b.len - a.len);
  const out: string[] = [];
  let end = -1;
  for (const h of hits) {
    if (h.at < end) continue;
    out.push(h.id);
    end = h.at + h.len;
  }
  return out;
}

/** Rounds landmarks (smaller file, no visible loss), starts time at 0 and caps the frame count. */
export function compactFrames(frames: FrameObs[], maxFrames = 72): FrameObs[] {
  const step = Math.max(1, Math.ceil(frames.length / maxFrames));
  const t0 = frames[0]?.t ?? 0;
  const r4 = (v: number) => Math.round(v * 1e4) / 1e4;
  return frames
    .filter((_, i) => i % step === 0)
    .map((f) => ({
      t: Math.round(f.t - t0),
      w: f.w,
      h: f.h,
      hands: f.hands.map((h) => ({ side: h.side, score: r4(h.score), lm: h.lm.map((p) => p.map(r4)) })),
      pose: f.pose ? f.pose.map((p) => p.map(r4)) : null,
    }));
}
