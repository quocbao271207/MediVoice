import { cpSync, mkdirSync, readFileSync, writeFileSync, realpathSync, existsSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve, join } from 'node:path';
import { build } from 'vite';
import { createHash } from 'node:crypto';
import { prepareTranslation } from './prepare-translation.mjs';

const site = realpathSync(resolve(dirname(fileURLToPath(import.meta.url)), '..'));
const release = join(site, 'base-2.1.1');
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
manifest.description = 'MediVoice Edge · Bản web Việt ⇄ Anh & VSL';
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
  .replace('<title>MediVoice Edge</title>', '<title>MediVoice Edge · Việt ⇄ Anh & VSL</title>')
  .replace('<div id="root">', '<nav class="booth-return" translate="no"><a href="/">‹ Trang đầu</a><a href="/#demo">Demo final ›</a></nav>\n    <div id="root">'));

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
amend('sign/engine.ts',
  [
    'const BASE = "/api/sign/assets";',
    `const BASE = "/api/sign/assets";
const APPLE_TOUCH = typeof navigator !== "undefined" && (
  /iPhone|iPad|iPod/.test(navigator.userAgent || "") ||
  (navigator.platform === "MacIntel" && (navigator.maxTouchPoints ?? 0) > 1)
);
function releaseCanvas(c: HTMLCanvasElement | null | undefined) {
  if (!c) return;
  try {
    const gl = c.getContext("webgl2") || c.getContext("webgl");
    gl?.getExtension("WEBGL_lose_context")?.loseContext();
  } catch {}
  c.width = 0;
  c.height = 0;
}`,
  ],
  [
    `  private boardCanvas: HTMLCanvasElement | null = null;

  private constructor(hand: HandLandmarker, pose: PoseLandmarker | null, info: EngineInfo) {
    this.hand = hand;
    this.pose = pose;
    this.info = info;
  }`,
    `  private boardCanvas: HTMLCanvasElement | null = null;
  private mobileCanvas: HTMLCanvasElement | null = null;
  private canvases: HTMLCanvasElement[];

  private constructor(hand: HandLandmarker, pose: PoseLandmarker | null, info: EngineInfo, canvases: HTMLCanvasElement[]) {
    this.hand = hand;
    this.pose = pose;
    this.info = info;
    this.canvases = canvases;
  }`,
  ],
  [
    `    const make = async (delegate: "GPU" | "CPU") => {
      const hand = await vision.HandLandmarker.createFromOptions(files, {
        baseOptions: { modelAssetPath: \`\${BASE}/hand_landmarker.task\`, delegate },
        canvas: document.createElement("canvas"),
        runningMode: "VIDEO",
        numHands: 2 * MAX_PEOPLE,
        minHandDetectionConfidence: 0.5,
        minHandPresenceConfidence: 0.5,
        minTrackingConfidence: 0.5,
      });
      let pose: PoseLandmarker | null = null;
      if (withPose) {
        try {
          pose = await vision.PoseLandmarker.createFromOptions(files, {
            baseOptions: { modelAssetPath: \`\${BASE}/pose_landmarker_lite.task\`, delegate },
            canvas: document.createElement("canvas"),
            runningMode: "VIDEO",
            numPoses: MAX_PEOPLE,
          });
        } catch {
          pose = null; // hands alone still work (location then comes from the palm size)
        }
      }
      return { hand, pose };
    };`,
    `    const make = async (delegate: "GPU" | "CPU") => {
      const canvases: HTMLCanvasElement[] = [];
      const handCanvas = document.createElement("canvas");
      canvases.push(handCanvas);
      const hand = await vision.HandLandmarker.createFromOptions(files, {
        baseOptions: { modelAssetPath: \`\${BASE}/hand_landmarker.task\`, delegate },
        canvas: handCanvas,
        runningMode: "VIDEO",
        numHands: APPLE_TOUCH ? 2 : 2 * MAX_PEOPLE,
        minHandDetectionConfidence: 0.5,
        minHandPresenceConfidence: 0.5,
        minTrackingConfidence: 0.5,
      });
      let pose: PoseLandmarker | null = null;
      if (withPose) {
        const poseCanvas = document.createElement("canvas");
        canvases.push(poseCanvas);
        try {
          pose = await vision.PoseLandmarker.createFromOptions(files, {
            baseOptions: { modelAssetPath: \`\${BASE}/pose_landmarker_lite.task\`, delegate },
            canvas: poseCanvas,
            runningMode: "VIDEO",
            numPoses: APPLE_TOUCH ? 1 : MAX_PEOPLE,
          });
        } catch {
          releaseCanvas(poseCanvas);
          pose = null; // hands alone still work (location then comes from the palm size)
        }
      }
      return { hand, pose, canvases };
    };`,
  ],
  [
    `    if (!boardCamera) {
      try {
        made = await make("GPU");
        gpuProbeMs = probeMs(made.hand);
        if (gpuProbeMs > GPU_TOO_SLOW_MS) throw new Error(\`GPU hand frame \${gpuProbeMs.toFixed(0)} ms\`);
      } catch {
        made?.hand.close();
        made?.pose?.close();
        made = null;
      }
    }
    const delegate = made ? "GPU" : "CPU";
    made ??= await make("CPU");
    return new LandmarkEngine(made.hand, made.pose, {
      delegate,
      pose: !!made.pose,
      loadMs: performance.now() - t0,
      gpuProbeMs,
    });`,
    `    // iOS Safari WebKit crashes or hits Jetsam OOM when running dual MediaPipe WebGL2 GPU pipelines.
    if (!boardCamera && !APPLE_TOUCH) {
      try {
        made = await make("GPU");
        if (withPose && !made.pose) throw new Error("Pose GPU unavailable");
        gpuProbeMs = probeMs(made.hand);
        if (gpuProbeMs > GPU_TOO_SLOW_MS) throw new Error(\`GPU hand frame \${gpuProbeMs.toFixed(0)} ms\`);
      } catch {
        made?.hand.close();
        made?.pose?.close();
        made?.canvases.forEach(releaseCanvas);
        made = null;
      }
    }
    const delegate = made ? "GPU" : "CPU";
    made ??= await make("CPU");
    return new LandmarkEngine(made.hand, made.pose, {
      delegate,
      pose: !!made.pose,
      loadMs: performance.now() - t0,
      gpuProbeMs,
    }, made.canvases);`,
  ],
  [
    `    const res = this.hand.detectForVideo(input, ts);`,
    `    if (APPLE_TOUCH && input instanceof HTMLVideoElement && Math.max(w, h) > 480) {
      const scale = 480 / Math.max(w, h);
      const mw = Math.max(2, Math.round(w * scale));
      const mh = Math.max(2, Math.round(h * scale));
      if (!this.mobileCanvas) this.mobileCanvas = document.createElement("canvas");
      if (this.mobileCanvas.width !== mw || this.mobileCanvas.height !== mh) {
        this.mobileCanvas.width = mw;
        this.mobileCanvas.height = mh;
      }
      const mctx = this.mobileCanvas.getContext("2d");
      if (mctx) {
        mctx.drawImage(input, 0, 0, mw, mh);
        input = this.mobileCanvas;
        w = mw;
        h = mh;
      }
    }
    const res = this.hand.detectForVideo(input, ts);`,
  ],
  [
    `  close(): void {
    try {
      this.hand.close();
      this.pose?.close();
    } catch {
      /* already closed */
    }
  }`,
    `  close(): void {
    try {
      this.hand.close();
      this.pose?.close();
    } catch {
      /* already closed */
    }
    this.canvases.forEach(releaseCanvas);
    this.canvases = [];
    releaseCanvas(this.mobileCanvas);
    this.mobileCanvas = null;
    releaseCanvas(this.boardCanvas);
    this.boardCanvas = null;
  }`,
  ],
);
amend('sign/live.ts',
  [
    'let shared: Promise<LandmarkEngine> | null = null;',
    `const APPLE_TOUCH = typeof navigator !== "undefined" && (
  /iPhone|iPad|iPod/.test(navigator.userAgent || "") ||
  (navigator.platform === "MacIntel" && (navigator.maxTouchPoints ?? 0) > 1)
);
let shared: Promise<LandmarkEngine> | null = null;`,
  ],
  [
    '  private lastTick = 0;',
    '  private lastTick = 0;\n  private lastInfer = 0;',
  ],
  [
    '    this.lastTick = 0;',
    '    this.lastTick = 0;\n    this.lastInfer = 0;',
  ],
  [
    `          if (src instanceof HTMLVideoElement) {
            if (src.readyState >= 2 && src.currentTime !== this.lastVideoTime) {
              this.lastVideoTime = src.currentTime;
              r = this.engine.detect(src, now);
            }
          }`,
    `          if (src instanceof HTMLVideoElement) {
            if (src.readyState >= 2 && src.currentTime !== this.lastVideoTime && (!APPLE_TOUCH || now - this.lastInfer >= 55)) {
              this.lastVideoTime = src.currentTime;
              this.lastInfer = now;
              r = this.engine.detect(src, now);
            }
          }`,
  ],
);
amend('sign/neural.ts',
  [
    `    const res = await this.session.run({ x: new this.ort.Tensor("float32", x, [ok.length, T_OUT, DIM]) });
    const logits = (res.logits as Tensor).data as Float32Array;
    const C = this.meta.labels.length;
    const ms = (performance.now() - t0) / ok.length;
    ok.forEach((i, k) => {
      out[i] = { ...this.decode(logits.subarray(k * C, (k + 1) * C)), ms };
    });
    return out;`,
    `    const input = new this.ort.Tensor("float32", x, [ok.length, T_OUT, DIM]);
    let res: Record<string, Tensor> | null = null;
    try {
      res = await this.session.run({ x: input });
      const logits = (res.logits as Tensor).data as Float32Array;
      const C = this.meta.labels.length;
      const ms = (performance.now() - t0) / ok.length;
      ok.forEach((i, k) => {
        out[i] = { ...this.decode(logits.subarray(k * C, (k + 1) * C)), ms };
      });
      return out;
    } finally {
      input.dispose();
      (res?.logits as Tensor | undefined)?.dispose();
    }`,
  ],
  [
    `    const out = await this.session.run({ x: new this.ort.Tensor("float32", x, [feats.length, T_OUT, DIM]) });
    const all = (out.logits as Tensor).data as Float32Array;
    const C = this.meta.labels.length;
    const sums = clips.map(() => new Float32Array(C));
    const counts = clips.map(() => 0);
    owner.forEach((i, k) => {
      counts[i]++;
      for (let c = 0; c < C; c++) sums[i][c] += all[k * C + c];
    });
    const ms = (performance.now() - t0) / clips.length;`,
    `    const input = new this.ort.Tensor("float32", x, [feats.length, T_OUT, DIM]);
    let out: Record<string, Tensor> | null = null;
    const C = this.meta.labels.length;
    const sums = clips.map(() => new Float32Array(C));
    const counts = clips.map(() => 0);
    try {
      out = await this.session.run({ x: input });
      const all = (out.logits as Tensor).data as Float32Array;
      owner.forEach((i, k) => {
        counts[i]++;
        for (let c = 0; c < C; c++) sums[i][c] += all[k * C + c];
      });
    } finally {
      input.dispose();
      (out?.logits as Tensor | undefined)?.dispose();
    }
    const ms = (performance.now() - t0) / clips.length;`,
  ],
);
amend('sign/guideDraw.js', ['const base="ki-hieu-vsl/"+id;', 'const base="/ki-hieu-vsl/"+id;']);
amend('screens/SignPractice.tsx', [
`      {p.markCount > 0 && (
        <label className="pr-filter" title="Động tác thêm">
          <input type="checkbox" checked={p.marksOnly} onChange={(e) => p.setMarksOnly(e.target.checked)} />
          <span className="pr-filter-label">{\`Động tác thêm (\${p.markCount})\`}</span>
          <span className="pr-filter-short" aria-hidden>＋ ({p.markCount})</span>
        </label>
      )}\n`,
  '',
]);
amend('learn/common.tsx', [
`export function placeUnder(pop: HTMLElement, anchor: HTMLElement | null): void {
  if (!anchor) return;
  const r = anchor.getBoundingClientRect();
  pop.style.top = \`\${Math.round(r.bottom + 8)}px\`;
  pop.style.right = \`\${Math.max(12, Math.round(window.innerWidth - r.right))}px\`;
}`,
`export function placeUnder(pop: HTMLElement, anchor: HTMLElement | null): void {
  if (!anchor) return;
  const r = anchor.getBoundingClientRect();
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const pad = 12;
  const popWidth = Math.min(380, vw - pad * 2);
  const preferredLeft = r.left + popWidth <= vw - pad ? r.left : r.right - popWidth;
  const left = Math.max(pad, Math.min(preferredLeft, vw - pad - popWidth));
  const top = Math.max(pad, Math.min(Math.round(r.bottom + 8), Math.max(pad, vh - 220)));
  pop.style.left = \`\${Math.round(left)}px\`;
  pop.style.right = "auto";
  pop.style.top = \`\${top}px\`;
  pop.style.maxHeight = \`\${Math.max(180, vh - top - 80)}px\`;
}`,
]);
const extraDict = [
  ["Dịch ngôn ngữ kí hiệu", "Sign language translation", "手语翻译", "수어 번역"],
  ["Kí hiệu VSL", "VSL Sign", "VSL 手语", "VSL 수어"],
  ["Đầu ra", "Output", "输出", "출력"],
  ["Kí trước camera để dịch thành chữ", "Sign in front of the camera to translate into text", "在摄像头前打手语，翻译为文字", "카메라 앞에서 수어를 하면 글로 번역됩니다"],
  ["Chuyển sang camera sau", "Switch to rear camera", "切换到后置摄像头", "후면 카메라로 전환"],
  ["Chuyển sang camera trước", "Switch to front camera", "切换到前置摄像头", "전면 카메라로 전환"],
  ["Bật camera và kí VSL — bản dịch sẽ tự động hiện ngay khi bạn kí xong.", "Turn on the camera and sign VSL — translations appear automatically.", "开启摄像头打 VSL 手语，翻译将自动显示。", "카메라를 켜고 VSL 수어를 하면 번역이 자동으로 표시됩니다."],
  ["Tự dịch khi dừng tay…", "Auto-translates when you pause…", "停手后自动翻译…", "동작을 멈추면 자동 번역됩니다…"],
  ["Đang nhận kí hiệu…", "Recognizing signs…", "正在识别手语…", "수어 인식 중…"],
  ["Thử bật lại camera", "Retry camera", "重试开启摄像头", "카메라 다시 켜기"],
  ["Kí VSL · 131 kí hiệu", "Sign VSL · 131 signs", "VSL 手语 · 131 个手势", "VSL 수어 · 131개"],
  ["Tập kí VSL · 131 kí hiệu", "Practice VSL · 131 signs", "练习 VSL · 131 个手势", "VSL 연습 · 131개"],
  ["Lưu để học", "Save to learn", "保存学习", "학습에 저장"],
  ["Phát", "Play", "播放", "재생"],
  ["Xóa nội dung", "Clear input", "清除内容", "내용 지우기"],
  ["Xóa lịch sử", "Clear history", "清除历史记录", "기록 지우기"],
  ["Máy chỉ mở được một camera.", "Only one camera is available.", "只有一个摄像头可用。", "사용 가능한 카메라가 하나뿐입니다."],
  ["Không mở được camera đã chọn. Đang dùng camera có sẵn.", "Using the available camera because the selected camera could not start.", "所选摄像头无法打开，正在使用可用的摄像头。", "선택한 카메라를 열 수 없어 사용 가능한 카메라를 사용합니다."],
  ["Hướng dẫn tập kí VSL", "VSL practice guide", "VSL 练习指南", "VSL 연습 가이드"],
  ["Động tác thêm", "Extra movement", "附加动作", "추가 동작"],
  ["Hôm nay", "Today", "今天", "오늘"],
  ["Lộ trình", "Path", "路线", "학습 경로"],
  ["Từ vựng", "Vocab", "词汇", "어휘"],
  ["Phát âm", "Pronunciation", "发音", "발음"],
  ["Câu của tôi", "My phrases", "我的短语", "내 문장"],
  ["Sổ tay", "Phrasebook", "手册", "표현집"],
  ["Tiến độ", "Progress", "进度", "진행도"],
  ["Cách học", "Study mode", "学习方式", "학습 방식"],
  ["Phát lại", "Replay", "重播", "다시 듣기"],
  ["Chậm", "Slow", "慢速", "천천히"],
  ["Chép", "Copy", "复制", "복사"],
  ["Đã chép", "Copied", "已复制", "복사됨"],
  ["Góp ý", "Feedback", "反馈", "피드백"],
  ["Hủy", "Cancel", "取消", "취소"],
];
const learnBook = json(join(site, 'app/learn/content/phrasebook.json'));
const learnVocab = json(join(site, 'app/learn/content/vocab.json'));
const learnDialogues = json(join(site, 'app/learn/content/dialogues.json'));
const seenExtra = new Set(extraDict.map(r => r[0]));
for (const entry of [
  ...learnBook.units,
  ...learnBook.lessons,
  ...(learnBook.categories || []),
  ...learnVocab.topics,
  ...learnDialogues.dialogues,
]) {
  if (entry?.vi && entry?.en && !seenExtra.has(entry.vi)) {
    seenExtra.add(entry.vi);
    extraDict.push([entry.vi, entry.en, entry.en, entry.en]);
  }
}
amend('i18n-dict.ts',
  [/^/, 'import { registerExtraI18n } from "./i18n-extra";\n'],
  ['  // ---- Kí hiệu (sign language screen)', extraDict.map(row => '  ' + JSON.stringify(row) + ',').join('\n')],
  [/$/, '\nregisterExtraI18n(DICT, NAMES, PATTERNS);\n']);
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
  ['Đạt kiểm tra số · liều · đơn vị · phủ định', 'Đã kiểm tra số · liều · đơn vị · phủ định (client-side)'],
  // The advisory note is one small, soft line under the translation (no box, no icon, no
  // second sentence): the same look as .safety-brief in Translate.tsx.
  [/<div className="safety safety-warn">[\s\S]*?<\/div>/,
    '<p className="safety-brief" role="status"><span>Nên đối chiếu:</span> {reasons.join(", ")}</p>'],
  ['import { AlertTriangle, Ban,', 'import { Ban,'],
  ['{ kind, reasons, autoPlay }: {', '{ kind, reasons }: {']);

