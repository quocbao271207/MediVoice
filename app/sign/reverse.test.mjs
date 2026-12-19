// From the repository root after node tools/build-app.mjs: node --test .stage/src/sign/reverse.test.mjs
// Chữ → Kí on the web: text matching, the bundled catalogue of 178 videos, the files it names,
// and the in-tab microphone handler. No network, no browser, no model.
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";
import { setSignMicEngine, signRequest } from "../signLocal.ts";
import { loadGuidePack } from "./guideData.ts";
import {
  SAMPLE_REVERSE_PHRASES,
  SIGN_MEDIA_BASE,
  buildReverseCatalog,
  loadReverseCatalog,
  normalizeSearch,
  parseTextToSignQueue,
  stripVietnameseToneOnly,
} from "./reverse.ts";

const MEDIA = "./public/ki-hieu-vsl";
const labels = (result) => result.steps.map((s) => s.item.label);

const CORE = {
  "Chào": { id: "019", cue: "Vẫy tay ngang mặt." },
  "Bác sĩ": { id: "022", cue: "Chạm trán rồi xuống mũi." },
  "Tôi": { id: "103", cue: "Chỉ vào ngực." },
  "Mệt": { id: "073", cue: "Vuốt ngực xuống bụng." },
  "Sốt": { id: "093", cue: "Đặt tay lên trán." },
  "3": { id: "012", cue: "Giơ ba ngón." },
  "5": { id: "003", cue: "Xòe năm ngón." },
  "10": { id: "002", cue: "Giơ một ngón rồi khum số 0." },
  "Ngày": { id: "081", cue: "Đưa ngón trỏ ngang người." },
  "Năm": { id: "078", cue: "Chồng hai nắm tay." },
  "Đi vệ sinh": { id: "124", cue: "Hai ngón bước rồi chạm ngón cái." },
  "Ở đâu": { id: "128", cue: "Mở hai tay ngửa." },
  "Cảm ơn": { id: "035", cue: "Chạm cằm rồi đưa ra trước." },
  "Bạn": { id: "020", cue: "Nắm hai tay trước ngực." },
  "A": { id: "014", cue: "Nắm tay cạnh mặt." },
  "Ă": { id: "120", cue: "Nắm tay rồi mở xoay ngửa." },
  "B": { id: "004", cue: "Dựng bốn ngón." },
  "C": { id: "021", cue: "Khum chữ C." },
  "Đ": { id: "118", cue: "Chụm ba ngón, giơ ngón trỏ." },
  "N": { id: "079", cue: "Chúc hai ngón." },
  "O": { id: "074", cue: "Tạo vòng tròn." },
};

test("stripVietnameseToneOnly drops tone marks while keeping Ă Â Đ Ê Ô Ơ Ư", () => {
  assert.equal(stripVietnameseToneOnly("á"), "A");
  assert.equal(stripVietnameseToneOnly("ắ"), "Ă");
  assert.equal(stripVietnameseToneOnly("ấ"), "Â");
  assert.equal(stripVietnameseToneOnly("đ"), "Đ");
  assert.equal(stripVietnameseToneOnly("ế"), "Ê");
  assert.equal(stripVietnameseToneOnly("ỗ"), "Ô");
  assert.equal(stripVietnameseToneOnly("ở"), "Ơ");
  assert.equal(stripVietnameseToneOnly("ự"), "Ư");
});

test("normalizeSearch removes all Vietnamese diacritics for search", () => {
  assert.equal(normalizeSearch("Đau Bụng"), "dau bung");
  assert.equal(normalizeSearch("Đi vệ sinh"), "di ve sinh");
});

test("longest-match phrase parsing, aliases, numbers, and contextual năm", () => {
  const cat = buildReverseCatalog({ coreIndex: CORE });
  const r1 = parseTextToSignQueue("Xin chào bác sĩ, tôi mệt sốt 3 ngày", cat);
  assert.deepEqual(labels(r1), ["Chào", "Bác sĩ", "Tôi", "Mệt", "Sốt", "3", "Ngày"]);
  assert.equal(r1.unmatched.length, 0);

  assert.deepEqual(labels(parseTextToSignQueue("nhà vệ sinh ở đâu", cat)), ["Đi vệ sinh", "Ở đâu"]);
  assert.deepEqual(labels(parseTextToSignQueue("số năm và 1 năm", cat, { spellUnknown: false })), ["5", "Năm"]);
});

