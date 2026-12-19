// Read-aloud paths of public/engine.js with stubbed browser speech and audio.
// Each case loads its own copy of the engine, so voice lists and audio state never leak.
import nodeTest from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import '../public/engine.js';
import { pairs } from '../public/phrases.js';

// A read that never settles is exactly the defect these cases guard against: fail, do not hang.
const test = (name, fn) => nodeTest(name, { timeout: 15_000 }, fn);

const FREE_VI = 'Câu tự do này không có trong kho câu mẫu';
const FREE_EN = 'This free sentence is not in the curated list';
const VI_LOCAL = { name: 'Vi', lang: 'vi-VN', localService: true };
const EN_LOCAL = { name: 'En', lang: 'en-US', localService: true };
const IPHONE = {
  userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1',
  platform: 'iPhone', maxTouchPoints: 5,
};

let serial = 0;
const flush = () => new Promise(resolve => setImmediate(resolve));
const settle = promise => promise.then(() => ({ ok: true }), error => ({ ok: false, error }));

class Utterance {
  constructor(text) { this.text = text; this.rate = 1; this.lang = ''; this.voice = null; }
}

// behave: 'end' (start then end), 'no-end' (start, never ends), 'stuck' (claims to speak, no
// event at all), 'silent' (dropped: no event, speaking stays false), 'error' (fails at once).
function makeSynth(voices, behave = 'end') {
  const listeners = new Set();
  return {
    speaking: false, pending: false, paused: false,
    voices, spoken: [], cancels: 0, listeners,
    getVoices() { return this.voices; },
    addEventListener(type, fn) { if (type === 'voiceschanged') listeners.add(fn); },
    removeEventListener(type, fn) { listeners.delete(fn); },
    cancel() { this.cancels++; this.speaking = false; },
    resume() {},
    speak(utterance) {
      this.spoken.push(utterance);
      const mode = typeof behave === 'function' ? behave(this.spoken.length) : behave;
      if (mode === 'silent') return;
      this.speaking = true;
      if (mode === 'stuck') return;
      queueMicrotask(() => {
        if (mode === 'error') {
          this.speaking = false;
          utterance.onerror?.({ error: 'synthesis-failed' });
          return;
        }
        utterance.onstart?.();
        if (mode === 'no-end') return;
        this.speaking = false;
        utterance.onend?.();
      });
    },
  };
}

function makeAudio({ resume = 'ok' } = {}) {
  const log = { contexts: 0, resumes: 0, decoded: 0, started: [], stopped: 0, sizes: [] };
  class Context {
    constructor() { log.contexts++; this.state = 'suspended'; this.destination = {}; }
    resume() {
      log.resumes++;
      if (resume === 'never') return new Promise(() => {});
      this.state = 'running';
      return Promise.resolve();
    }
    async decodeAudioData(bytes) { log.decoded++; return { bytes: bytes.byteLength }; }
    createBufferSource() {
      const source = {
        playbackRate: { value: 1 }, onended: null,
        connect() {}, disconnect() {},
        start(when, offset, length) {
          log.started.push({ offset, length, rate: source.playbackRate.value });
          log.sizes.push(source.buffer?.bytes);
          queueMicrotask(() => source.onended?.());
        },
        stop() { log.stopped++; },
      };
      return source;
    }
  }
  return { Context, log };
}

// Clip table in the shape of public/assets/speech.json: one [offset, length] per curated pair.
const TABLE = Object.fromEntries(['vi', 'en'].map((lang, n) =>
  [lang, pairs.map((_, i) => [i * 2 + n, 1.5])]));

// Clip table in the shape of public/assets/sign-speech.json: the same ranges per language, plus
// the sentences as the Kí hiệu screen shows them.
const SIGN = {
  vi: [[0.06, 0.5], [0.9, 1.7], [2.9, 0.7]],
  en: [[0.06, 0.6], [1.0, 1.9], [3.2, 0.9]],
  text: {
    vi: ['Bác sĩ.', 'Tôi bị sốt (đã 3 ngày).', 'Ở đâu?'],
    en: ['doctor', 'I have a fever (for 3 days).', 'well / healthy'],
  },
};
const CURATED_BYTES = 16;
const SIGN_BYTES = 32;
const file = url => String(url).split('/').at(-1);

