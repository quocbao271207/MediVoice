import { cpSync, mkdirSync, readFileSync, writeFileSync, realpathSync, existsSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve, join } from 'node:path';
import { build } from 'vite';
import { createHash } from 'node:crypto';
import { prepareTranslation } from './prepare-translation.mjs';

const site = realpathSync(resolve(dirname(fileURLToPath(import.meta.url)), '..'));
const release = resolve(site, 'base-2.1.1');
const stage = join(site, '.stage');
const app = join(site, 'public/app');
const read = path => readFileSync(path, 'utf8').replace(/\r\n/g, '\n');
const save = (file, src) => writeFileSync(join(stage, file), src);
const json = path => JSON.parse(read(path));
if (json(join(release, 'package.json')).version !== '2.1.1') throw new Error('Expected MediVoice v2.1.1');
for (const dir of [stage, join(site, 'public'), app, join(site, 'public/hands')]) {
  if (existsSync(dir) && realpathSync(dir) !== dir) throw new Error('Unexpected symlink ' + dir);
}
mkdirSync(join(stage, 'public'), { recursive: true });
cpSync(join(release, 'src'), join(stage, 'src'), { recursive: true });
cpSync(join(site, 'app'), join(stage, 'src'), { recursive: true });
for (const file of ['vivi.svg', 'favicon.svg']) cpSync(join(release, 'public', file), join(stage, 'public', file));
const manifest = json(join(release, 'public/manifest.webmanifest'));
manifest.description = 'MediVoice Edge v2.1.1 · Bản web trải nghiệm tại quầy';
manifest.start_url = '/app/';
manifest.scope = '/app/';
manifest.icons[0].src = '/app/vivi.svg';
delete manifest.shortcuts;
save('public/manifest.webmanifest', JSON.stringify(manifest));
const ts = json(join(release, 'tsconfig.json'));
ts.compilerOptions.resolveJsonModule = true;
ts.include = ['src/main.tsx', 'src/vite-env.d.ts'];
save('tsconfig.json', JSON.stringify(ts, null, 2));
save('index.html', read(join(release, 'index.html'))
  .replace('<title>MediVoice Edge</title>', '<title>MediVoice Edge · v2.1.1 · Web</title>')
  .replace('<div id="root">', '<nav class="booth-return" translate="no"><a href="/">‹ Trang đầu</a><span>Bản thử · Không dùng khám bệnh</span><a href="/#demo">Demo 02:00</a></nav>\n    <div id="root">'));

// Keep the release sources intact. Fail fast if a release change invalidates a web adaptation.
function amend(file, ...changes) {
  let source = read(join(stage, 'src', file));
  for (const [before, after] of changes) {
    const updated = source.replace(before, after);
    if (updated === source) throw new Error('Missing pattern in ' + file + ' — ' + before);
    source = updated;
  }
  save(join('src', file), source);
}
amend('main.tsx', [/^/, 'import "./bootstrap";\n'], ['import "./styles/portrait.css";', 'import "./styles/portrait.css";\nimport "./booth.css";']);
amend('App.tsx', [/^/, "import { appleTouch } from \"./mobile\";\n"], ["    window.location.hash = `/${r}`;", "    if (appleTouch) window.location.replace(`#/${r}`);\n    else window.location.hash = `/${r}`;"]);
amend('sign/engine.ts', ['made = await make("GPU");', 'made = await make("GPU");\n        if (withPose && !made.pose) throw new Error("Pose GPU unavailable");']);
const signLabels = [
  ["Dịch ngôn ngữ kí hiệu","Sign language translation","手语翻译","수어 번역"],
  ["Kí trước camera để dịch thành chữ","Sign in front of the camera to translate into text","在摄像头前打手语，翻译为文字","카메라 앞에서 수어를 하면 글로 번역됩니다"],
  ["Chuyển sang camera sau","Switch to rear camera","切换到后置摄像头","후면 카메라로 전환"],
  ["Chuyển sang camera trước","Switch to front camera","切换到前置摄像头","전면 카메라로 전환"],
  ["Kí trước camera rồi bấm Dịch để xem kết quả.","Sign to the camera, then tap Translate.","对着摄像头打手语，然后点按翻译。","카메라 앞에서 수어를 하고 번역을 누르세요."],
  ["Xóa lịch sử","Clear history","清除历史记录","기록 지우기"],
  ["Máy chỉ mở được một camera.","Only one camera is available.","只有一个摄像头可用。","사용 가능한 카메라가 하나뿐입니다."],
  ["Không mở được camera đã chọn. Đang dùng camera có sẵn.","Using the available camera because the selected camera could not start.","所选摄像头无法打开，正在使用可用的摄像头。","선택한 카메라를 열 수 없어 사용 가능한 카메라를 사용합니다."],
];
amend('i18n-dict.ts', ['  // ---- Kí hiệu (sign language screen)', signLabels.map(row => '  ' + JSON.stringify(row) + ',').join('\n')]);
amend('clinical/Summary.tsx',
  ['bị cổng an toàn chặn.', 'chưa có bản dịch.'],
  ['blocked by safety gate.', 'translation unavailable.'],
  ['已被安全门拦截。', '暂无翻译。'],
  ['안전 게이트에서 차단됨.', '번역이 없습니다.'],
  ['Họ tên (không bắt buộc)', 'Tên giả định (không bắt buộc)'],
  ['Name (optional)', 'Sample name (optional)'],
  ['Bản dịch máy — cần nhân viên y tế xác nhận', 'Phiếu thử nghiệm · Không dùng trong khám chữa bệnh'],
  ['Machine translation — to be confirmed by a health worker', 'Demo only · Not for clinical use'],
  ['机器翻译 — 需由医护人员确认', '仅供演示 · 不用于诊疗'],
  ['기계 번역 — 의료진 확인 필요', '시연용 · 진료에 사용 금지']);