test("multi-digit numbers split cleanly and unknown words fingerspell with Vietnamese base letters", () => {
  const cat = buildReverseCatalog({ coreIndex: CORE });
  assert.deepEqual(labels(parseTextToSignQueue("35", cat)), ["3", "5"]);
  assert.deepEqual(labels(parseTextToSignQueue("10", cat)), ["10"]);

  const spelled = parseTextToSignQueue("BẮN", cat, { spellUnknown: true });
  assert.deepEqual(labels(spelled), ["B", "Ă", "N"]);
  assert.ok(spelled.steps.every((s) => s.via === "spell"));

  const unspelled = parseTextToSignQueue("BẮN", cat, { spellUnknown: false });
  assert.equal(unspelled.steps.length, 0);
  assert.deepEqual(unspelled.unmatched, ["BẮN"]);
});

test("numbers and unsupported characters cannot silently lose parts of a token", () => {
  const partial = buildReverseCatalog({ coreIndex: CORE });
  for (const token of ["30", "35.5", "3,5", "B@N"]) {
    const result = parseTextToSignQueue(token, partial);
    assert.deepEqual(result.steps, []);
    assert.deepEqual(result.unmatched, [token]);
  }
});

test("extra entries merge with absolute URLs, and unsafe file names are dropped", () => {
  const cat = buildReverseCatalog({
    coreIndex: CORE,
    extraManifest: {
      categories: [{ id: "trieu_chung", vi: "Triệu chứng", en: "Symptoms" }],
      entries: [
        { label: "Đau bụng", file: "extra-dau-bung.mp4", poster: "extra-dau-bung-1.jpg", cat: "trieu_chung", aliases: ["bụng đau"] },
        { label: "Ngoài", file: "../outside.mp4" },
        { label: "Xa", file: "https://example.invalid/x.mp4" },
        { label: "Mỹ", file: "asl.mp4", pack: "asl" },
      ],
    },
  });
  assert.equal(cat.byLabel.get("Đau bụng")?.videoUrl, "/ki-hieu-vsl/extra-dau-bung.mp4");
  assert.equal(cat.byLabel.get("Đau bụng")?.posterUrl, "/ki-hieu-vsl/extra-dau-bung-1.jpg");
  assert.equal(cat.byLabel.get("Đau bụng")?.source, "extra");
  for (const dropped of ["Ngoài", "Xa", "Mỹ"]) assert.equal(cat.byLabel.has(dropped), false, dropped);
  assert.deepEqual(labels(parseTextToSignQueue("bụng đau", cat)), ["Đau bụng"]);
  assert.ok(cat.categories.some((c) => c.id === "trieu_chung"));
});

