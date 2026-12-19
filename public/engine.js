import { pairs } from './phrases.js';
import { translateWithModel, mtState } from './mt/client.js';
export { prepareMT, releaseMT, subscribeMT, mtState } from './mt/client.js';
export { pairs };

const locale = { vi: 'vi-VN', en: 'en-US' };
const directions = { vi: 'en', en: 'vi' };
const models = { vi: 'vi-04', en: 'en-015' };
const nativeMic = new Set();
let micEngine;
let active;
let output;
let voicePack;
let cachedPerm = 'unknown';

function initMicPerm() {
  try {
    navigator.permissions?.query?.({ name: 'microphone' })?.then(status => {
      if (!status) return;
      cachedPerm = status.state || 'unknown';
      status.onchange = () => { cachedPerm = status.state || 'unknown'; };
    }).catch(() => {});
  } catch {}
}
initMicPerm();

// Only accept the whole utterance. Keep accents, numbers, negations and signs.
function key(value) {
  return value.normalize('NFC').trim().toLowerCase().replace(/[’‘]/g, "'")
    .replace(/[.!?…。！？]+$/u, '').replace(/[,，\s]+/gu, ' ').trim();
}

const phrases = Object.fromEntries(['vi', 'en'].map(lang =>
  [lang, new Map(pairs.map((pair, i) => [key(pair[lang]), i]))]
));

let book = [];
const dictionary = new Map();

export function registerPhrasebook(entries) {
  book = entries;
  dictionary.clear();
  for (const [from, to] of [['vi', 'en'], ['en', 'vi']]) {
    for (const entry of book) {
      if (!entry[from] || !entry[to]) continue;
      const id = from + ':' + to + ':' + key(entry[from]);
      // Ambiguous entries must not auto-select an arbitrary translation.
      if (dictionary.has(id) && dictionary.get(id) !== entry[to]) dictionary.set(id, null);
      else dictionary.set(id, entry[to]);
    }
  }
}

export function getPairs() {
  return pairs;
}

export async function translate(value, from, target = directions[from]) {
  if (!Object.hasOwn(locale, from) || !Object.hasOwn(locale, target) || from === target ||
      typeof value !== 'string' || !value.trim() || value.length > 500) return null;
  const normalized = key(value);
  const index = phrases[from]?.get(normalized);
  if (index !== undefined && pairs[index][target]) return { text: pairs[index][target], mode: 'phrase' };
  const text = dictionary.get(from + ':' + target + ':' + normalized);
  if (text) return { text, mode: 'phrase' };
  const input = value.trim();
  if (mtState(from, target).status === 'idle') {
    const result = await browserTranslate(input, from, target);
    if (result) return result;
  }
  return translateWithModel(input, from, target);
}

// Only use a browser model that's installed. Otherwise the worker loads verified assets.
async function browserTranslate(value, from, target) {
  const api = globalThis.Translator;
  if (!api?.availability) return null;
  const options = { sourceLanguage: from, targetLanguage: target };
  let instance;
  let timer;
  try {
    // Some Chromium shells expose Translator but never answer; the bundled model takes over then.
    const state = await Promise.race([
      api.availability(options),
      new Promise(resolve => { timer = setTimeout(resolve, 2000); }),
    ]);
    if (state !== 'available') return null;
    instance = await api.create(options);
    const text = (await instance.translate(value.trim())).trim();
    return text ? { text, mode: 'device' } : null;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
    instance?.destroy?.();
  }
}

export function cancelAudio() {
  active?.abort();
  active = undefined;
}

function startAudio() {
  cancelAudio();
  active = new AbortController();
  return active.signal;
}

// AbortSignal.throwIfAborted and signal.reason are missing before Safari 15.4 / Chrome 100.
function abortError(signal) {
  return signal.reason ?? new DOMException('Aborted', 'AbortError');
}

function check(signal) {
  if (signal.aborted) throw abortError(signal);
}

