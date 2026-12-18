// Unit tests for Nói → Kí (web/src/sign/reverse.ts).

import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { guideDataFromPage } from "../src/sign/guideData.ts";
import {
  buildReverseCatalog,
  normalizeSearch,
  parseTextToSignQueue,
  stripVietnameseToneOnly,
  type CoreIndexEntry,
} from "../src/sign/reverse.ts";

const CORE: Record<string, CoreIndexEntry> = {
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
  assert.deepEqual(
    r1.steps.map((s) => s.item.label),
    ["Chào", "Bác sĩ", "Tôi", "Mệt", "Sốt", "3", "Ngày"],
  );
  assert.equal(r1.unmatched.length, 0);

  const r2 = parseTextToSignQueue("nhà vệ sinh ở đâu", cat);
  assert.deepEqual(r2.steps.map((s) => s.item.label), ["Đi vệ sinh", "Ở đâu"]);

  const r3 = parseTextToSignQueue("số năm và 1 năm", cat, { spellUnknown: false });
  assert.deepEqual(r3.steps.map((s) => s.item.label), ["5", "Năm"]);
});

test("multi-digit numbers split cleanly and unknown words fingerspell with Vietnamese base letters", () => {
  const cat = buildReverseCatalog({ coreIndex: CORE });
  const digits = parseTextToSignQueue("35", cat);
  assert.deepEqual(digits.steps.map((s) => s.item.label), ["3", "5"]);

  const ten = parseTextToSignQueue("10", cat);
  assert.deepEqual(ten.steps.map((s) => s.item.label), ["10"]);

  const spelled = parseTextToSignQueue("BẮN", cat, { spellUnknown: true });
  assert.deepEqual(spelled.steps.map((s) => s.item.label), ["B", "Ă", "N"]);
  assert.ok(spelled.steps.every((s) => s.via === "spell"));

  const unspelled = parseTextToSignQueue("BẮN", cat, { spellUnknown: false });
  assert.equal(unspelled.steps.length, 0);
  assert.deepEqual(unspelled.unmatched, ["BẮN"]);
});

test("extra.json and runtime /api/sign/videos merge and override cleanly without ML models", () => {
  const cat = buildReverseCatalog({
    coreIndex: CORE,
    extraManifest: {
      categories: [{ id: "trieu_chung", vi: "Triệu chứng", en: "Symptoms" }],
      entries: [{ label: "Đau bụng", file: "extra-dau-bung.mp4", poster: "extra-dau-bung-1.jpg", cat: "trieu_chung", aliases: ["bụng đau"] }],
    },
    runtimeVideos: {
      entries: [{ label: "Bác sĩ", file: "Bac_si_moi.mp4", poster: "Bac_si_moi.jpg" }],
    },
  });
  assert.equal(cat.byLabel.get("Đau bụng")?.videoUrl, "ki-hieu-vsl/extra-dau-bung.mp4");
  assert.equal(cat.byLabel.get("Bác sĩ")?.videoUrl, "/api/sign/videos/Bac_si_moi.mp4");
  assert.equal(cat.byLabel.get("Bác sĩ")?.source, "runtime");

  const res = parseTextToSignQueue("bụng đau", cat);
  assert.deepEqual(res.steps.map((s) => s.item.label), ["Đau bụng"]);
});

const INDEX = new URL("../public/ki-hieu-vsl/index.json", import.meta.url);
const PAGE = new URL("../public/huong-dan-ki-hieu.html", import.meta.url);

test("real VSL index.json builds full 131-video catalog with all 29 letters and 1-10", { skip: !existsSync(INDEX) || !existsSync(PAGE) }, () => {
  const coreIndex = JSON.parse(readFileSync(INDEX, "utf8")) as Record<string, CoreIndexEntry>;
  const guideData = guideDataFromPage(readFileSync(PAGE, "utf8"));
  const cat = buildReverseCatalog({ coreIndex, guideData });
  assert.equal(cat.items.length, 131);
  for (const ch of ["A", "Ă", "Â", "Đ", "Ê", "Ô", "Ơ", "Ư", "1", "10", "Bác sĩ", "Cấp cứu"]) {
    assert.ok(cat.byLabel.has(ch), `missing ${ch}`);
  }
});

