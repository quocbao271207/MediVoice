import { execFileSync } from 'node:child_process';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';
import { pairs } from '../../public/phrases.js';
import { webMT, nativeMT, sign } from './probes.mjs';

const dir = import.meta.dirname;
const resultsDir = join(dir, '../../../tmp/android-live-qa');
mkdirSync(resultsDir, {recursive:true});
process.env.TEMP = process.env.TMP = resultsDir;
const web = 'https://medivoice-edge.vercel.app/app/?lang=vi';
const app = 'http://127.0.0.1:8765/';
const pkg = 'vn.medivoice.edge';
const originalHash = '620d8d2538e0793a192b07a29de83622c475a5a4936819c542c2988511b3d73a';
const signHash = 'f1937e62d518c1785496f80c1fae7100c0afc1fd6e1afb6a0e50ef0ceb5e3d3f';
const conversationHash = 'b7854ddeac51cac1046cefc3ca6e3f10e26b034ad1e5ad5cbabacc749e2bc749';
const cases = [
  { from: 'vi', to: 'en', sentences: [
    'Quầy số bảy còn mở không?',
    'Tôi để quên chiếc ô màu xanh ở phòng chờ.',
    'Hôm qua tôi đã đổi lịch khám từ thứ ba sang thứ sáu.',
    'Bạn có thể chỉ đường đến khu xét nghiệm ở tầng bốn không?',
    'Nếu xe buýt đến muộn, tôi sẽ gọi cho quầy tiếp nhận trước chín giờ.',
    'Sau khi nhận kết quả vào chiều mai, tôi có thể xin thêm một bản sao cho gia đình không?',
  ] },
  { from: 'en', to: 'vi', sentences: [
    'Is counter seven still open?',
    'I left my blue umbrella in the waiting room.',
    'Yesterday I moved my appointment from Tuesday to Friday.',
    'Can you show me how to reach the laboratory on the fourth floor?',
    'If the bus is late, I will call the reception desk before nine.',
    'After I get the results tomorrow afternoon, can I request an extra copy for my family?',
  ] },
];
const book = JSON.parse(readFileSync(join(dir, '../../app/learn/content/phrasebook.json'), 'utf8')).phrases;
const key = s => s.normalize('NFC').trim().toLowerCase().replace(/[’‘]/g, "'")
  .replace(/[.!?…。！？]+$/u, '').replace(/[,，\s]+/gu, ' ').trim();
for (const { from, sentences } of cases) {
  const known = new Set([...pairs, ...book].map(p => key(p[from] || '')));
  if (sentences.some(text => known.has(key(text)))) throw Error('phrase_hit');
}
console.log('Checked 12 prompts against', pairs.length, '+', book.length, 'entries.');

function adb(...args) {
  try {
    return execFileSync(process.env.MEDIVOICE_ADB || 'adb', args,
      { encoding: 'utf8', windowsHide: true, timeout: 30000, stdio: ['ignore', 'pipe', 'pipe'] }).trim();
  } catch { throw Error('adb_' + (args[0] === '-t' ? args[2] : args[0]) + '_failed'); }
}
function selectDevice() {
  const devices = adb('devices', '-l').split(/\r?\n/).slice(1).filter(Boolean);
  if (!devices.length) throw Error('no_device');
  if (devices.length !== 1) throw Error('ambiguous_devices');
  const id = devices[0].match(/^\S+\s+device\s+.*transport_id:(\d+)/)?.[1];
  if (!id) throw Error(/unauthorized/.test(devices[0]) ? 'unauthorized' : 'offline');
  const device = (...args) => adb('-t', id, ...args);
  const prop = name => device('shell', 'getprop', name);
  const model = prop('ro.product.model'), manufacturer = prop('ro.product.manufacturer');
  const hardware = prop('ro.hardware'), fingerprint = prop('ro.build.fingerprint');
  if (!model || !manufacturer || !hardware || !fingerprint || /^emulator-/.test(devices[0]) ||
      prop('ro.kernel.qemu') === '1' || prop('ro.boot.qemu') === '1' ||
      /generic|ranchu|goldfish|cuttlefish|vbox|genymotion|emulator|sdk_gphone|bluestacks|noxplayer|virtualbox/i
        .test([model, manufacturer, hardware, fingerprint].join(' '))) throw Error('not_verified_physical');
  return { device, info: { model, manufacturer, android: prop('ro.build.version.release') } };
}