// Settles as soon as the read is cancelled; the wrapped work keeps running in the background.
function untilAborted(promise, signal) {
  if (signal.aborted) return Promise.reject(abortError(signal));
  return new Promise((resolve, reject) => {
    const stop = () => reject(abortError(signal));
    signal.addEventListener('abort', stop, { once: true });
    promise.then(
      value => { signal.removeEventListener('abort', stop); resolve(value); },
      error => { signal.removeEventListener('abort', stop); reject(error); },
    );
  });
}

// Callers tell "this device has no voice for the language" apart from a failed attempt.
function noVoice() {
  return Object.assign(new Error('No local voice'), { code: 'no-voice' });
}

async function getAsset(path, json = false) {
  const response = await fetch(new URL('./assets/' + path, import.meta.url), { credentials: 'omit' });
  if (!response.ok) throw new Error('Voice files unavailable');
  return json ? response.json() : response.arrayBuffer();
}

function openOutput() {
  const AudioCtx = globalThis.AudioContext || globalThis.webkitAudioContext;
  if (!AudioCtx) return null;
  if (!output || output.state === 'closed') {
    try { output = new AudioCtx({ sampleRate: 22050 }); }
    catch { output = new AudioCtx(); }
  }
  return output;
}

const appleTouch = typeof navigator !== 'undefined' && (
  /iPhone|iPad|iPod/.test(navigator.userAgent || '') ||
  (navigator.platform === 'MacIntel' && (navigator.maxTouchPoints ?? 0) > 1));
// A context that cannot start (opened outside a tap on iPhone/iPad) must not leave the read
// pending. Elsewhere a tap has already unlocked audio, so a slow resume is the output device
// still starting (Bluetooth speaker): give it more time before falling back to the device voice.
const RESUME_DEADLINE_MS = appleTouch ? 800 : 2500;

async function resumeOutput(signal) {
  if (output.state === 'running') return;
  let resumed;
  // Called in the same turn as the tap that started the read.
  try { resumed = Promise.resolve(output.resume()).catch(() => {}); }
  catch { resumed = Promise.resolve(); }
  let timer;
  await Promise.race([resumed, new Promise(resolve => { timer = setTimeout(resolve, RESUME_DEADLINE_MS); })]);
  clearTimeout(timer);
  check(signal);
  if (output.state !== 'running') throw new Error('Audio blocked');
}

// Two sets of recorded clips, each one MP3 per language next to a table of clip ranges:
// the 120 curated sentences (speech.json, vi.mp3, en.mp3) and the sentences the Kí hiệu screen
// composes (sign-speech.json, sign-vi.mp3, sign-en.mp3; tools/build_sign_speech.py).
const SIGN_TABLE = 'sign-speech.json';
const tableLoads = new Map();
function loadTable(file) {
  let promise = tableLoads.get(file);
  if (!promise) {
    promise = getAsset(file, true);
    tableLoads.set(file, promise);
    promise.catch(() => { if (tableLoads.get(file) === promise) tableLoads.delete(file); });
  }
  return promise;
}

// One shared download and decode per sound file. A cancelled read returns at once, the download
// still finishes and is kept, so the next tap does not fetch 1-2 MB again. Only the last file
// used stays decoded, so the two sets never fill the memory of a phone together.
let packLoad;
function loadPack(name, lang, context) {
  if (packLoad?.name === name) return packLoad.promise;
  // Download a language, never put the selected phrase or its ID in a request.
  const promise = Promise.all([loadTable(name === lang ? 'speech.json' : SIGN_TABLE), getAsset(name + '.mp3')])
    .then(async ([table, bytes]) => ({ name, buffer: await context.decodeAudioData(bytes), table: table[lang] }));
  const entry = { name, promise };
  packLoad = entry;
  promise.then(
    pack => { if (packLoad === entry) { voicePack = pack; packLoad = undefined; } },
    () => { if (packLoad === entry) packLoad = undefined; },
  );
  return promise;
}

