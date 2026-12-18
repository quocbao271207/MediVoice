// The TypeScript model input must equal scripts/sign/features.py on real clips
// (fixture: scripts/sign/make_parity_fixture.py). Otherwise the trained network sees
// different numbers in the browser than in training.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { DIM, T_OUT, clipFeatures, type RawClip } from "../src/sign/modelInput.ts";

interface Fx {
  hands: (number[][] | null)[][];
  pose: (number[][] | null)[];
  t: number[];
  wh: [number, number];
  features: number[][];
}
const fx: { clips: Fx[] } = JSON.parse(readFileSync(new URL("./fixtures/sign_parity.json", import.meta.url), "utf8"));

test("model input matches the Python implementation on real clips", () => {
  assert.ok(fx.clips.length >= 3);
  for (const [n, c] of fx.clips.entries()) {
    const raw: RawClip = {
      hands: c.hands.map((pair) => pair.map((h) => (h ? (h as [number, number, number][]) : null))),
      pose: c.pose.map((p) => (p ? (p as [number, number][]) : null)),
      t: c.t,
      w: c.wh[0],
      h: c.wh[1],
    };
    const out = clipFeatures(raw)!;
    assert.equal(out.length, T_OUT * DIM);
    let worst = 0;
    for (let s = 0; s < T_OUT; s++) for (let d = 0; d < DIM; d++) worst = Math.max(worst, Math.abs(out[s * DIM + d] - c.features[s][d]));
    assert.ok(worst < 2e-3, `clip ${n}: max difference ${worst}`);
  }
});
