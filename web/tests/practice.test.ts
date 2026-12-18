// Tập kí (practice): the verdict is the model's reading of one attempt, and the practice panel
// reads the guide's own data (web/public/huong-dan-ki-hieu.html) with the guide's own code.

import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { Script } from "node:vm";
import { DICT } from "../src/i18n-dict.ts";
import { signModelId } from "../src/sign/models.ts";
import { decodeForm, frameAt, recordingId, signSteps } from "../src/sign/guideDraw.js";
import { guideDataFromPage } from "../src/sign/guideData.ts";
import { practiceSigns, practiceVerdict, step } from "../src/sign/practice.ts";
import type { Recognition } from "../src/sign/types.ts";

const rec = (pairs: [string, number][], extra: Partial<Recognition> = {}): Recognition => ({
  nbest: pairs.map(([concept, p]) => ({ concept, p, d: 1 - p })),
  rejected: false,
  ambiguous: false,
  ms: 1,
  isStatic: false,
  ...extra,
});

test("verdict: right when the first reading is the target", () => {
  const v = practiceVerdict([rec([["g:Suối", 0.6], ["g:Mổ", 0.1]])], "g:Suối");
  assert.equal(v.kind, "right");
  assert.equal(v.rank, 1);
  assert.equal(v.count, 1);
  assert.equal(v.unsure, false);
});

test("verdict: wrong, with the target's place among the first three readings", () => {
  const v = practiceVerdict([rec([["g:Suối", 0.6], ["g:Buổi chiều", 0.07], ["g:Mổ", 0.06], ["g:Thác", 0.05]])], "g:Mổ");
  assert.equal(v.kind, "wrong");
  assert.equal(v.rank, 3);
  assert.equal(practiceVerdict([rec([["g:A", 0.5], ["g:B", 0.2], ["g:C", 0.1], ["g:D", 0.1]])], "g:D").rank, 0);
});

test("verdict: unsure when the model rejects or two readings tie", () => {
  assert.equal(practiceVerdict([rec([["g:A", 0.3]], { rejected: true })], "g:A").unsure, true);
  assert.equal(practiceVerdict([rec([["g:A", 0.4], ["g:B", 0.38]], { ambiguous: true })], "g:B").unsure, true);
});

test("verdict: nothing read", () => {
  assert.equal(practiceVerdict([], "g:A").kind, "none");
  assert.equal(practiceVerdict([rec([])], "g:A").kind, "none");
});

test("verdict: several signs in one attempt, the one read as the target counts, else the surest", () => {
  const two = [rec([["g:Thác", 0.79]]), rec([["g:Mổ", 0.4]])];
  const hit = practiceVerdict(two, "g:Mổ");
  assert.equal(hit.kind, "right");
  assert.equal(hit.count, 2);
  const miss = practiceVerdict(two, "g:Suối");
  assert.equal(miss.kind, "wrong");
  assert.equal(miss.main?.nbest[0].concept, "g:Thác");
});

test("next / previous wrap around", () => {
  assert.equal(step(0, -1, 5), 4);
  assert.equal(step(4, 1, 5), 0);
  assert.equal(step(2, 1, 5), 3);
  assert.equal(step(0, 1, 0), 0);
});

const PAGE = new URL("../public/huong-dan-ki-hieu.html", import.meta.url);

test("practice only offers trained signs even while loading or when guide data is missing", () => {
  const trained = "Suối";
  const sign = { label: trained.normalize("NFD"), cat: "", vi: trained, en: "Stream", forms: [{ data: "", ms: 10 }] };
  const guide = [sign, { ...sign, label: trained }, { ...sign, label: "Untrained" },
    { ...sign, label: "Skipped", skip: "too few clips" }, { ...sign, label: "Empty", forms: [] }];
  assert.deepEqual(practiceSigns(guide, []), []);
  assert.deepEqual(practiceSigns(guide, ["Empty", trained, "Skipped"]), [{ ...sign, label: trained }]);
  assert.deepEqual(practiceSigns(null, [trained, "A"]).map((s) => s.label), [trained, "A"]);
  assert.deepEqual(practiceSigns(null, []), []);
});

test("VSL and ASL select only the installed vocabularies and translated settings have no edition picker", () => {
  assert.equal(signModelId("vsl"), "vsl_basic");
  assert.equal(signModelId("asl"), "asl_basic");
  assert.throws(() => signModelId("vsl_full"));
  for (const dict of Object.values(DICT)) {
    for (const label of ["Ngôn ngữ kí hiệu", "Kí hiệu Việt", "Kí hiệu Mỹ (ASL)", "kí hiệu ·", "Đã nạp", "Có trên máy", "Chưa có trên máy"]) {
      assert.ok(dict[label], label);
    }
    assert.equal(dict["Bản đơn giản"], undefined);
    assert.equal(dict["Bản đầy đủ"], undefined);
  }
});

