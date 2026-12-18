// Tập kí (practice) on the Kí hiệu screen: the learner picks a sign, copies the guide's pictures in
// front of the camera, and sees what the trained model read. The verdict is only the model's
// reading ("Đúng rồi" = the model's first reading is the chosen sign), never a judgement of how
// well the sign was made: the model is right on most clips of signers it has never seen, not all.

import type { GuideSign } from "./guideDraw.js";
import type { Recognition } from "./types.ts";

/** Keep the guide's order but never offer a label outside the active model. */
export function practiceSigns(guide: GuideSign[] | null, labels: readonly string[]): GuideSign[] {
  const allowed = new Map(labels.map((label) => [label.normalize("NFC"), label]));
  if (!guide) {
    // If the guide is missing, the camera can still recognise the model's own labels.
    return Array.from(allowed.values(), (label) => ({ label, cat: "", vi: label, en: label, forms: [] }));
  }
  return guide.flatMap((sign) => {
    if (sign.skip || (!sign.forms.length && !sign.cue)) return [];
    const key = sign.label.normalize("NFC");
    const label = allowed.get(key);
    if (!label) return [];
    allowed.delete(key);
    return [label === sign.label ? sign : { ...sign, label }];
  });
}

export interface Verdict {
  /** none: nothing was read; right: the model's first reading is the target; wrong: it is another sign. */
  kind: "none" | "right" | "wrong";
  /** The reading the verdict is about (one attempt may be read as several signs). */
  main: Recognition | null;
  /** 1-based place of the target among the first three readings of `main`; 0 when not there. */
  rank: number;
  /** How many signs the model saw in the attempt. */
  count: number;
  /** The model was unsure: below its own confidence threshold, or the first two nearly tied. */
  unsure: boolean;
}

/** The verdict of one attempt (`readings`: the signs the model read, in order) for the target concept.
 *  When the attempt was read as several signs, the one read as the target counts if there is one,
 *  otherwise the most confident one; `count` says how many there were so the screen can tell. */
export function practiceVerdict(readings: Recognition[], target: string): Verdict {
  const usable = readings.filter((r) => r.nbest.length > 0);
  if (!usable.length) return { kind: "none", main: null, rank: 0, count: 0, unsure: false };
  const main = usable.find((r) => r.nbest[0].concept === target) ?? usable.reduce((a, b) => (b.nbest[0].p > a.nbest[0].p ? b : a));
  const rank = main.nbest.slice(0, 3).findIndex((c) => c.concept === target) + 1;
  return { kind: rank === 1 ? "right" : "wrong", main, rank, count: usable.length, unsure: main.rejected || main.ambiguous };
}

/** Next / previous index in a list of n, wrapping around. */
export const step = (i: number, by: number, n: number): number => (n ? (((i + by) % n) + n) % n : 0);