// sign: a table like SIGN, false (the pack is not on the server) or 'never' (the table stalls).
function makeFetch({ gate, sign = SIGN, curated = true } = {}) {
  const calls = [];
  const fetch = async url => {
    const path = String(url);
    calls.push(path);
    if (gate) await gate;
    if (path.endsWith('/assets/speech.json')) return curated ? { ok: true, json: async () => TABLE } : { ok: false };
    if (/\/assets\/(?:vi|en)\.mp3$/.test(path)) return { ok: true, arrayBuffer: async () => new ArrayBuffer(CURATED_BYTES) };
    if (path.endsWith('/assets/sign-speech.json')) {
      if (sign === 'never') return new Promise(() => {});
      return sign ? { ok: true, json: async () => sign } : { ok: false };
    }
    if (/\/assets\/sign-(?:vi|en)\.mp3$/.test(path) && sign) {
      return { ok: true, arrayBuffer: async () => new ArrayBuffer(SIGN_BYTES) };
    }
    return { ok: false };
  };
  return { fetch, calls };
}

const NAMES = ['speechSynthesis', 'SpeechSynthesisUtterance', 'AudioContext', 'webkitAudioContext',
  'fetch', 'navigator', 'document', 'location'];
const ORIGINAL = NAMES.map(name => [name, Object.getOwnPropertyDescriptor(globalThis, name)]);

function restoreGlobals() {
  for (const [name, descriptor] of ORIGINAL) {
    if (descriptor) Object.defineProperty(globalThis, name, descriptor);
    else delete globalThis[name];
  }
}

// A fresh copy of the engine that sees exactly the given browser globals.
async function engine(t, globals = {}) {
  restoreGlobals();
  // Without a server in the case, every sound file is simply missing (never the real network).
  const given = { fetch: async () => ({ ok: false }), ...globals };
  if (given.speechSynthesis && !given.SpeechSynthesisUtterance) given.SpeechSynthesisUtterance = Utterance;
  for (const [name, value] of Object.entries(given)) {
    Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
  }
  t.after(restoreGlobals);
  return import('../public/engine.js?speak=' + (++serial));
}

function mockTimers(t) {
  t.mock.timers.enable({ apis: ['setTimeout', 'setInterval'] });
  return async (ms, step = 50) => {
    for (let at = 0; at < ms; at += step) {
      t.mock.timers.tick(step);
      await flush();
    }
  };
}

test('no speech synthesis at all: free text rejects as "no voice", it never hangs', async t => {
  const { speak } = await engine(t);
  await assert.rejects(speak(FREE_VI, 'vi'), { message: 'No local voice', code: 'no-voice' });
});

test('an empty voice list still tries the language after the short wait', async t => {
  const synth = makeSynth([]);
  const advance = mockTimers(t);
  const { speak } = await engine(t, { speechSynthesis: synth });
  const result = settle(speak(FREE_VI, 'vi'));
  await advance(1600);
  assert.deepEqual(await result, { ok: true });
  assert.equal(synth.spoken.length, 1);
  assert.equal(synth.spoken[0].lang, 'vi-VN');
  assert.equal(synth.spoken[0].voice, null);
});

test('voices without the language reject instead of reading with a wrong-language voice', async t => {
  const synth = makeSynth([EN_LOCAL]);
  const { speak } = await engine(t, { speechSynthesis: synth });
  await assert.rejects(speak(FREE_VI, 'vi'), { code: 'no-voice' });
  assert.equal(synth.spoken.length, 0, 'nothing may be spoken with the English voice');

  // The English sentence is still read, and a Vietnamese voice that appears later is used.
  await speak(FREE_EN, 'en');
  assert.equal(synth.spoken.at(-1).voice, EN_LOCAL);
  synth.voices = [EN_LOCAL, VI_LOCAL];
  await speak(FREE_VI, 'vi');
  assert.equal(synth.spoken.at(-1).voice, VI_LOCAL);
});