test("guide and practice match both installed vocabularies without alternate editions", { skip: !existsSync(PAGE) }, () => {
  const html = readFileSync(PAGE, "utf8");
  const data = guideDataFromPage(html);
  assert.deepEqual(Object.keys(data.packs).sort(), ["asl", "vsl"]);
  assert.equal("more" in data, false);
  assert.doesNotMatch(html, /b-full|b-basic|DATA\.more|bản (đơn giản|đầy đủ)|mô hình (cơ bản|đầy đủ)/i);
  for (const script of html.matchAll(/<script>([\s\S]*?)<\/script>/g)) new Script(script[1]);
  for (const [pack, count] of [["vsl", 131], ["asl", 157]] as const) {
    const model = signModelId(pack);
    const signs = data.packs[pack]?.signs ?? [];
    const usable = signs.filter((s) => !s.skip && s.forms.length);
    assert.equal(usable.length, count, pack);
    const meta = new URL(`../../models/sign/${model}.json`, import.meta.url);
    if (!existsSync(meta)) continue;
    const labels: string[] = JSON.parse(readFileSync(meta, "utf8")).labels;
    assert.equal(labels.length, count, model);
    const have = new Set(usable.map((s) => s.label.normalize("NFC")));
    const missing = labels.filter((l) => !have.has(l.normalize("NFC")));
    assert.deepEqual(missing, [], `${model} labels without a guide sign`);
    const choices = practiceSigns(signs, labels).map((s) => s.label);
    assert.deepEqual(choices.sort(), [...labels].sort(), `${model} practice list must match its own labels`);
  }
  assert.throws(() => guideDataFromPage("<html></html>"));
});

test("shared guide code: frames decode, keyframes and loop timing stay in the clip", { skip: !existsSync(PAGE) }, () => {
  const data = guideDataFromPage(readFileSync(PAGE, "utf8"));
  const sign = data.packs.vsl.signs.find((s) => s.forms.length)!;
  const form = sign.forms[0];
  const d = decodeForm(form);
  assert.ok(d.fr.length > 5);
  assert.ok(d.k0 >= 0 && d.k1 < d.fr.length && d.k0 <= d.k1);
  for (const t of [0, form.ms / 2, form.ms * 3, -10]) {
    const k = frameAt(form, t, false);
    assert.ok(k >= 0 && k < d.fr.length, `t=${t}: frame ${k}`);
  }
  assert.ok(signSteps(sign, form).steps.length > 0);
});

test("shared guide code: a shake mark replaces the hold step and is listed as the added motion", () => {
  const form = { data: "", ms: 1000, desc: { steps: ["Tay phải: nắm tay.", "Giữ yên một nhịp.", "Tay trái thả lỏng."] } };
  const marked = signSteps({ label: "V", cat: "chu_cai", vi: "V", en: "V", forms: [form], mark: { id: "lac", name: "Lắc tay", how: "Lắc nhẹ." } }, form);
  assert.deepEqual(marked.steps, ["Tay phải: nắm tay.", "Tay trái thả lỏng."]);
  assert.equal(marked.mark, "Lắc nhẹ.");
  const plain = signSteps({ label: "A", cat: "chu_cai", vi: "A", en: "A", forms: [form], note: "Nắm tay." }, form);
  assert.deepEqual(plain, { steps: ["Nắm tay."], mark: null });
});

test("recording paths accept only local core and additional IDs", () => {
  const sign = { label: "A", vi: "A", en: "A", cat: "chu_cai", forms: [] };
  assert.equal(recordingId(null), null);
  assert.equal(recordingId(sign), null);
  assert.equal(recordingId({ ...sign, recording: "000" }), "000");
  assert.equal(recordingId({ ...sign, recording: "extra-131" }), "extra-131");
  for (const recording of ["", "extra-1234", "../extra-131", "12", "0123", "../123", "A", "012.mp4", "123\n"]) {
    assert.equal(recordingId({ ...sign, recording }), null);
  }
});

const INDEX = new URL("../public/ki-hieu-vsl/index.json", import.meta.url);

test("VSL guide links the indexed clips and both keyframes without changing ASL", { skip: !existsSync(INDEX) }, () => {
  const data = guideDataFromPage(readFileSync(PAGE, "utf8"));
  const index: Record<string, { id: string; cue: string }> = JSON.parse(readFileSync(INDEX, "utf8"));
  const signs = data.packs.vsl.signs.filter((s) => recordingId(s));
  assert.ok(signs.length > 0);
  assert.deepEqual(Object.fromEntries(signs.map((s) => [s.label.normalize("NFC"), { id: recordingId(s), cue: s.cue }])), index);
  assert.equal(new Set(Object.values(index).map((r) => r.id)).size, signs.length);
  assert.ok(data.packs.asl.signs.every((s) => !s.recording));
  for (const sign of signs) {
    assert.ok(!sign.skip && sign.forms.length, sign.label);
    assert.ok(sign.cue?.trim());
    assert.deepEqual(signSteps(sign, sign.forms[0], true).steps, [sign.cue]);
    for (const suffix of [".mp4", "-1.jpg", "-2.jpg"]) {
      assert.ok(existsSync(new URL(sign.recording + suffix, INDEX)), sign.label + suffix);
    }
  }
});
