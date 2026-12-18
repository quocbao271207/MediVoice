import { pairs } from './phrases.js';
import { translateWithModel, mtState } from './mt/client.js';
export { prepareMT, subscribeMT, mtState } from './mt/client.js';
export { pairs };

const locale = { vi: 'vi-VN', en: 'en-US', zh: 'zh-CN', ko: 'ko-KR' };
const directions = { vi: 'en', en: 'vi', zh: 'vi', ko: 'vi' };
const models = { vi: 'vi-04', en: 'en-015' };
const nativeMic = new Set();
let micEngine;
let active;
let output;
let voicePack;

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
  for (const lang of ['en', 'ko', 'zh']) {
    for (const [from, to] of [['vi', lang], [lang, 'vi']]) {
      for (const entry of book) {
        if (!entry[from] || !entry[to]) continue;
        const id = from + ':' + to + ':' + key(entry[from]);
        // Ambiguous entries must not auto-select an arbitrary translation.
        if (dictionary.has(id) && dictionary.get(id) !== entry[to]) dictionary.set(id, null);
        else dictionary.set(id, entry[to]);
      }
    }
  }
}

export function getPairs(lang) {
  return lang === 'zh' || lang === 'ko' ? book : pairs;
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

function playClip(context, buffer, [offset, length], signal, slow) {
  return new Promise((resolve, reject) => {
    const audio = context.createBufferSource();
    audio.buffer = buffer;
    audio.playbackRate.value = slow ? 0.75 : 1;
    audio.connect(context.destination);
    const stop = () => { audio.stop(); reject(signal.reason); };
    signal.addEventListener('abort', stop, { once: true });
    audio.onended = () => {
      signal.removeEventListener('abort', stop);
      audio.disconnect();
      resolve();
    };
    audio.start(0, offset, length);
  });
}

function speakOnDevice(value, lang, signal, slow) {
  const synth = globalThis.speechSynthesis;
  const voice = synth?.getVoices().find(v => v.localService && v.lang.toLowerCase().split(/[-_]/)[0] === lang);
  if (!voice) throw new Error('No local voice');
  return new Promise((resolve, reject) => {
    const utterance = new SpeechSynthesisUtterance(value);
    utterance.voice = voice;
    utterance.lang = voice.lang;
    utterance.rate = slow ? 0.7 : 1;
    const stop = () => { synth.cancel(); reject(signal.reason); };
    signal.addEventListener('abort', stop, { once: true });
    utterance.onend = () => { signal.removeEventListener('abort', stop); resolve(); };
    utterance.onerror = () => { signal.removeEventListener('abort', stop); reject(new Error('Speech failed')); };
    synth.speak(utterance);
  });
}

export async function speak(value, lang, slow = false) {
  const signal = startAudio();
  const i = phrases[lang]?.get(key(value));
  if (lang === 'vi' && globalThis.speechSynthesis?.getVoices().some(
    v => v.localService && /^vi([-_]|$)/i.test(v.lang))) {
    try {
      return await speakOnDevice(value, lang, signal, slow);
    } catch {
      signal.throwIfAborted();
    }
  }
  if (i !== undefined && globalThis.AudioContext) {
    try {
      output ??= new AudioContext({ sampleRate: 22050 });
      await output.resume();
      signal.throwIfAborted();
      // Download a language, never put the selected phrase or its ID in a request.
      if (voicePack?.lang !== lang) {
        const [table, bytes] = await Promise.all([getAsset('speech.json', true), getAsset(lang + '.mp3')]);
        const buffer = await output.decodeAudioData(bytes);
        signal.throwIfAborted();
        voicePack = { lang, buffer, table: table[lang] };
      }
      return await playClip(output, voicePack.buffer, voicePack.table[i], signal, slow);
    } catch {
      signal.throwIfAborted();
      // If the sound pack failed to load, only a local OS voice is acceptable.
    }
  }
  return speakOnDevice(value, lang, signal, slow);
}

const recognition = globalThis.SpeechRecognition ?? globalThis.webkitSpeechRecognition;

export async function canListen(lang) {
  if (!globalThis.isSecureContext || !locale[lang]) return false;
  if (recognition?.available && 'processLocally' in recognition.prototype) {
    try {
      const result = await recognition.available({ langs: [locale[lang]], processLocally: true });
      if (result === 'available') nativeMic.add(lang);
      else nativeMic.delete(lang);
    } catch {
      nativeMic.delete(lang);
    }
  }
  return nativeMic.has(lang) || Boolean(models[lang] && globalThis.WebAssembly && globalThis.AudioWorkletNode &&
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

function listenNative(lang, signal) {
  return new Promise((resolve, reject) => {
    const recognizer = new recognition();
    recognizer.processLocally = true;
    if (recognizer.processLocally !== true) throw new Error('Local recognition required');
    recognizer.lang = locale[lang];
    recognizer.continuous = false;
    recognizer.interimResults = false;
    const finish = (text, error) => {
      clearTimeout(timer);
      signal.removeEventListener('abort', abort);
      recognizer.onresult = recognizer.onend = recognizer.onerror = null;
      recognizer.abort();
      if (text) resolve(text);
      else reject(error || new Error('No speech'));
    };
    const abort = () => finish('', signal.reason);
    const timer = setTimeout(() => finish(''), 8000);
    signal.addEventListener('abort', abort, { once: true });
    recognizer.onresult = event => finish(event.results[0][0].transcript.trim());
    recognizer.onerror = () => finish('');
    recognizer.onend = () => finish('');
    try { recognizer.start(); } catch (err) { finish('', err); }
  });
}

export async function listen(lang) {
  const signal = startAudio();
  if (nativeMic.has(lang)) return listenNative(lang, signal);
  if (!micEngine?.ready(lang)) throw new Error('Download the local pack first');
  return micEngine.capture(lang, signal);
}

if (typeof window !== 'undefined') {
  window.addEventListener('pagehide', cancelAudio);
  document.addEventListener('visibilitychange', () => { if (document.hidden) cancelAudio(); });
}