test('a curated sentence plays its recorded clip, downloaded once and without the sentence in a URL', async t => {
  const synth = makeSynth([EN_LOCAL]);
  const audio = makeAudio();
  const net = makeFetch();
  const { speak } = await engine(t, { speechSynthesis: synth, AudioContext: audio.Context, fetch: net.fetch });
  const index = 7;
  await speak(pairs[index].en, 'en');
  assert.deepEqual(audio.log.started, [{ offset: TABLE.en[index][0], length: 1.5, rate: 1 }]);
  assert.equal(synth.spoken.length, 0, 'the device voice is not used when a clip exists');
  assert.equal(net.calls.length, 2);
  assert.ok(net.calls.some(url => url.endsWith('/assets/speech.json')));
  assert.ok(net.calls.some(url => url.endsWith('/assets/en.mp3')));
  assert.ok(net.calls.every(url => !decodeURIComponent(url).includes(pairs[index].en)));

  await speak(pairs[index + 1].en.toUpperCase(), 'en', true);
  assert.equal(net.calls.length, 2, 'the pack is not downloaded again');
  assert.equal(audio.log.decoded, 1);
  assert.deepEqual(audio.log.started[1], { offset: TABLE.en[index + 1][0], length: 1.5, rate: 0.75 });
});

test('Vietnamese with a local voice reads on the device first, also for a curated sentence', async t => {
  const synth = makeSynth([VI_LOCAL]);
  const audio = makeAudio();
  const net = makeFetch();
  const { speak } = await engine(t, { speechSynthesis: synth, AudioContext: audio.Context, fetch: net.fetch });
  await speak(pairs[3].vi, 'vi', true);
  assert.equal(synth.spoken.length, 1);
  assert.equal(synth.spoken[0].voice, VI_LOCAL);
  assert.equal(synth.spoken[0].rate, 0.7);
  assert.equal(net.calls.length, 0);
});

test('cancelAudio rejects the read with AbortError, also on browsers without throwIfAborted', async t => {
  const synth = makeSynth([VI_LOCAL], 'no-end');
  const { speak, cancelAudio } = await engine(t, { speechSynthesis: synth });
  const original = Object.getOwnPropertyDescriptor(AbortSignal.prototype, 'throwIfAborted');
  let outcome;
  delete AbortSignal.prototype.throwIfAborted;
  try {
    const result = settle(speak(FREE_VI, 'vi'));
    await flush();
    assert.equal(synth.spoken.length, 1);
    cancelAudio();
    outcome = await result;
  } finally {
    Object.defineProperty(AbortSignal.prototype, 'throwIfAborted', original);
  }
  assert.equal(outcome.ok, false);
  assert.equal(outcome.error.name, 'AbortError');
  assert.ok(synth.cancels >= 1, 'the device voice is stopped');
  assert.equal(synth.spoken.length, 1, 'a cancelled read is not retried');
});

test('a new read cancels the previous one', async t => {
  const synth = makeSynth([VI_LOCAL], count => (count === 1 ? 'no-end' : 'end'));
  const { speak } = await engine(t, { speechSynthesis: synth });
  const first = settle(speak(FREE_VI, 'vi'));
  await flush();
  await speak('Câu thứ hai', 'vi');
  assert.equal((await first).error.name, 'AbortError');
  assert.equal(synth.spoken.length, 2);
});