amend('ui.tsx',
  ['s?.platform === "android"', 's?.platform === "web" || s?.platform === "android"'],
  ['Bản máy tính bảng chưa kiểm tra số · liều: đối chiếu số với câu gốc.', 'Bản thử · Hãy đối chiếu bản dịch với câu gốc.'],
  ['Đạt kiểm tra số · liều · đơn vị · phủ định', 'Hãy đối chiếu bản dịch với câu gốc.']);
amend('screens/Settings.tsx',
  ['Chưa có trên máy', 'Chưa có mô hình. Chọn tệp trong mục Kí hiệu.'],
  ['loaded.includes(selected) ? "Đã nạp" : "Có trên máy"', 'loaded.includes(selected) ? "Đã nạp" : "Sẵn sàng tải"'],
  ['Hết câu → có tiếng', 'Bắt đầu → có bản dịch'],
  ['Dịch + kiểm tra', 'Dịch'],
  ['Chỉ độ dài câu, thời gian và mã an toàn; không ghi nội dung bệnh nhân.', 'Chỉ hiện thời gian và độ dài câu trong phiên này.'],
  ['checked={snap.auto_play}', 'disabled checked={snap.auto_play}'],
  ['Tự đọc sau kiểm tra an toàn', 'Tự đọc bản dịch (chỉ có trên bản cài)'],
  ['aria-checked={snap.voice === id}', 'disabled aria-checked={snap.voice === id}'],
  ['Cổng an toàn: {sys.settings.safety_gate === "block" ? "chặn câu sai số, liều, phủ định" : "cảnh báo vàng"}',
    'Bản thử chưa kiểm tra số, liều và phủ định. Hãy đối chiếu trước khi bấm phát.']);