// Connect only to an ADB-forwarded local socket. Never reuse an unrelated browser target.
async function forward(device, socket, fn) {
  const port = device('forward', 'tcp:0', 'localabstract:' + socket);
  if (!/^\d+$/.test(port)) throw Error('bad_forward');
  const local = async (path, method = 'GET') => {
    const r = await fetch('http://127.0.0.1:' + port + '/json/' + path,
      { method, redirect: 'error', signal: AbortSignal.timeout(3000) });
    if (!r.ok) throw Error('devtools_http');
    return r;
  };
  try { return await fn(local, port); }
  finally { device('forward', '--remove', 'tcp:' + port); }
}

async function connect(port, target, expected, fn) {
  const path = new URL(target.webSocketDebuggerUrl).pathname;
  if (!/^\/devtools\/page\/[\w-]+$/.test(path)) throw Error('bad_target');
  const ws = new WebSocket('ws://127.0.0.1:' + port + path);
  const pending = new Map();
  let seq = 0;
  const call = (method, params = {}, timeout = 10000) => new Promise((resolve, reject) => {
    const id = ++seq;
    const timer = setTimeout(() => { pending.delete(id); reject(Error('cdp_timeout')); }, timeout);
    pending.set(id, msg => {
      clearTimeout(timer);
      if (msg.error) reject(Error('cdp_failed'));
      else resolve(msg.result);
    });
    ws.send(JSON.stringify({ id, method, params }));
  });
  ws.onclose = () => { for (const done of pending.values()) done({ error: true }); pending.clear(); };
  ws.onmessage = ({ data }) => {
    const msg = JSON.parse(data);
    if (msg.method === 'Page.javascriptDialogOpening') {
      const p = msg.params;
      const accept = expected === web && p.type === 'confirm' && p.url.split('#')[0] === web &&
        /^Tải AI dịch (VI → EN|EN → VI) \(~\d+ MB\)\? Câu của bạn được dịch ngay trên máy\.$/.test(p.message);
      call('Page.handleJavaScriptDialog', { accept }).catch(() => {});
    }
    pending.get(msg.id)?.(msg);
    pending.delete(msg.id);
  };
  try {
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(Error('socket_timeout')), 6000);
      ws.onopen = () => { clearTimeout(timer); resolve(); };
      ws.onerror = () => { clearTimeout(timer); reject(Error('socket_error')); };
    });
    await call('Page.enable');
    const evaluate = async (probe, input = {}, timeout = 10000) => {
      const expression = 'location.href.split("#")[0] === ' + JSON.stringify(expected) +
        ' ? (' + probe.toString() + ')(' + JSON.stringify(input) + ') : null';
      const response = await call('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }, timeout);
      if (response.exceptionDetails || response.result.value == null) throw Error('page_probe_failed');
      return response.result.value;
    };
    return await fn(evaluate);
  } finally { ws.close(); }
}

async function findTarget(local, base, prior = new Set()) {
  for (let n = 0; n < 60; n++) {
    try {
      const targets = await (await local('list')).json();
      const matches = targets.filter(p => p.type === 'page' && !prior.has(p.id) && p.url.split('#')[0] === base);
      if (matches.length === 1 && matches[0].webSocketDebuggerUrl) return matches[0];
    } catch { /* The app may still be bringing up its socket. */ }
    await sleep(250);
  }
  throw Error('no_matching_debug_page');
}

async function runWeb(device, report) {
  const chrome = 'com.android.chrome';
  const open = () => device('shell', 'am', 'start', '-a', 'android.intent.action.VIEW', '-d', web, '-p', chrome);
  const running = device('shell', 'ps', '-A').split('\n').some(line => line.trim().endsWith(' ' + chrome));
  if (!running) open();
  await forward(device, 'chrome_devtools_remote', async (local, port) => {
    const prior = new Set();
    if (running) {
      for (const t of await (await local('list')).json()) if (t.url?.split('#')[0] === web) prior.add(t.id);
      open();
    }
    const target = await findTarget(local, web, prior);
    await connect(port, target, web, async evaluate => {
      for (let i = 0; i < 120; i++) {
        if (await evaluate(() => !document.hidden && document.readyState === 'complete' &&
          !!document.querySelector('#root > *') && (navigator.userAgentData?.platform === 'Android' ||
            /Android/.test(navigator.userAgent) || navigator.maxTouchPoints > 0))) break;
        if (i === 119) throw Error('web_not_visible');
        await sleep(250);
      }
      report.bundle = await evaluate(() => document.querySelector('script[type=module][src]')?.getAttribute('src') ?? '');
      report.mt = [];
      for (const entry of cases) {
        const row = await evaluate(webMT, entry, 360000).catch(() => ({ from: entry.from, to: entry.to,
          rows: [], error: 'mt_probe_failed' }));
        report.mt.push(row);
        console.log('Web', entry.from, row.error ?? 'ready', row.rows.length);
      }
      report.sign = await evaluate(sign, { native: false }, 420000);
    });
  });
}