test('cancel during the clip download returns at once; the download is kept for the next tap', async t => {
  let open;
  const gate = new Promise(resolve => { open = resolve; });
  const synth = makeSynth([EN_LOCAL]);
  const audio = makeAudio();
  const net = makeFetch({ gate });
  const { speak, cancelAudio } = await engine(t, { speechSynthesis: synth, AudioContext: audio.Context, fetch: net.fetch });
  const first = settle(speak(pairs[0].en, 'en'));
  await flush();
  assert.equal(net.calls.length, 2);
  cancelAudio();
  assert.equal((await first).error.name, 'AbortError');
  assert.equal(audio.log.started.length, 0);

  const second = settle(speak(pairs[1].en, 'en'));
  await flush();
  assert.equal(net.calls.length, 2, 'the same download is shared, not restarted');
  open();
  assert.deepEqual(await second, { ok: true });
  assert.equal(audio.log.decoded, 1);
  assert.equal(audio.log.started.length, 1);
  assert.equal(synth.spoken.length, 0);
});

test('deadline: a voice that never starts rejects after one retry, not four attempts', async t => {
  const synth = makeSynth([VI_LOCAL], 'stuck');
  const advance = mockTimers(t);
  const { speak } = await engine(t, { speechSynthesis: synth });
  let outcome;
  void settle(speak(FREE_VI, 'vi')).then(value => { outcome = value; });
  await advance(3900);
  assert.equal(outcome, undefined, 'still inside the first deadline');
  assert.equal(synth.spoken.length, 1);
  await advance(4600);
  assert.equal(outcome?.ok, false);
  assert.equal(outcome.error.message, 'Speech timeout');
  assert.equal(synth.spoken.length, 2, 'one attempt and one retry');
});

test('deadline: a silently dropped utterance is reported after the short watchdog', async t => {
  const synth = makeSynth([VI_LOCAL], 'silent');
  const advance = mockTimers(t);
  const { speak } = await engine(t, { speechSynthesis: synth });
  let outcome;
  void settle(speak(FREE_VI, 'vi')).then(value => { outcome = value; });
  await advance(2700);
  assert.equal(outcome?.error?.message, 'Speech stalled');
  assert.equal(synth.spoken.length, 2);
});

test('deadline: a read that started but never reports its end resolves once and is not read again', async t => {
  const synth = makeSynth([VI_LOCAL], 'no-end');
  const advance = mockTimers(t);
  const { speak } = await engine(t, { speechSynthesis: synth });
  let outcome;
  void settle(speak(FREE_VI, 'vi')).then(value => { outcome = value; });
  const limit = 4000 + 150 * FREE_VI.length;
  await advance(limit - 200);
  assert.equal(outcome, undefined, 'a long sentence gets its time');
  await advance(400);
  assert.deepEqual(outcome, { ok: true });
  assert.equal(synth.spoken.length, 1);
  assert.ok(synth.cancels >= 1);
});

test('a failing device voice is tried twice, then the clip is used; without a clip the error is kept', async t => {
  const synth = makeSynth([VI_LOCAL], 'error');
  const audio = makeAudio();
  const net = makeFetch();
  const advance = mockTimers(t);
  const { speak } = await engine(t, { speechSynthesis: synth, AudioContext: audio.Context, fetch: net.fetch });
  let curated;
  void settle(speak(pairs[4].vi, 'vi')).then(value => { curated = value; });
  await advance(400);
  assert.deepEqual(curated, { ok: true });
  assert.equal(synth.spoken.length, 2);
  assert.deepEqual(audio.log.started, [{ offset: TABLE.vi[4][0], length: 1.5, rate: 1 }]);

  let free;
  void settle(speak(FREE_VI, 'vi')).then(value => { free = value; });
  await advance(400);
  assert.equal(free?.error?.message, 'synthesis-failed');
  assert.equal(synth.spoken.length, 4, 'attempt and retry only, no second pass');
});

test('an audio output that cannot start does not hang: the device voice reads instead', async t => {
  const synth = makeSynth([EN_LOCAL]);
  const audio = makeAudio({ resume: 'never' });
  const net = makeFetch();
  const advance = mockTimers(t);
  const { speak } = await engine(t, { speechSynthesis: synth, AudioContext: audio.Context, fetch: net.fetch });
  let outcome;
  void settle(speak(pairs[2].en, 'en')).then(value => { outcome = value; });
  await advance(2400);
  assert.equal(outcome, undefined);
  await advance(300);
  assert.deepEqual(outcome, { ok: true });
  assert.equal(net.calls.length, 0, 'no download for an output that is blocked');
  assert.equal(synth.spoken.length, 1);
  assert.equal(synth.spoken[0].voice, EN_LOCAL);
});