await prepareTranslation(site);
// Copy only the release inference assets. Never publish videos, training data or visitor templates.
const signs = join(site, 'public/api/sign/assets');
for (const folder of ['wasm', 'ort', 'model']) mkdirSync(join(signs, folder), { recursive: true });
for (const file of ['hand_landmarker.task', 'pose_landmarker_lite.task', 'wasm/vision_wasm_internal.js', 'wasm/vision_wasm_internal.wasm']) {
  cpSync(join(site, '../../models/mediapipe', file), join(signs, file));
}
for (const file of ['ort-wasm-simd-threaded.mjs', 'ort-wasm-simd-threaded.wasm']) {
  cpSync(join(site, '../../models/ort', file), join(signs, 'ort', file));
}
for (const [pack, count, hash] of [
  ['vsl_basic', 131, 'b3a8b37314dd3770ae25ae673db288177a8ee71c33d457cd96396ac7a40337e5'],
  ['asl_basic', 157, '4f1b0f474d0019895bd10a42053e353370a5f58e8de5600d333b57303d702572'],
]) {
  const src = join(site, '../../models/sign', pack);
  const meta = json(src + '.json');
  const bytes = readFileSync(src + '.onnx');
  if (meta.pack !== pack || meta.labels.length !== count || !hash.startsWith(meta.sha) ||
      createHash('sha256').update(bytes).digest('hex') !== hash) throw new Error('Unexpected model ' + pack);
  writeFileSync(join(signs, 'model', pack + '.onnx'), bytes);
  cpSync(src + '.json', join(signs, 'model', pack + '.json'));
}
const mit = read(join(site, 'node_modules/react/LICENSE'));
const credits = [
  'MediVoice Edge v2.1.1 — Web',
  'MediaPipe Tasks Vision 1.2.3, Hand Landmarker and Pose Landmarker Lite float16 v1. Copyright Google LLC. Apache-2.0.',
  'MediVoice modified the bundled MediaPipe JavaScript to disable remote usage statistics.',
  'https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task',
  read(join(site, 'public/asr/LICENSE.txt')),
  'MediVoice research demo. Sign model sources and attribution are in /assets/sign-notices.txt.',
  'ONNX Runtime Web 1.31.1', mit.replace(/^Copyright.*$/m, 'Copyright (c) Microsoft Corporation. All rights reserved.'),
  'Firefox Translations models and Bergamot v0.6.0 from Mozilla. MPL-2.0. See /mt/MPL-2.0.txt.',
  'Sources: https://github.com/mozilla/translations and https://github.com/mozilla-firefox/firefox/tree/main/toolkit/components/translations',
  'Model locations and hashes: /mt/catalog.js relative to https://firefox-settings-attachments.cdn.mozilla.net/',
  'fzstd', read(join(site, 'node_modules/fzstd/LICENSE')),
  'React, React DOM and Scheduler', mit,
  'qrcode-generator 2.0.4', mit.replace(/^Copyright.*$/m, 'Copyright (c) 2009 Kazuhiko Arase'),
  'Lucide React', read(join(site, 'node_modules/lucide-react/LICENSE')),
  'Be Vietnam Pro', read(join(site, 'node_modules/@fontsource/be-vietnam-pro/LICENSE')),
];
writeFileSync(join(site, 'public/third-party.txt'), credits.join('\n\n'));

await build({
  configFile: false, root: stage, base: '/app/', envDir: false,
  plugins: [{
    name: 'booth-local-engine', enforce: 'pre',
    resolveId(id) {
      if (/^(?:\.\.?\/)+engine\.js$/.test(id)) return { id: '/engine.js', external: 'absolute' };
    },
    transform(code, id) {
      if (!id.endsWith('/@mediapipe/tasks-vision/vision_bundle.mjs')) return;
      // The pinned version has a periodic telemetry sender without a public opt-out.
      // Disable the queue at its source. Refuse to publish if an update changes its shape.
      const start = code.indexOf('xh=class{constructor(t){this.i=[],this.o=new vh');
      const end = code.indexOf(';class Rh{', start);
      if (start < 0 || end <= start || !code.slice(start, end).includes('odml.pa.googleapis.com/v1/log')) {
        throw new Error('Review MediaPipe telemetry before publishing this version');
      }
      const local = code.slice(0, start) + 'xh=class{constructor(){this.i=[];this.error=true}close(){}flush(done){done?.()}}' + code.slice(end);
      if (local.includes('odml.pa.googleapis.com')) throw new Error('Unexpected remote logging endpoint');
      return { code: local, map: null };
    },
  }, {
    name: 'booth-fonts',
    generateBundle(_, bundle) {
      for (const [file, asset] of Object.entries(bundle)) {
        // ORT is loaded from the fixed release URL, never from the eager UI cache.
        if (/^assets\/ort-wasm-simd-threaded-[\w-]+\.wasm$/.test(file)) {
          const url = '/api/sign/assets/ort/ort-wasm-simd-threaded.wasm';
          for (const chunk of Object.values(bundle)) {
            if (chunk.type === 'chunk') chunk.code = chunk.code.replaceAll('/app/' + file, url);
          }
          delete bundle[file];
        } else if (file.endsWith('.woff')) delete bundle[file];
        else if (file.endsWith('.css')) asset.source = String(asset.source).replace(/,\s*url\([^)]*\.woff\)\s*format\(["']woff["']\)/g, '');
      }
    },
  }],
  build: { outDir: app, emptyOutDir: true, assetsInlineLimit: 0, chunkSizeWarningLimit: 1000 },
});
const files = readdirSync(app, { recursive: true, withFileTypes: true }).filter(f => f.isFile());
if (files.some(f => !/\.(?:js|css|woff2|svg|webmanifest|html|png|webp)$/.test(f.name))) throw new Error('Unexpected public file');
const assets = readdirSync(join(app, 'assets')).map(name => '/app/assets/' + name);
writeFileSync(join(site, 'public/booth-shell.json'), JSON.stringify(assets));