test("the bundled catalogue has all 178 videos, needs no request, and every file it names is published", async (t) => {
  const requests = t.mock.method(globalThis, "fetch", () => { throw new Error("Unexpected HTTP request"); });
  const cat = await loadReverseCatalog();
  assert.equal(requests.mock.callCount(), 0);
  assert.equal(SIGN_MEDIA_BASE, "/ki-hieu-vsl");
  assert.equal(cat.items.length, 178);
  assert.equal(cat.items.filter((x) => x.source === "core").length, 131);
  assert.equal(cat.items.filter((x) => x.source === "extra").length, 47);

  const named = new Set();
  for (const item of cat.items) {
    for (const url of [item.videoUrl, item.posterUrl, item.endPosterUrl]) {
      assert.ok(typeof url === "string" && url.startsWith("/ki-hieu-vsl/"), `${item.label}: ${url}`);
      const name = url.slice("/ki-hieu-vsl/".length);
      assert.match(name, /^(?:\d{3}|extra-\d{3})(?:-[12])?\.(?:mp4|jpg)$/, item.label);
      assert.ok(existsSync(`${MEDIA}/${name}`), `${item.label}: ${name} is missing`);
      assert.ok(!named.has(name), `${name} is used twice`);
      named.add(name);
    }
    assert.match(item.videoUrl, /\.mp4$/);
    assert.match(item.posterUrl, /-1\.jpg$/);
    assert.match(item.endPosterUrl, /-2\.jpg$/);
  }
  // 178 mp4 + 356 jpg on disk, each used by exactly one sign, and nothing else in the folder.
  const onDisk = readdirSync(MEDIA);
  assert.equal(onDisk.filter((n) => n.endsWith(".mp4")).length, 178);
  assert.equal(onDisk.filter((n) => n.endsWith(".jpg")).length, 356);
  assert.deepEqual([...named].sort(), [...onDisk].sort());
  const pins = JSON.parse(readFileSync("./tools/sign-videos.json", "utf8"));
  assert.deepEqual(Object.keys(pins).sort(), [...onDisk].sort());

  // Every sign sits in a category the picker shows, with a name in both languages.
  const cats = new Map(cat.categories.map((c) => [c.id, c]));
  for (const item of cat.items) assert.ok(cats.get(item.cat)?.vi && cats.get(item.cat)?.en, `${item.label}: ${item.cat}`);
  assert.equal(cat.items.filter((x) => x.cat === "chu_cai").length, 29);
  assert.equal(cat.items.filter((x) => x.cat === "so").length, 10);
  for (const label of ["A", "Ă", "Â", "Đ", "Ê", "Ô", "Ơ", "Ư", "1", "10", "Bác sĩ", "Cấp cứu", "Đau bụng", "Đơn thuốc"]) {
    assert.ok(cat.byLabel.has(label), `missing ${label}`);
  }
});

test("core signs are exactly the 131 labels of the VSL model and of Tập kí", async () => {
  const cat = await loadReverseCatalog();
  const model = JSON.parse(readFileSync("./public/api/sign/assets/model/vsl_basic.json", "utf8"));
  const core = cat.items.filter((x) => x.source === "core");
  assert.deepEqual(core.map((x) => x.label).sort(), [...model.labels].sort());
  // Tập kí keeps its own list: same 131 recordings, and the practice guide still has no category.
  const { signs } = await loadGuidePack("vsl");
  assert.equal(signs.length, 131);
  assert.ok(signs.every((s) => s.cat === ""));
  for (const sign of signs) {
    assert.equal(cat.byLabel.get(sign.label)?.videoUrl, `/ki-hieu-vsl/${sign.recording}.mp4`, sign.label);
    assert.ok(existsSync(`${MEDIA}/${sign.recording}.mp4`), sign.label);
  }
});

test("all 47 additional recordings resolve directly, also from decomposed text", async () => {
  const cat = await loadReverseCatalog();
  const extra = cat.items.filter((x) => x.source === "extra");
  assert.equal(extra.length, 47);
  for (const item of extra) {
    const parsed = parseTextToSignQueue(item.label.normalize("NFD"), cat);
    assert.deepEqual(parsed.unmatched, [], item.label);
    assert.deepEqual(parsed.steps.map((s) => [s.item.label, s.via]), [[item.label, "exact"]], item.label);
    assert.match(item.videoUrl, /^\/ki-hieu-vsl\/extra-\d{3}\.mp4$/);
  }
});