test('voicesReady waits once for a late voice list and resolves at once without speech synthesis', async t => {
  const bare = await engine(t);
  await bare.voicesReady();
  assert.equal(bare.hasLocalVoice('vi'), false);

  const synth = makeSynth([]);
  const advance = mockTimers(t);
  const late = await engine(t, { speechSynthesis: synth });
  let ready = false;
  const wait = late.voicesReady();
  void wait.then(() => { ready = true; });
  await advance(200);
  assert.equal(ready, false);
  synth.voices = [VI_LOCAL];
  await advance(200);
  assert.equal(ready, true);
  assert.equal(late.hasLocalVoice('vi'), true);
  assert.equal(late.voicesReady(), wait, 'one shared wait per page load');
});

function makeDocument() {
  const listeners = [];
  return {
    hidden: false, listeners,
    addEventListener(type, fn, capture) { listeners.push({ type, fn, capture }); },
    removeEventListener(type, fn, capture) {
      const at = listeners.findIndex(l => l.type === type && l.fn === fn && l.capture === capture);
      if (at >= 0) listeners.splice(at, 1);
    },
  };
}

const UNLOCK_OFF = { skip: 'the iPhone audio unlock is switched off until it has been tested on a real iPhone (public/engine.js)' };

test('audio unlock is installed on iPhone/iPad inside the app only, and never speaks', UNLOCK_OFF, async t => {
  const synth = makeSynth([VI_LOCAL]);
  const audio = makeAudio();
  const page = makeDocument();
  await engine(t, {
    speechSynthesis: synth, AudioContext: audio.Context, navigator: IPHONE, document: page, location: { pathname: '/app/' },
  });
  assert.deepEqual(page.listeners.map(l => [l.type, l.capture]), [['touchend', true], ['click', true]]);
  assert.equal(audio.log.contexts, 0, 'nothing is opened before a tap');
  page.listeners[0].fn();
  assert.equal(audio.log.contexts, 1);
  assert.equal(audio.log.resumes, 1, 'resume is called inside the tap');
  await flush();
  assert.equal(page.listeners.length, 0, 'removed once the output runs');
  assert.equal(synth.spoken.length, 0, 'no silent utterance');

  const landing = makeDocument();
  await engine(t, {
    speechSynthesis: synth, AudioContext: audio.Context, navigator: IPHONE, document: landing, location: { pathname: '/' },
  });
  assert.equal(landing.listeners.length, 0, 'not on the landing page');

  const desktop = makeDocument();
  await engine(t, {
    speechSynthesis: synth, AudioContext: audio.Context, document: desktop, location: { pathname: '/app/' },
    navigator: { userAgent: 'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36', platform: 'Linux armv81', maxTouchPoints: 5 },
  });
  assert.equal(desktop.listeners.length, 0, 'not on Android');
  assert.equal(audio.log.contexts, 1);
});

test('audio unlock keeps listening while the output stays blocked', UNLOCK_OFF, async t => {
  const audio = makeAudio({ resume: 'never' });
  const page = makeDocument();
  await engine(t, { AudioContext: audio.Context, navigator: IPHONE, document: page, location: { pathname: '/app/' } });
  page.listeners[0].fn();
  page.listeners[1].fn();
  await flush();
  assert.equal(audio.log.contexts, 1, 'one output, reused');
  assert.equal(audio.log.resumes, 2);
  assert.equal(page.listeners.length, 2);
});

// ---- Clips for the sentences of the Kí hiệu screen (sign-speech.json, sign-vi.mp3, sign-en.mp3)