async function playRecorded(name, lang, index, signal, slow) {
  if (!openOutput()) throw new Error('No audio output');
  await resumeOutput(signal);
  let pack = voicePack;
  if (pack?.name !== name) pack = await untilAborted(loadPack(name, lang, output), signal);
  await resumeOutput(signal);
  const range = pack.table?.[index];
  if (!Array.isArray(range)) throw new Error('Voice files unavailable');
  return playClip(output, pack.buffer, range, signal, slow);
}

// The sign table lists its sentences as the screen shows them. Resolves to the clip number of
// the sentence, or undefined. The request is for the whole table, never for one sentence.
// The table is small: when it does not arrive in time the caller reports the missing voice
// instead of leaving the button busy (the table still finishes loading for the next tap).
const SIGN_TABLE_DEADLINE_MS = 5000;
let signIndex;
function signClip(spoken, lang) {
  if (!Object.hasOwn(locale, lang)) return Promise.resolve(undefined);
  if (!signIndex) {
    const pending = loadTable(SIGN_TABLE).then(table => Object.fromEntries(Object.keys(locale).map(code =>
      [code, new Map((table.text?.[code] ?? []).map((text, n) => [key(text), n]))])));
    signIndex = pending;
    pending.catch(() => { if (signIndex === pending) signIndex = undefined; });
  }
  const found = signIndex.then(index => index[lang].get(spoken));
  let timer;
  const late = new Promise(resolve => { timer = setTimeout(resolve, SIGN_TABLE_DEADLINE_MS); });
  const stop = () => clearTimeout(timer);
  found.then(stop, stop);
  return Promise.race([found, late]);
}

// iPhone and iPad only start sound from a tap, and the clip path can reach the audio output long
// after it (voice wait, failed device voice, download). Open the output on the first tap there.
// Other devices keep their activation, so nothing is installed for desktop or Android. No silent
// utterance is spoken here: cancelling it right before a real read can drop the real one.
function armAudioUnlock() {
  if (!appleTouch || typeof document === 'undefined') return;
  // The app only: the landing page plays its own demo film.
  if (!/^\/app(\/|$)/.test(globalThis.location?.pathname || '')) return;
  const events = ['touchend', 'click'];
  const remove = () => events.forEach(type => document.removeEventListener(type, unlock, true));
  function unlock() {
    try {
      const context = openOutput();
      if (!context || context.state === 'running') { remove(); return; }
      Promise.resolve(context.resume()).then(() => { if (context.state === 'running') remove(); }, () => {});
    } catch {}
  }
  events.forEach(type => document.addEventListener(type, unlock, true));
}
// Not switched on yet: this has never run on a real iPhone or iPad, and its effect on the
// microphone, on music from another app and on the silent switch is unknown. Until someone has
// tested it there, iPhones keep the behaviour of the previous release (the device voice reads;
// a recorded clip may not start after a failed voice). To switch it on: call armAudioUnlock()
// here and remove the `skip` of the two "audio unlock" tests in tests/speak.test.mjs.

let cachedVoices = [];
let activeUtterance = null;

function refreshVoices() {
  const list = globalThis.speechSynthesis?.getVoices?.();
  if (list?.length) cachedVoices = list;
  return cachedVoices;
}
if (globalThis.speechSynthesis) {
  refreshVoices();
  globalThis.speechSynthesis.addEventListener?.('voiceschanged', refreshVoices);
}

function playClip(context, buffer, [offset, length], signal, slow) {
  return new Promise((resolve, reject) => {
    const audio = context.createBufferSource();
    const rate = slow ? 0.75 : 1;
    audio.buffer = buffer;
    audio.playbackRate.value = rate;
    audio.connect(context.destination);
    let limit = null;
    const release = () => {
      clearTimeout(limit);
      signal.removeEventListener('abort', stop);
      audio.onended = null;
      try { audio.disconnect(); } catch {}
    };
    const stop = () => { release(); try { audio.stop(); } catch {} reject(abortError(signal)); };
    signal.addEventListener('abort', stop, { once: true });
    audio.onended = () => { release(); resolve(); };
    // The clip length is known: an output that was suspended mid-clip must not hold the button.
    limit = setTimeout(() => { release(); try { audio.stop(); } catch {} resolve(); }, (length / rate + 3) * 1000);
    try {
      audio.start(0, offset, length);
    } catch (error) {
      release();
      reject(error);
    }
  });
}