test("sentences become the expected sign sequences", async () => {
  const cat = await loadReverseCatalog();
  const run = (text, options) => parseTextToSignQueue(text, cat, options);

  assert.deepEqual(labels(run("Đau bụng, đơn thuốc")), ["Đau bụng", "Đơn thuốc"]);
  assert.deepEqual(run("Đau bụng, đơn thuốc").unmatched, []);

  // "bị" has no video: it is fingerspelled, and reported as missing when spelling is off.
  const fever = run("Tôi bị sốt");
  assert.deepEqual(labels(fever), ["Tôi", "B", "I", "Sốt"]);
  assert.deepEqual(fever.tokens.map((t) => t.kind), ["matched", "spelled", "matched"]);
  assert.deepEqual(fever.unmatched, []);
  const strict = run("Tôi bị sốt", { spellUnknown: false });
  assert.deepEqual(labels(strict), ["Tôi", "Sốt"]);
  assert.deepEqual(strict.unmatched, ["bị"]);

  assert.deepEqual(labels(run("Xin chào bác sĩ")), ["Chào", "Bác sĩ"]);
  assert.deepEqual(run("Xin chào bác sĩ").steps.map((s) => s.via), ["alias", "exact"]);

  assert.deepEqual(labels(run("đau bụng, đơn thuốc, nha ve sinh, ký tên")), ["Đau bụng", "Đơn thuốc", "Nhà vệ sinh", "Kí tên"]);
  assert.deepEqual(labels(run("Hôm nay tôi đi bệnh viện")), ["Hôm nay", "Tôi", "Đi", "Bệnh viện"]);
  assert.deepEqual(labels(run("Tôi mệt, sốt 3 ngày")), ["Tôi", "Mệt", "Sốt", "3", "Ngày"]);

  for (const phrase of SAMPLE_REVERSE_PHRASES) {
    const parsed = run(phrase);
    assert.deepEqual(parsed.unmatched, [], phrase);
    assert.ok(parsed.steps.length > 0, phrase);
  }
  // There is no sign for 0, and a decimal is never read digit by digit.
  for (const token of ["20", "1.5"]) {
    assert.deepEqual(run(token).steps, [], token);
    assert.deepEqual(run(token).unmatched, [token]);
  }
});

function fakeMic(over = {}) {
  const calls = [];
  let abort = null;
  const engine = {
    calls,
    canListen: async (lang) => { calls.push("canListen:" + lang); return true; },
    micPackSize: () => 0,
    prepareMic: async (lang) => { calls.push("prepareMic:" + lang); },
    listen: (lang, onStart, onInterim) => {
      calls.push("listen:" + lang);
      onStart?.();
      return new Promise((resolve, reject) => {
        engine.say = (text) => resolve(text);
        engine.hear = (text) => onInterim?.(text);
        engine.fail = (error) => reject(error);
        abort = () => reject(new DOMException("Aborted", "AbortError"));
      });
    },
    cancelAudio: () => { calls.push("cancelAudio"); abort?.(); },
    ...over,
  };
  setSignMicEngine(async () => engine);
  return engine;
}
const tick = () => new Promise((resolve) => setImmediate(resolve));