test('a sentence of the sign screen plays its clip when the device has no voice for the language', async t => {
  const synth = makeSynth([EN_LOCAL]);
  const audio = makeAudio();
  const net = makeFetch();
  const { speak } = await engine(t, { speechSynthesis: synth, AudioContext: audio.Context, fetch: net.fetch });
  await speak(SIGN.text.vi[0], 'vi');
  assert.deepEqual(audio.log.started, [{ offset: SIGN.vi[0][0], length: SIGN.vi[0][1], rate: 1 }]);
  assert.deepEqual(audio.log.sizes, [SIGN_BYTES], 'played from the sign sound file');
  assert.equal(synth.spoken.length, 0, 'nothing is read with the English voice');
  assert.deepEqual(net.calls.map(file), ['sign-speech.json', 'sign-vi.mp3']);
  assert.ok(net.calls.every(url => !decodeURIComponent(url).includes('Bác')), 'no sentence in a URL');

  // Capitals and the closing mark do not matter; the slow reading uses the same clip.
  await speak('tôi bị sốt (đã 3 ngày)', 'vi', true);
  assert.deepEqual(audio.log.started[1], { offset: SIGN.vi[1][0], length: SIGN.vi[1][1], rate: 0.75 });
  assert.equal(net.calls.length, 2, 'table and sound are downloaded once');
  assert.equal(audio.log.decoded, 1);

  // The English card of the same screen: this device has an English voice, so it reads.
  await speak(SIGN.text.en[0], 'en');
  assert.equal(synth.spoken.length, 1);
  assert.equal(synth.spoken[0].voice, EN_LOCAL);
  assert.equal(net.calls.length, 2);

  // A sentence without a clip still reports the missing voice.
  await assert.rejects(speak(FREE_VI, 'vi'), { code: 'no-voice' });
  assert.equal(net.calls.length, 2, 'the table is not fetched again');
  assert.equal(audio.log.started.length, 2);
});

test('a device voice for the language reads a sign sentence first: nothing is downloaded', async t => {
  const synth = makeSynth([VI_LOCAL, EN_LOCAL]);
  const audio = makeAudio();
  const net = makeFetch();
  const { speak } = await engine(t, { speechSynthesis: synth, AudioContext: audio.Context, fetch: net.fetch });
  await speak(SIGN.text.vi[0], 'vi');
  await speak(SIGN.text.en[2], 'en');
  assert.deepEqual(synth.spoken.map(u => [u.text, u.voice]), [[SIGN.text.vi[0], VI_LOCAL], [SIGN.text.en[2], EN_LOCAL]]);
  assert.equal(net.calls.length, 0);
  assert.equal(audio.log.contexts, 0);
});

test('a device voice that fails is tried twice, then the sign clip plays', async t => {
  const synth = makeSynth([VI_LOCAL, EN_LOCAL], 'error');
  const audio = makeAudio();
  const net = makeFetch();
  const advance = mockTimers(t);
  const { speak } = await engine(t, { speechSynthesis: synth, AudioContext: audio.Context, fetch: net.fetch });
  let vi;
  void settle(speak(SIGN.text.vi[2], 'vi')).then(value => { vi = value; });
  await advance(400);
  assert.deepEqual(vi, { ok: true });
  assert.equal(synth.spoken.length, 2, 'attempt and retry only');
  assert.deepEqual(audio.log.started, [{ offset: SIGN.vi[2][0], length: SIGN.vi[2][1], rate: 1 }]);

  let en;
  void settle(speak(SIGN.text.en[2], 'en')).then(value => { en = value; });
  await advance(400);
  assert.deepEqual(en, { ok: true });
  assert.equal(synth.spoken.length, 4);
  assert.deepEqual(audio.log.started[1], { offset: SIGN.en[2][0], length: SIGN.en[2][1], rate: 1 });
  assert.deepEqual(net.calls.map(file), ['sign-speech.json', 'sign-vi.mp3', 'sign-en.mp3']);
});