await prepareTranslation(site);

// Validate shipped VSL inference assets in place.
const signs = join(site, 'public/api/sign/assets');
const runtime = json(join(site, 'tools/sign-runtime.json'));
for (const [file, hash] of Object.entries(runtime)) {
  const bytes = readFileSync(join(signs, file));
  if (createHash('sha256').update(bytes).digest('hex') !== hash) throw new Error('Unexpected runtime ' + file);
}
for (const [pack, count, hash] of [
  ['vsl_basic', 131, 'b3a8b37314dd3770ae25ae673db288177a8ee71c33d457cd96396ac7a40337e5'],
]) {
  const src = join(signs, 'model', pack);
  const meta = json(src + '.json');
  const bytes = readFileSync(src + '.onnx');
  if (meta.pack !== pack || meta.labels.length !== count || !hash.startsWith(meta.sha) ||
      createHash('sha256').update(bytes).digest('hex') !== hash) throw new Error('Unexpected model ' + pack);
}

// Validate the published VSL videos and stills against tools/sign-videos.json, and the bundled
// Chữ → Kí catalogue against them: a partial copy, a wrong take or a stray file stops the build.
const signMedia = join(site, 'public/ki-hieu-vsl');
const signPins = json(join(site, 'tools/sign-videos.json'));
const signName = /^(?:\d{3}|extra-\d{3})(?:-[12])?\.(?:mp4|jpg)$/;
for (const name of readdirSync(signMedia)) {
  if (!signName.test(name) || !signPins[name]) throw new Error('Unexpected sign media ' + name);
}
for (const [name, pin] of Object.entries(signPins)) {
  if (!signName.test(name)) throw new Error('Unexpected sign media entry ' + name);
  if (!existsSync(join(signMedia, name))) throw new Error('Missing sign media ' + name);
  const bytes = readFileSync(join(signMedia, name));
  if (bytes.length !== pin.bytes || createHash('sha256').update(bytes).digest('hex') !== pin.sha256) {
    throw new Error('Unexpected sign media ' + name);
  }
}
const signCatalogue = [
  ...Object.values(json(join(site, 'app/sign/data/index.json'))).flatMap(({ id }) => [id + '.mp4', id + '-1.jpg', id + '-2.jpg']),
  ...json(join(site, 'app/sign/data/extra.json')).entries.flatMap(entry => [entry.file, entry.poster, entry.endPoster]),
];
for (const name of signCatalogue) {
  if (!signPins[name]) throw new Error('Sign catalogue names a file that is not published: ' + name);
}
if (new Set(signCatalogue).size !== Object.keys(signPins).length) throw new Error('Sign media and catalogue differ');