test("numbers and unsupported characters cannot silently lose parts of a token", () => {
  const partial = buildReverseCatalog({ coreIndex: CORE });
  for (const token of ["30", "35.5", "3,5", "B@N"]) {
    const result = parseTextToSignQueue(token, partial);
    assert.deepEqual(result.steps, []);
    assert.deepEqual(result.unmatched, [token]);
  }
});

test("only recorded videos play, even with a complete recording guide", () => {
  const guideData = JSON.parse(readFileSync(new URL("../record-assets/huong-dan-quay.json", import.meta.url), "utf8"));
  const coreIndex = JSON.parse(readFileSync(INDEX, "utf8"));
  const vsl = buildReverseCatalog({ guideData, coreIndex });
  const asl = buildReverseCatalog({ guideData, coreIndex, pack: "asl" });
  assert.equal(guideData.packs.vsl.signs.length, 1087);
  assert.equal(guideData.packs.asl.signs.length, 392);
  assert.equal(vsl.items.length, 131);
  assert.ok(vsl.items.every((x) => x.videoUrl && x.posterUrl));
  assert.equal(vsl.byLabel.has("Ai"), false);
  assert.equal(asl.items.length, 0);
  assert.deepEqual(parseTextToSignQueue("Chào bác sĩ", vsl).steps.map((s) => s.item.source), ["core", "core"]);
  assert.deepEqual(parseTextToSignQueue("Không", vsl).steps.map((s) => s.item.label), ["K", "H", "Ô", "N", "G"]);
  assert.deepEqual(parseTextToSignQueue("20", vsl).unmatched, ["20"]);
  const user = { entries: [{ label: "hello", file: "asl/hello.webm", pack: "asl" as const }] };
  assert.equal(buildReverseCatalog({ guideData, runtimeVideos: user, pack: "asl" }).byLabel.get("hello")?.source, "runtime");
  assert.notEqual(buildReverseCatalog({ guideData, runtimeVideos: user }).byLabel.get("hello")?.source, "runtime");
});

test("all 47 additional VSL recordings resolve directly, with their own video and both stills", () => {
  const coreIndex = JSON.parse(readFileSync(INDEX, "utf8"));
  const extraManifest = JSON.parse(readFileSync(new URL("extra.json", INDEX), "utf8"));
  const cat = buildReverseCatalog({ coreIndex, extraManifest });
  assert.equal(cat.items.length, 178);
  assert.equal(extraManifest.entries.length, 47);
  const seen = new Set();
  for (const { label, file, poster, endPoster } of extraManifest.entries) {
    const parsed = parseTextToSignQueue(label.normalize("NFD"), cat);
    assert.deepEqual(parsed.unmatched, [], label);
    assert.deepEqual(parsed.steps.map(s => [s.item.label, s.via]), [[label, "exact"]], label);
    const item = parsed.steps[0].item;
    for (const [path, url] of [[file, item.videoUrl], [poster, item.posterUrl], [endPoster, item.endPosterUrl]]) {
      assert.equal(url, "ki-hieu-vsl/" + path);
      assert.ok(existsSync(new URL(path, INDEX)), path);
      assert.ok(!seen.has(path), path);
      seen.add(path);
    }
  }
  assert.deepEqual(parseTextToSignQueue("đau bụng, đơn thuốc, nha ve sinh, ký tên", cat).steps.map(s => s.item.label),
    ["Đau bụng", "Đơn thuốc", "Nhà vệ sinh", "Kí tên"]);
  assert.equal(buildReverseCatalog({ coreIndex, extraManifest, pack: "asl" }).items.length, 0);
});