test('no speech synthesis at all (in-app browser): a sign sentence still plays its clip', async t => {
  const audio = makeAudio();
  const net = makeFetch();
  const { speak } = await engine(t, { AudioContext: audio.Context, fetch: net.fetch });
  await speak(SIGN.text.en[1], 'en');
  assert.deepEqual(audio.log.started, [{ offset: SIGN.en[1][0], length: SIGN.en[1][1], rate: 1 }]);
  await assert.rejects(speak(FREE_EN, 'en'), { code: 'no-voice' });

  // Neither a voice nor an audio output: the missing voice is what the caller is told.
  const mute = await engine(t, { fetch: makeFetch().fetch });
  await assert.rejects(mute.speak(SIGN.text.en[1], 'en'), { code: 'no-voice' });
});

test('a browser that lists no voice: the sign clip plays after the short wait, free text still tries the language', async t => {
  const synth = makeSynth([]);
  const audio = makeAudio();
  const net = makeFetch();
  const advance = mockTimers(t);
  const { speak } = await engine(t, { speechSynthesis: synth, AudioContext: audio.Context, fetch: net.fetch });
  let signed;
  void settle(speak(SIGN.text.vi[0], 'vi')).then(value => { signed = value; });
  await advance(1400);
  assert.equal(signed, undefined, 'the voice list gets its 1.5 s');
  await advance(300);
  assert.deepEqual(signed, { ok: true });
  assert.equal(synth.spoken.length, 0, 'the clip is used, not an unknown default voice');
  assert.deepEqual(audio.log.started, [{ offset: SIGN.vi[0][0], length: SIGN.vi[0][1], rate: 1 }]);

  let free;
  void settle(speak(FREE_VI, 'vi')).then(value => { free = value; });
  await advance(1700);
  assert.deepEqual(free, { ok: true });
  assert.equal(synth.spoken.length, 1, 'one wait, one attempt');
  assert.equal(synth.spoken[0].lang, 'vi-VN');
  assert.equal(synth.spoken[0].voice, null);
});

test('sign clips missing or late: the missing voice is reported and the read does not hang', async t => {
  const synth = makeSynth([EN_LOCAL]);
  const audio = makeAudio();
  const missing = makeFetch({ sign: false });
  const first = await engine(t, { speechSynthesis: synth, AudioContext: audio.Context, fetch: missing.fetch });
  await assert.rejects(first.speak(SIGN.text.vi[0], 'vi'), { code: 'no-voice' });
  await assert.rejects(first.speak(SIGN.text.vi[0], 'vi'), { code: 'no-voice' });
  assert.deepEqual(missing.calls.map(file), ['sign-speech.json', 'sign-speech.json'], 'a failed table is asked for again');
  assert.equal(audio.log.started.length, 0);

  const stalled = makeFetch({ sign: 'never' });
  const advance = mockTimers(t);
  const second = await engine(t, { speechSynthesis: synth, AudioContext: audio.Context, fetch: stalled.fetch });
  let outcome;
  void settle(second.speak(SIGN.text.vi[0], 'vi')).then(value => { outcome = value; });
  await advance(4800);
  assert.equal(outcome, undefined, 'the table gets 5 s');
  await advance(400);
  assert.equal(outcome?.error?.code, 'no-voice');
  assert.equal(synth.spoken.length, 0);
});

test('cancel while the sign clip is on its way rejects with AbortError and keeps the download', async t => {
  let open;
  const gate = new Promise(resolve => { open = resolve; });
  const audio = makeAudio();
  const net = makeFetch({ gate });
  const { speak, cancelAudio } = await engine(t, { AudioContext: audio.Context, fetch: net.fetch });
  const first = settle(speak(SIGN.text.vi[0], 'vi'));
  await flush();
  assert.deepEqual(net.calls.map(file), ['sign-speech.json']);
  cancelAudio();
  assert.equal((await first).error.name, 'AbortError');

  const second = settle(speak(SIGN.text.vi[1], 'vi'));
  await flush();
  open();
  assert.deepEqual(await second, { ok: true });
  assert.deepEqual(net.calls.map(file), ['sign-speech.json', 'sign-vi.mp3'], 'the table request was shared');
  assert.deepEqual(audio.log.started, [{ offset: SIGN.vi[1][0], length: SIGN.vi[1][1], rate: 1 }]);
});