test("the microphone handler answers like the installed app's /api/sign/listen", async () => {
  // Stop with nothing open: no engine is loaded, nothing is cancelled.
  let loaded = 0;
  setSignMicEngine(async () => { loaded++; throw new Error("engine must not load"); });
  assert.deepEqual(await signRequest("/api/sign/listen/stop"), { ok: true });
  assert.equal(loaded, 0);

  // A heard sentence comes back trimmed.
  let mic = fakeMic();
  let open = signRequest("/api/sign/listen", { lang: "vi" });
  await tick();
  assert.deepEqual(mic.calls, ["canListen:vi", "listen:vi"]);
  assert.deepEqual(await signRequest("/api/sign/listen", { lang: "vi" }), { ok: false, reason: "busy", message: "" });
  mic.say("  xin chào bác sĩ ");
  assert.deepEqual(await open, { ok: true, text: "xin chào bác sĩ" });

  // Silence.
  mic = fakeMic();
  open = signRequest("/api/sign/listen", { lang: "vi" });
  await tick();
  mic.fail(new Error("No speech"));
  assert.equal((await open).reason, "no_speech");

  // Permission refused, no microphone, browser without speech input.
  mic = fakeMic();
  open = signRequest("/api/sign/listen", { lang: "vi" });
  await tick();
  mic.fail(Object.assign(new Error("not-allowed"), { code: "not-allowed" }));
  assert.equal((await open).reason, "not_allowed");
  mic = fakeMic();
  open = signRequest("/api/sign/listen", { lang: "vi" });
  await tick();
  mic.fail(Object.assign(new Error("audio-capture"), { code: "audio-capture" }));
  assert.equal((await open).reason, "no_mic");
  mic = fakeMic({ canListen: async () => false });
  assert.equal((await signRequest("/api/sign/listen", { lang: "vi" })).reason, "not_ready");
  assert.equal((await signRequest("/api/sign/listen", { lang: "en" })).reason, "not_ready");

  // Stop: what was heard so far is used; with nothing heard it is a quiet stop.
  mic = fakeMic();
  open = signRequest("/api/sign/listen", { lang: "vi" });
  await tick();
  mic.hear("đau bụng");
  assert.deepEqual(await signRequest("/api/sign/listen/stop"), { ok: true });
  assert.deepEqual(await open, { ok: true, text: "đau bụng" });
  assert.ok(mic.calls.includes("cancelAudio"));
  mic = fakeMic();
  open = signRequest("/api/sign/listen", { lang: "vi" });
  await tick();
  await signRequest("/api/sign/listen/stop");
  assert.deepEqual(await open, { ok: false, reason: "stopped", message: "" });

  // Offline pack: loaded before listening; a stop during the download returns at once.
  mic = fakeMic({ micPackSize: () => 38 });
  open = signRequest("/api/sign/listen", { lang: "vi" });
  await tick();
  assert.deepEqual(mic.calls, ["canListen:vi", "prepareMic:vi", "listen:vi"]);
  mic.say("cảm ơn");
  assert.deepEqual(await open, { ok: true, text: "cảm ơn" });
  let release;
  mic = fakeMic({ micPackSize: () => 38, prepareMic: () => new Promise((resolve) => { release = resolve; }) });
  open = signRequest("/api/sign/listen", { lang: "vi" });
  await tick();
  await signRequest("/api/sign/listen/stop");
  assert.deepEqual(await open, { ok: false, reason: "stopped", message: "" });
  assert.ok(!mic.calls.includes("listen:vi"));
  release();
  mic = fakeMic({ micPackSize: () => 38, prepareMic: async () => { throw new Error("offline"); } });
  assert.equal((await signRequest("/api/sign/listen", { lang: "vi" })).reason, "not_ready");

  // After every outcome the handler is free again.
  mic = fakeMic();
  open = signRequest("/api/sign/listen", { lang: "vi" });
  await tick();
  mic.say("tôi");
  assert.deepEqual(await open, { ok: true, text: "tôi" });
});

test("published files: videos are never precached, the guide page stays out, the catalogue is in the bundle", () => {
  const sw = readFileSync("./public/sw.js", "utf8");
  assert.ok(!sw.includes("ki-hieu-vsl"), "sw.js must not list the sign videos");
  const assetPattern = /^\/app\/assets\/[\w.-]+\.(?:css|js|woff2|svg|png|webp)$/;
  assert.ok(sw.includes(String(assetPattern).slice(1, -1)), "sw.js asset pattern changed: review this test");
  assert.equal(assetPattern.test("/ki-hieu-vsl/000.mp4"), false);

  const { headers } = JSON.parse(readFileSync("./vercel.json", "utf8"));
  const rule = headers.find((h) => h.source === "/ki-hieu-vsl/(.*)");
  assert.ok(rule?.headers.some((h) => h.key === "Cache-Control"), "vercel.json lost the /ki-hieu-vsl cache rule");

  assert.equal(existsSync("./public/huong-dan-ki-hieu.html"), false);
  assert.equal(existsSync(`${MEDIA}/index.json`), false);
  assert.equal(existsSync(`${MEDIA}/extra.json`), false);

  const assets = readdirSync("./public/app/assets").filter((n) => n.endsWith(".js"));
  const built = assets.map((n) => readFileSync(`./public/app/assets/${n}`, "utf8"));
  const all = built.join("\n");
  assert.ok(!all.includes("/api/sign/videos"), "the web build must not ask for /api/sign/videos");
  assert.ok(!all.includes("huong-dan-ki-hieu"), "the web build must not depend on the guide page");
  assert.ok(!all.includes("ki-hieu-vsl/index.json") && !all.includes("ki-hieu-vsl/extra.json"));
  assert.ok(built.some((code) => code.includes("extra-177.mp4") && code.includes("/ki-hieu-vsl")), "catalogue is not bundled");
  // No relative media URL (it would resolve under /app/ and 404).
  assert.ok(!/["'`]ki-hieu-vsl\//.test(all), "relative ki-hieu-vsl URL in the bundle");
});
