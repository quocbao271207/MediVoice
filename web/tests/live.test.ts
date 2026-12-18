import assert from "node:assert/strict";
import { test } from "node:test";
import { setImmediate } from "node:timers/promises";
import { SignLive } from "../src/sign/live.ts";
import { LandmarkEngine } from "../src/sign/engine.ts";
import type { NeuralRecognizer } from "../src/sign/neural.ts";
import { performSentence, randomSigner, rng, vocabulary } from "../src/sign/synth.ts";
import type { Recognition } from "../src/sign/types.ts";

test("RB3: restarting while loading keeps one loop and reads each decoded JPEG once", async (t) => {
  const live = new SignLive();
  const pending = Promise.withResolvers<LandmarkEngine>();
  const create = t.mock.method(LandmarkEngine, "create", () => pending.promise);
  const detect = t.mock.fn(() => null);
  const close = t.mock.fn();
  const frame = { src: "blob:1", naturalWidth: 640, complete: true };
  const ticks = new Map<number, FrameRequestCallback>();
  let id = 0;
  globalThis.requestAnimationFrame = (cb) => {
    ticks.set(++id, cb);
    return id;
  };
  globalThis.cancelAnimationFrame = (key) => { ticks.delete(key); };
  Object.assign(globalThis, { HTMLVideoElement: class {} });
  t.mock.method(console, "info", () => {});
  t.mock.method(console, "error", () => {});
  t.after(() => {
    live.dispose();
    for (const key of ["requestAnimationFrame", "cancelAnimationFrame", "HTMLVideoElement"]) Reflect.deleteProperty(globalThis, key);
  });
  const tick = () => {
    assert.equal(ticks.size, 1);
    const [key, cb] = [...ticks][0];
    ticks.delete(key);
    cb(performance.now());
  };
  live.setSource(() => frame as HTMLImageElement);
  const starting = live.start(true, true);
  live.stop();
  const restarting = live.start(true, true);
  assert.equal(live.view.loading, true);
  pending.resolve({ info: { delegate: "CPU" }, detect, close } as unknown as LandmarkEngine);
  await Promise.all([starting, restarting]);
  assert.equal(create.mock.callCount(), 1);
  assert.deepEqual(create.mock.calls[0].arguments, [true, true]);
  assert.equal(live.view.loading, false);
  tick();
  assert.equal(detect.mock.callCount(), 1);
  frame.src = "blob:2";
  frame.complete = false;
  tick();
  assert.equal(detect.mock.callCount(), 1);
  frame.complete = true;
  tick();
  assert.equal(detect.mock.callCount(), 2);
  detect.mock.mockImplementationOnce(() => { throw new Error("context lost"); });
  frame.src = "blob:3";
  tick();
  await setImmediate();
  assert.equal(close.mock.callCount(), 1);
  assert.equal(ticks.size, 0);
  assert.equal(live.view.running, false);
  assert.match(live.view.error, /Tắt camera rồi bật lại/);
  await live.start(true, true);
  assert.equal(create.mock.callCount(), 2);
  assert.equal(detect.mock.callCount(), 4);
  assert.equal(live.view.error, "");
});

for (const change of ["resetSegmenter", "stop"] as const) {
  test(`live signs: ${change} discards an in-flight result and queued events, then accepts new signs`, async (t) => {
    const live = new SignLive();
    // Drive the real segmenter one simulated sentence per tick, without a browser or camera.
    let now = 0;
    let tick: FrameRequestCallback;
    t.mock.method(performance, "now", () => now);
    globalThis.requestAnimationFrame = (callback) => {
      tick = callback;
      return 1;
    };
    globalThis.cancelAnimationFrame = () => {};
    t.after(() => {
      live.dispose();
      Reflect.deleteProperty(globalThis, "requestAnimationFrame");
      Reflect.deleteProperty(globalThis, "cancelAnimationFrame");
    });
    const play = (count: number) => {
      const signer = { ...randomSigner(rng(44), { leftShare: 0 }), dropout: 0 };
      const { frames } = performSentence(vocabulary(count, 15), signer, 7, 450);
      live.simulate(frames);
      now += frames.at(-1)!.t + 1;
      tick(now);
      live.flush();
    };

    const pending = Promise.withResolvers<Recognition>();
    let calls = 0;
    live.neural = {
      classify() {
        calls++;
        return pending.promise;
      },
    } as NeuralRecognizer;
    const events: string[] = [];
    live.cb = {
      onStart: () => events.push("start"),
      onSign: () => events.push("sign"),
      onUtterance: () => events.push("end"),
    };
    await live.start(false);
    play(2);
    await setImmediate();
    assert.equal(calls, 1);
    assert.deepEqual(events, ["start"]);

    live[change]();
    if (change === "stop") await live.start(false);
    pending.resolve({ nbest: [], rejected: true, ambiguous: false, ms: 1, isStatic: false });
    await setImmediate();
    assert.equal(calls, 1);
    assert.deepEqual(events, ["start"]);

    play(1);
    await setImmediate();
    assert.equal(calls, 2);
    assert.deepEqual(events, ["start", "start", "sign", "end"]);
  });
}