test('one decoded sound file at a time: curated and sign clips take turns', async t => {
  const audio = makeAudio();
  const net = makeFetch();
  const { speak } = await engine(t, { AudioContext: audio.Context, fetch: net.fetch });
  await speak(pairs[5].en, 'en');
  await speak(SIGN.text.en[0], 'en');
  await speak(pairs[6].en, 'en');
  assert.deepEqual(net.calls.map(file), ['speech.json', 'en.mp3', 'sign-speech.json', 'sign-en.mp3', 'en.mp3']);
  assert.deepEqual(audio.log.sizes, [CURATED_BYTES, SIGN_BYTES, CURATED_BYTES]);
  assert.deepEqual(audio.log.started.map(s => s.offset), [TABLE.en[5][0], SIGN.en[0][0], TABLE.en[6][0]]);
});

// ---- The pack that is published (public/assets), read through the real engine

const asset = name => readFileSync(new URL('../public/assets/' + name, import.meta.url));
const shipped = JSON.parse(asset('sign-speech.json').toString('utf8'));
const media = JSON.parse(readFileSync(new URL('../tools/media.json', import.meta.url), 'utf8'));

test('published sign pack: files match tools/media.json and every clip lies inside its sound file', () => {
  for (const name of ['sign-vi.mp3', 'sign-en.mp3', 'sign-speech.json']) {
    const bytes = asset(name);
    const pin = media['assets/' + name];
    assert.ok(pin, name + ' is listed in tools/media.json');
    assert.equal(bytes.length, pin.bytes, name);
    assert.equal(createHash('sha256').update(bytes).digest('hex'), pin.sha256, name);
  }
  assert.deepEqual(Object.keys(shipped).sort(), ['en', 'text', 'vi']);
  for (const lang of ['vi', 'en']) {
    const ranges = shipped[lang];
    const texts = shipped.text[lang];
    assert.ok(ranges.length >= 131, lang + ' covers at least the 131 signs');
    assert.equal(texts.length, ranges.length, lang);
    let end = 0;
    ranges.forEach(([start, length], n) => {
      assert.ok(Number.isFinite(start) && Number.isFinite(length), lang + ' ' + n);
      assert.ok(start > end, lang + ' clip ' + n + ' starts after the one before');
      // A clip is its speech plus 0.18 s of margin; one spelled letter can be as short as 0.13 s.
      assert.ok(length > 0.25 && length < 8, lang + ' clip ' + n + ' has a plausible length: ' + length);
      end = start + length;
    });
    // 64 kbit/s mono: 8000 bytes per second, plus a small header.
    const seconds = asset('sign-' + lang + '.mp3').length / 8000;
    assert.ok(end <= seconds + 0.05, lang + ' last clip ends inside the file');
    assert.ok(end >= seconds - 1, lang + ' table describes the whole file');
    for (const text of texts) {
      assert.equal(typeof text, 'string');
      assert.equal(text, text.normalize('NFC').trim(), 'stored as shown on the card: ' + text);
    }
  }
});

test('published sign pack: every sentence reaches its own clip through the engine', async t => {
  const audio = makeAudio();
  // No device voice and no curated pack: each sentence must be answered by the sign pack alone.
  const net = makeFetch({ sign: shipped, curated: false });
  const { speak } = await engine(t, { AudioContext: audio.Context, fetch: net.fetch });
  for (const lang of ['vi', 'en']) {
    for (const [n, text] of shipped.text[lang].entries()) {
      await speak(text, lang);
      const [offset, length] = shipped[lang][n];
      assert.deepEqual(audio.log.started.at(-1), { offset, length, rate: 1 }, lang + ' ' + text);
    }
  }
  assert.equal(audio.log.started.length, shipped.text.vi.length + shipped.text.en.length);
  assert.ok(net.calls.every(url => /\/assets\/[\w.-]+$/.test(url)), 'only whole files are requested');
});