function waitForVoices(synth, signal, timeoutMs = 1500) {
  const existing = refreshVoices();
  if (existing.length) return Promise.resolve(existing);
  return new Promise((resolve, reject) => {
    let settled = false;
    const finish = (list) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      clearInterval(poll);
      synth.removeEventListener?.('voiceschanged', onVoices);
      signal.removeEventListener('abort', onAbort);
      resolve(list);
    };
    const onVoices = () => {
      const list = refreshVoices();
      if (list.length) finish(list);
    };
    const onAbort = () => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      clearInterval(poll);
      synth.removeEventListener?.('voiceschanged', onVoices);
      reject(abortError(signal));
    };
    const timer = setTimeout(() => finish(refreshVoices()), timeoutMs);
    const poll = setInterval(onVoices, 80);
    synth.addEventListener?.('voiceschanged', onVoices);
    signal.addEventListener('abort', onAbort, { once: true });
    onVoices();
  });
}

// Some browsers fill the voice list a moment after the page opens. One wait per page load
// (1.5 s at most), so screens that ask "can this device read aloud?" do not answer too early.
let voicesWait;
export function voicesReady() {
  voicesWait ??= (async () => {
    const synth = globalThis.speechSynthesis;
    if (!synth || refreshVoices().length) return;
    await waitForVoices(synth, new AbortController().signal).catch(() => {});
  })();
  return voicesWait;
}

function pickVoice(voices, lang) {
  const base = lang.toLowerCase();
  const exact = (locale[lang] || '').toLowerCase();
  const matchBase = v => v.lang?.toLowerCase().split(/[-_]/)[0] === base;
  const matchExact = v => v.lang?.toLowerCase().replace('_', '-') === exact;
  return (
    voices.find(v => v.localService && matchExact(v)) ||
    voices.find(v => v.localService && matchBase(v)) ||
    voices.find(matchExact) ||
    voices.find(matchBase) ||
    null
  );
}

const START_DEADLINE_MS = 4000;

function runUtterance(synth, value, lang, voice, signal, slow) {
  return new Promise((resolve, reject) => {
    if (signal.aborted) { reject(abortError(signal)); return; }
    if (synth.speaking || synth.pending) {
      try { synth.cancel(); } catch {}
    }
    if (synth.paused) {
      try { synth.resume(); } catch {}
    }
    const utterance = new SpeechSynthesisUtterance(value);
    activeUtterance = utterance;
    if (voice) {
      utterance.voice = voice;
      utterance.lang = voice.lang;
    } else {
      utterance.lang = locale[lang] || lang;
    }
    utterance.rate = slow ? 0.7 : 1;
    let done = false;
    let started = false;
    let watchdog = null;
    let deadline = null;
    const cleanup = () => {
      clearTimeout(watchdog);
      clearTimeout(deadline);
      signal.removeEventListener('abort', stop);
      if (activeUtterance === utterance) activeUtterance = null;
    };
    const stop = () => {
      if (done) return;
      done = true;
      cleanup();
      try { synth.cancel(); } catch {}
      reject(abortError(signal));
    };
    signal.addEventListener('abort', stop, { once: true });
    utterance.onstart = () => {
      if (done || started) return;
      started = true;
      clearTimeout(watchdog);
      clearTimeout(deadline);
      // A platform that never reports the end must not keep the button busy forever. The
      // sentence was audible, so stop and resolve: a rejection would make the caller read it again.
      deadline = setTimeout(() => {
        if (done) return;
        done = true;
        cleanup();
        try { synth.cancel(); } catch {}
        resolve();
      }, (START_DEADLINE_MS + 150 * value.length) * (slow ? 1.5 : 1));
    };
    utterance.onend = () => {
      if (done) return;
      done = true;
      cleanup();
      resolve();
    };
    utterance.onerror = (ev) => {
      if (done) return;
      done = true;
      cleanup();
      reject(new Error(ev?.error || 'Speech failed'));
    };
    // Detect silent browser drop (e.g. immediately after releasing microphone audio session).
    watchdog = setTimeout(() => {
      if (!done && !started && !synth.speaking) {
        done = true;
        cleanup();
        try { synth.cancel(); } catch {}
        reject(new Error('Speech stalled'));
      }
    }, 1200);
    // Nothing started at all, even though the platform claims to be speaking.
    deadline = setTimeout(() => {
      if (done || started) return;
      done = true;
      cleanup();
      try { synth.cancel(); } catch {}
      reject(new Error('Speech timeout'));
    }, START_DEADLINE_MS);
    try {
      synth.speak(utterance);
    } catch (error) {
      if (done) return;
      done = true;
      cleanup();
      reject(error ?? new Error('Speech failed'));
    }
  });
}

