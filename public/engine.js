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
  try {
    if (await api.availability(options) !== 'available') return null;
    instance = await api.create(options);
    const text = (await instance.translate(value.trim())).trim();
    return text ? { text, mode: 'device' } : null;
  } catch {
    return null;
  } finally {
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

async function getAsset(path, json = false) {
  const response = await fetch(new URL('./assets/' + path, import.meta.url), { credentials: 'omit' });
  if (!response.ok) throw new Error('Voice files unavailable');
  return json ? response.json() : response.arrayBuffer();
}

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
    audio.buffer = buffer;
    audio.playbackRate.value = slow ? 0.75 : 1;
    audio.connect(context.destination);
    const stop = () => { try { audio.stop(); } catch {} reject(signal.reason); };
    signal.addEventListener('abort', stop, { once: true });
    audio.onended = () => {
      signal.removeEventListener('abort', stop);
      audio.disconnect();
      resolve();
    };
    audio.start(0, offset, length);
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
      reject(signal.reason);
    };
    const timer = setTimeout(() => finish(refreshVoices()), timeoutMs);
    const poll = setInterval(onVoices, 80);
    synth.addEventListener?.('voiceschanged', onVoices);
    signal.addEventListener('abort', onAbort, { once: true });
    onVoices();
  });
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

function runUtterance(synth, value, lang, voice, signal, slow) {
  return new Promise((resolve, reject) => {
    if (signal.aborted) { reject(signal.reason); return; }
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
    const cleanup = () => {
      clearTimeout(watchdog);
      signal.removeEventListener('abort', stop);
      if (activeUtterance === utterance) activeUtterance = null;
    };
    const stop = () => {
      if (done) return;
      done = true;
      cleanup();
      try { synth.cancel(); } catch {}
      reject(signal.reason);
    };
    signal.addEventListener('abort', stop, { once: true });
    utterance.onstart = () => {
      started = true;
      clearTimeout(watchdog);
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
    synth.speak(utterance);
  });
}

async function speakOnDevice(value, lang, signal, slow) {
  const synth = globalThis.speechSynthesis;
  if (!synth || typeof globalThis.SpeechSynthesisUtterance !== 'function') {
    throw new Error('No local voice');
  }
  let voices = refreshVoices();
  if (!voices.length) {
    voices = await waitForVoices(synth, signal);
    signal.throwIfAborted();
  }
  let voice = pickVoice(voices, lang);
  if (!voice && !locale[lang]) throw new Error('No local voice');
  try {
    return await runUtterance(synth, value, lang, voice, signal, slow);
  } catch {
    signal.throwIfAborted();
    await new Promise((resolve, reject) => {
      const timer = setTimeout(resolve, 160);
      signal.addEventListener('abort', () => { clearTimeout(timer); reject(signal.reason); }, { once: true });
    });
    signal.throwIfAborted();
    voices = refreshVoices();
    voice = pickVoice(voices, lang) || voice;
    return await runUtterance(synth, value, lang, voice, signal, slow);
  }
}

export async function speak(value, lang, slow = false) {
  const signal = startAudio();
  const i = phrases[lang]?.get(key(value));
  if (lang === 'vi' && refreshVoices().some(
    v => v.localService && /^vi([-_]|$)/i.test(v.lang))) {
    try {
      return await speakOnDevice(value, lang, signal, slow);
    } catch {
      signal.throwIfAborted();
    }
  }
  const AudioCtx = globalThis.AudioContext || globalThis.webkitAudioContext;
  if (i !== undefined && AudioCtx) {
    try {
      if (!output || output.state === 'closed') {
        try { output = new AudioCtx({ sampleRate: 22050 }); }
        catch { output = new AudioCtx(); }
      }
      if (output.state !== 'running') await output.resume();
      signal.throwIfAborted();
      // Download a language, never put the selected phrase or its ID in a request.
      if (voicePack?.lang !== lang) {
        const [table, bytes] = await Promise.all([getAsset('speech.json', true), getAsset(lang + '.mp3')]);
        const buffer = await output.decodeAudioData(bytes);
        signal.throwIfAborted();
        voicePack = { lang, buffer, table: table[lang] };
      }
      if (output.state !== 'running') await output.resume();
      signal.throwIfAborted();
      return await playClip(output, voicePack.buffer, voicePack.table[i], signal, slow);
    } catch {
      signal.throwIfAborted();
      // If the sound pack failed to load, only a local OS voice is acceptable.
    }
  }
  return speakOnDevice(value, lang, signal, slow);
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

    const abort = () => finish('', signal.reason);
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
      signal.throwIfAborted();
      if (err?.code === 'not-allowed' || err?.code === 'audio-capture') throw err;
      // Fall back to offline Vosk if browser speech service is unavailable (e.g. embedded Chromium/Brave/offline).
      if ((err?.code === 'network' || err?.code === 'service-not-allowed') && models[lang]) {
        try { onFallback?.(err.code); } catch {}
        micEngine ??= await import('./local-mic.js');
        if (!micEngine.ready(lang)) {
          await micEngine.prepare(lang, new URL('./asr/' + models[lang] + '.tar.gz', import.meta.url).href);
        }
        signal.throwIfAborted();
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
