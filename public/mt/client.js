import { packs, runtime } from './catalog.js';

const cacheName = 'medivoice-mt-v3-1';
const subscribers = new Set();
const stored = new Set();
const errors = new Map();
const supported = ['vi', 'en', 'zh', 'ko'];
const notify = () => subscribers.forEach(listener => listener());
const label = (vi, en) => globalThis.document?.documentElement.lang === 'en' ? en : vi;
let active;
let sequence = 0;
let generation = 0;

export function routeFor(from, to) {
  if (from === to || !supported.includes(from) || !supported.includes(to)) return [];
  const tag = lang => lang === 'zh' ? 'zh-Hans' : lang;
  const step = (src, dst) => ({ from: tag(src), to: tag(dst), files: packs[src + '-' + dst] });
  return from === 'en' || to === 'en' ? [step(from, to)] : [step(from, 'en'), step('en', to)];
}

async function findCached() {
  try {
    const cache = await globalThis.caches?.open(cacheName);
    if (!cache) return;
    for (const request of await cache.keys()) stored.add(new URL(request.url).pathname.split('/').pop());
    notify();
  } catch { /* Cache Storage may not be available in private windows. */ }
}
const cacheReady = findCached();

export function mtState(from, to) {
  const key = from + '-' + to;
  const route = routeFor(from, to);
  const missing = [runtime, ...route.flatMap(step => step.files)].filter(p => !stored.has(p.file));
  const sizeMB = Math.ceil(missing.reduce((n, p) => n + p.bytes, 0) / 1e6);
  const error = errors.get(key) || '';
  const progress = active?.key === key ? active.progress : 0;
  const status = error ? 'error' : active?.key === key ? active.status : sizeMB ? 'idle' : 'ready';
  return { status, progress: status === 'ready' ? 1 : progress, sizeMB, error };
}

export function subscribeMT(listener) {
  subscribers.add(listener);
  return () => { subscribers.delete(listener); };
}

// A single worker bounds RAM on phones. Changing direction releases the previous WASM heap.
function release() {
  if (!active) return;
  const old = active;
  active = undefined;
  clearTimeout(old.timer);
  old.worker.terminate();
  old.finish(false);
  for (const reply of old.pending.values()) reply(null);
  old.pending.clear();
  notify();
}
function reset() {
  generation++;
  errors.clear();
  release();
}
globalThis.addEventListener?.('booth-reset', reset);
globalThis.addEventListener?.('pagehide', reset);

function fail(key, reason) {
  errors.set(key, reason === 'integrity'
    ? label('Tệp tải về không khớp.', 'Model file verification failed.')
    : label('Kiểm tra mạng và bộ nhớ máy.', 'Check your network and available memory.'));
  release();
  notify();
}

export async function prepareMT(from, to) {
  const route = routeFor(from, to);
  if (!route.length || !globalThis.Worker || !globalThis.WebAssembly) return false;
  const key = from + '-' + to;
  const ticket = generation;
  await cacheReady;
  if (ticket !== generation || globalThis.document?.hidden) return false;
  if (active?.key === key) return active.ready;
  const { sizeMB } = mtState(from, to);
  if (sizeMB) {
    const direction = from.toUpperCase() + ' → ' + to.toUpperCase();
    const via = route.length === 2 ? label(' qua tiếng Anh', ' via English') : '';
    const ask = label('Tải AI dịch ', 'Download translation AI for ') + direction + via + ' (~' + sizeMB + ' MB)? ' +
      label('Câu của bạn được dịch ngay trên máy.', 'Your text stays on this device.');
    if (!globalThis.confirm?.(ask)) return false;
  }
  release();
  errors.delete(key);
  try {
    const worker = new Worker(new URL('./worker.js', import.meta.url));
    let finish;
    const ready = new Promise(resolve => { finish = resolve; });
    const session = { worker, ready, finish, key, status: 'loading', pending: new Map(), progress: 0 };
    active = session;
    const watch = () => {
      clearTimeout(session.timer);
      session.timer = setTimeout(() => { if (active === session) fail(key); }, 140000);
    };
    watch();
    worker.onerror = () => { if (active === session) fail(key); };
    worker.onmessage = ({ data }) => {
      if (active !== session) return;
      if (data.kind === 'translation') {
        session.pending.get(data.id)?.(data.result);
        session.pending.delete(data.id);
        return;
      }
      if (data.kind === 'failed') { fail(key, data.reason); return; }
      if (data.kind === 'stored') { stored.add(data.file); return; }
      if (data.kind === 'progress') {
        watch();
        session.progress = data.progress;
      } else if (data.kind === 'ready') {
        clearTimeout(session.timer);
        session.status = 'ready';
        finish(true);
      }
      notify();
    };
    worker.postMessage({ kind: 'load', route, runtime, cacheName });
    notify();
    return ready;
  } catch {
    fail(key);
    return false;
  }
}

export async function translateWithModel(text, from, to) {
  const ticket = generation;
  if (!await prepareMT(from, to) || ticket !== generation || active?.key !== from + '-' + to) return null;
  const session = active;
  return new Promise(resolve => {
    const id = ++sequence;
    const timer = setTimeout(() => { if (active === session) fail(session.key); }, 30000);
    session.pending.set(id, result => {
      clearTimeout(timer);
      resolve(result ? { text: result, mode: 'device' } : null);
    });
    session.worker.postMessage({ kind: 'translate', id, text });
  });
}