// mode 'listed': read only with a voice the browser lists for the language.
// mode 'unlisted': the browser listed no voice at all (already waited for); try the language alone.
async function speakOnDevice(value, lang, signal, slow, mode) {
  const synth = globalThis.speechSynthesis;
  if (!synth || typeof globalThis.SpeechSynthesisUtterance !== 'function') {
    throw noVoice();
  }
  let voices = refreshVoices();
  if (!voices.length && mode !== 'unlisted') {
    voices = await waitForVoices(synth, signal);
    check(signal);
  }
  let voice = pickVoice(voices, lang);
  // A list that has voices but none for this language would read with a wrong-language voice
  // or stay silent without any error. An empty list (not reported yet) still tries the language.
  if (!voice && (voices.length || !locale[lang])) throw noVoice();
  if (!voice && mode === 'listed') throw Object.assign(noVoice(), { unlisted: true });
  try {
    return await runUtterance(synth, value, lang, voice, signal, slow);
  } catch {
    check(signal);
    await new Promise((resolve, reject) => {
      const timer = setTimeout(resolve, 160);
      signal.addEventListener('abort', () => { clearTimeout(timer); reject(abortError(signal)); }, { once: true });
    });
    check(signal);
    voices = refreshVoices();
    voice = pickVoice(voices, lang) || voice;
    return await runUtterance(synth, value, lang, voice, signal, slow);
  }
}

export async function speak(value, lang, slow = false) {
  const signal = startAudio();
  const spoken = key(value);
  const i = phrases[lang]?.get(spoken);
  let deviceError;
  if (lang === 'vi' && refreshVoices().some(
    v => v.localService && /^vi([-_]|$)/i.test(v.lang))) {
    try {
      return await speakOnDevice(value, lang, signal, slow);
    } catch (error) {
      check(signal);
      deviceError = error ?? new Error('Speech failed');
    }
  }
  if (i !== undefined) {
    try {
      return await playRecorded(lang, lang, i, signal, slow);
    } catch {
      check(signal);
      // If the sound pack failed to load, only a local OS voice is acceptable.
    }
  }
  // A voice the device lists for the language reads first: it starts sooner than a download.
  // It is tried (and retried) once only, so a sentence is never read twice.
  if (!deviceError) {
    try {
      return await speakOnDevice(value, lang, signal, slow, 'listed');
    } catch (error) {
      check(signal);
      deviceError = error ?? new Error('Speech failed');
    }
  }
  // No voice for the language, or the voice failed: a sentence of the sign screen has its clip.
  try {
    const clip = await untilAborted(signClip(spoken, lang), signal);
    if (clip !== undefined) return await playRecorded('sign-' + lang, lang, clip, signal, slow);
  } catch {
    check(signal);
  }
  // No clip either. A browser that lists no voice at all may still read with the language alone.
  if (deviceError.unlisted) return speakOnDevice(value, lang, signal, slow, 'unlisted');
  throw deviceError;
}

const recognition = globalThis.SpeechRecognition ?? globalThis.webkitSpeechRecognition;