const mit = read(join(site, 'node_modules/react/LICENSE'));
const credits = [
  'MediVoice Edge · Web (VI ⇄ EN & VSL)',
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

const EXTERNALS = new Set(['/webview-banner.js', '/feedback.js', '/feedback-config.js']);

await build({
  configFile: false, root: stage, base: '/app/', envDir: false,
  plugins: [{
    name: 'booth-local-engine', enforce: 'pre',
    resolveId(id) {
      if (/^(?:\.\.?\/)+engine\.js$/.test(id)) return { id: '/engine.js', external: 'absolute' };
      if (/^(?:\.\.?\/)+feedback\.js$/.test(id)) return { id: '/feedback.js', external: 'absolute' };
      if (/^(?:\.\.?\/)+webview-banner\.js$/.test(id)) return { id: '/webview-banner.js', external: 'absolute' };
      if (EXTERNALS.has(id)) return { id, external: 'absolute' };
    },
    transform(code, id) {
      if (!id.endsWith('/@mediapipe/tasks-vision/vision_bundle.mjs')) return;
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
const builtHtml = read(join(app, 'index.html')).replace(
  '</head>',
  '  <link rel="stylesheet" href="/feedback.css">\n  <script src="/feedback-config.js"></script>\n</head>',
);
writeFileSync(join(app, 'index.html'), builtHtml);
const files = readdirSync(app, { recursive: true, withFileTypes: true }).filter(f => f.isFile());
if (files.some(f => !/\.(?:js|css|woff2|svg|webmanifest|html|png|webp)$/.test(f.name))) throw new Error('Unexpected public file');
const assets = readdirSync(join(app, 'assets')).map(name => '/app/assets/' + name);
writeFileSync(join(site, 'public/booth-shell.json'), JSON.stringify(assets));