async function runNative(device, report) {
  if (!device('shell', 'pm', 'list', 'packages', pkg).split(/\r?\n/).includes('package:' + pkg)) throw Error('apk_not_found');
  const path = device('shell', 'pm', 'path', pkg).match(/^package:(\/[a-zA-Z0-9_./=~+-]+\/base\.apk)$/m)?.[1];
  if (!path) throw Error('apk_not_found');
  const info = device('shell', 'dumpsys', 'package', pkg);
  if (!/versionName=2\.1\.1\s/.test(info) || !/versionCode=2\s/.test(info)) throw Error('different_version');
  report.sha256 = device('shell', 'sha256sum', path).split(/\s/)[0];
  if (![originalHash, signHash, conversationHash].includes(report.sha256)) throw Error('different_apk');
  if (!/android.permission.RECORD_AUDIO: granted=true/.test(info)) throw Error('would_prompt_for_mic');
  const pid = () => device('shell', 'ps', '-A').split('\n')
    .find(line => line.trim().endsWith(' ' + pkg))?.trim().split(/\s+/)[1];
  const running = pid();
  const launch = performance.now();
  device('shell', 'am', 'start', '-a', 'android.intent.action.MAIN', '-c', 'android.intent.category.LAUNCHER',
    '-f', '0x10200000', '-n', pkg + '/.MainActivity');
  let id = running;
  for (let n = 0; !id && n < 30; n++) { await sleep(250); id = pid(); }
  if (!/^\d+$/.test(id)) throw Error('no_app_process');
  await forward(device, 'webview_devtools_remote_' + id, async (local, port) => {
    const target = await findTarget(local, app);
    if (![app, app + '#/dich', app + '#dich'].includes(target.url)) throw Error('app_in_use');
    await connect(port, target, app, async evaluate => {
      const ready = await evaluate(async () => {
        for (let i = 0; i < 900; i++) {
          const s = await (await fetch('/api/state', { cache: 'no-store' })).json();
          if (document.hidden || s.models.hy_mt === 'ERROR') return false;
          if (s.models.hy_mt === 'READY' && document.querySelector('#root > *')) return true;
          await new Promise(resolve => setTimeout(resolve, 150));
        }
        return false;
      }, {}, 160000);
      if (!ready) throw Error('app_hidden_or_not_ready');
      report.launchToReadyUpperMs = running ? null : performance.now() - launch;
      report.mt = await evaluate(nativeMT, { cases }, 1200000);
      if (report.mt.error) return;
      report.sign = /android.permission.CAMERA: granted=true/.test(info)
        ? await evaluate(sign, { native: true }, 420000) : { error: 'camera_permission_missing' };
    });
  });
}

function summarize(item) {
  if (!item.rows?.length) return;
  const [first, ...rest] = item.rows.map(row => row.ms);
  item.firstMs = first;
  const sorted = rest.sort((a, b) => a - b);
  if (sorted.length === 5) item.warmMedianMs = sorted[2];
}

async function main() {
  const { device, info } = selectDevice();
  console.log(info);
  if (process.argv[2] !== '--run') return;
  const report = { started: new Date().toISOString(), info, web: {}, apk: {} };
  for (const [key, run] of [['web', runWeb], ['apk', runNative]]) {
    const section = report[key];
    try { await run(device, section); }
    catch (e) { section.error = /^[a-z_]+$/.test(e.message) ? e.message : 'connection_failed'; }
    const rows = key === 'web' ? section.mt : section.mt?.results;
    rows?.forEach(summarize);
    if (section.error || section.mt?.error || rows?.length !== 2 || rows.some(r => r.error || r.rows.length !== 6) ||
        section.sign?.rows?.length !== 2 || section.sign.rows.some(r => r.error || !r.trackEnded)) process.exitCode = 3;
    console.log(key, JSON.stringify(section));
  }
  report.finished = new Date().toISOString();
  const out = join(resultsDir, 'timings-' + Date.now() + '.json');
  writeFileSync(out, JSON.stringify(report, null, 2), { flag: 'wx' });
  console.log(out);
}
main().catch(e => { console.error(e.message); process.exitCode = 2; });