export function hasLocalVoice(lang) {
  const base = (lang || '').toLowerCase();
  const exact = (locale[base] || '').toLowerCase();
  if (!exact) return false;
  return refreshVoices().some(v => {
    const vl = (v.lang || '').toLowerCase().replace('_', '-');
    return vl === exact || vl.split('-')[0] === base;
  });
}

export function getSpeechSource(lang) {
  if (!globalThis.isSecureContext || !locale[lang]) return 'none';
  if (recognition) return 'browser';
  if (models[lang] && globalThis.WebAssembly && globalThis.AudioWorkletNode &&
    globalThis.Worker && globalThis.AudioContext && navigator.mediaDevices?.getUserMedia) {
    return 'vosk';
  }
  return 'none';
}

export async function canListen(lang) {
  if (!globalThis.isSecureContext || !locale[lang]) return false;
  if (recognition) {
    nativeMic.add(lang);
    return true;
  }
  nativeMic.delete(lang);
  return Boolean(models[lang] && globalThis.WebAssembly && globalThis.AudioWorkletNode &&
    globalThis.Worker && globalThis.AudioContext && navigator.mediaDevices?.getUserMedia);
}

export function micPackSize(lang) {
  if (!models[lang] || nativeMic.has(lang) || micEngine?.ready(lang)) return 0;
  return lang === 'vi' ? 38 : 46;
}

export async function prepareMic(lang) {
  if (nativeMic.has(lang)) return;
  if (!models[lang]) throw new Error('Unsupported language');
  micEngine ??= await import('./local-mic.js');
  await micEngine.prepare(lang, new URL('./asr/' + models[lang] + '.tar.gz', import.meta.url).href);
}

// Merge speech chunks safely without Android Chrome's cumulative duplication bug,
// while preserving legitimately repeated words ("đau đau", "no no").
function appendSpeechChunk(acc, piece) {
  const clean = (piece || '').trim();
  if (!clean) return acc;
  if (!acc) return clean;
  const a = acc.toLowerCase();
  const b = clean.toLowerCase();
  if (b === a) return acc;
  if (b.startsWith(a)) return clean;
  return acc + ' ' + clean;
}

function listenNative(lang, signal, onStart, knownGranted = false, onInterim) {
  return new Promise((resolve, reject) => {
    const recognizer = new recognition();
    // Always use the browser's full-accuracy SpeechRecognition (Google/Apple); do not force weak local packs.
    recognizer.lang = locale[lang];
    recognizer.continuous = false;
    recognizer.interimResults = true;
    recognizer.maxAlternatives = 1;

    let settled = false;
    let started = false;
    let bestFinal = '';
    let bestTranscript = '';
    let startFallbackTimer = null;
    let captureTimer = null;
    let finalSettleTimer = null;
    let stopFlushTimer = null;
    // Safety timeout if the browser permission dialog is ignored.
    let permTimer = setTimeout(() => {
      if (!started) {
        const err = new Error('not-allowed');
        err.code = 'not-allowed';
        finish('', err);
      }
    }, 30000);

    const markStarted = () => {
      if (started || settled) return;
      started = true;
      clearTimeout(permTimer);
      clearTimeout(startFallbackTimer);
      try { onStart?.(); } catch {}
      captureTimer = setTimeout(() => {
        try { recognizer.stop(); } catch {}
        stopFlushTimer = setTimeout(() => finish(bestFinal || bestTranscript), 800);
      }, 8000);
    };

    const finish = (text, error) => {
      if (settled) return;
      settled = true;
      clearTimeout(permTimer);
      clearTimeout(startFallbackTimer);
      clearTimeout(captureTimer);
      clearTimeout(finalSettleTimer);
      clearTimeout(stopFlushTimer);
      signal.removeEventListener('abort', abort);
      recognizer.onstart = recognizer.onaudiostart = recognizer.onsoundstart =
        recognizer.onspeechstart = recognizer.onresult = recognizer.onerror = recognizer.onend = null;
      const clean = (text || '').trim();
      try {
        if (clean) recognizer.stop();
        else recognizer.abort();
      } catch {}
      if (clean) resolve(clean);
      else reject(error || new Error('No speech'));
    };

    const abort = () => finish('', abortError(signal));
    signal.addEventListener('abort', abort, { once: true });

    // Only start the mic UI & 8s timer once audio capture actually starts (after permission is granted).
    recognizer.onaudiostart = markStarted;
    recognizer.onsoundstart = markStarted;
    recognizer.onspeechstart = markStarted;
    recognizer.onstart = () => {
      if (knownGranted) markStarted();
      else startFallbackTimer = setTimeout(markStarted, 250);
    };

    recognizer.onresult = event => {
      markStarted();
      let finalText = '';
      let interimText = '';
      for (let i = 0; i < event.results.length; i++) {
        const res = event.results[i];
        const alt = res[0];
        const part = alt?.transcript || '';
        // Android Chrome sometimes emits interim chunks with isFinal=true and confidence=0.
        const trulyFinal = res.isFinal && (alt?.confidence === undefined || alt.confidence > 0);
        if (trulyFinal) finalText = appendSpeechChunk(finalText, part);
        else interimText = appendSpeechChunk(interimText, part);
      }
      bestFinal = finalText;
      bestTranscript = appendSpeechChunk(finalText, interimText);
      if (bestTranscript) {
        try { onInterim?.(bestTranscript); } catch {}
      }
      // Let onend deliver the complete utterance cleanly; only use a short settle fallback if onend lags.
      clearTimeout(finalSettleTimer);
      if (bestFinal && !interimText) {
        finalSettleTimer = setTimeout(() => finish(bestFinal), 450);
      }
    };

    recognizer.onerror = event => {
      const code = event?.error || '';
      if ((bestFinal || bestTranscript) && (code === 'no-speech' || code === 'aborted')) {
        finish(bestFinal || bestTranscript);
        return;
      }
      const err = new Error(code || 'Speech error');
      err.code = code;
      finish('', err);
    };

    recognizer.onend = () => {
      const result = bestFinal || bestTranscript;
      if (!started && !result) {
        const err = new Error('not-allowed');
        err.code = knownGranted ? 'no-speech' : 'not-allowed';
        finish('', err);
        return;
      }
      finish(result);
    };

    try { recognizer.start(); } catch (err) { finish('', err); }
  });
}

export async function listen(lang, onStart, onInterim, onFallback) {
  const signal = startAudio();
  // Use cached permission state synchronously so iOS Safari preserves the tap gesture for recognizer.start().
  const perm = cachedPerm;
  if (perm === 'denied') {
    const err = new Error('not-allowed');
    err.code = 'not-allowed';
    throw err;
  }
  if (nativeMic.has(lang)) {
    try {
      return await listenNative(lang, signal, onStart, perm === 'granted', onInterim);
    } catch (err) {
      check(signal);
      if (err?.code === 'not-allowed' || err?.code === 'audio-capture') throw err;
      // Fall back to offline Vosk if browser speech service is unavailable (e.g. embedded Chromium/Brave/offline).
      if ((err?.code === 'network' || err?.code === 'service-not-allowed') && models[lang]) {
        try { onFallback?.(err.code); } catch {}
        micEngine ??= await import('./local-mic.js');
        if (!micEngine.ready(lang)) {
          await micEngine.prepare(lang, new URL('./asr/' + models[lang] + '.tar.gz', import.meta.url).href);
        }
        check(signal);
        return micEngine.capture(lang, signal, onStart);
      }
      throw err;
    }
  }
  try { onFallback?.('unsupported'); } catch {}
  if (!micEngine?.ready(lang)) throw new Error('Download the local pack first');
  return micEngine.capture(lang, signal, onStart);
}

if (typeof window !== 'undefined') {
  window.addEventListener('pagehide', cancelAudio);
  document.addEventListener('visibilitychange', () => { if (document.hidden) cancelAudio(); });
}
