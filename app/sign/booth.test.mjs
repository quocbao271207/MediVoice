// From the repository root after npm run bundle: node --test .stage/src/sign/booth.test.mjs
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { signRequest, clearSignData } from "../signLocal.ts";
import { loadGuidePack } from "./guideData.ts";
import { loadModel, modelMeta } from "./models.ts";
import { practiceSigns } from "./practice.ts";
import { performSign, randomSigner, rng } from "./synth.ts";

const weights = (file) => readFile("./public/api/sign/assets/model/" + file);
const base = "/api/sign/templates/vsl";

test("templates stay in RAM, validate landmarks, isolate copies and support deletion and reset", async (t) => {
  const requests = t.mock.method(globalThis, "fetch", () => { throw new Error("Unexpected HTTP request"); });
  const template = {
    concept: "g:Tôi", signer: "private", kind: "sign", id: "example1",
    frames: [{ hands: [{ side: "R", lm: Array.from({ length: 21 }, () => [0, 1, 0]) }] }],
  };
  const saved = await signRequest(base, { template });
  assert.deepEqual(saved.ids, ["example1"]);
  const copy = await signRequest(base);
  assert.equal(copy.templates[0].signer, "");
  copy.templates[0].frames[0].hands[0].lm[0][0] = 4;
  assert.equal((await signRequest(base)).templates[0].frames[0].hands[0].lm[0][0], 0);
  assert.deepEqual((await signRequest("/api/sign/templates/asl")).templates, []);
  const { skipped_invalid, count } = await signRequest(base + "/import", {
    templates: [{ ...template, frames: [{ t: NaN }] }, template],
  });
  assert.equal(skipped_invalid, 1);
  assert.equal(count, 1);
  await assert.rejects(signRequest(base, { template: { ...template, frames: [] } }));
  await signRequest(base + "/delete", { id: saved.ids[0] });
  assert.equal((await signRequest(base)).templates.length, 0);
  await signRequest(base, { template });
  assert.equal((await signRequest(base + "/clear", { concept: template.concept })).removed, 1);
  await signRequest(base, { template });
  clearSignData();
  assert.equal((await signRequest(base)).templates.length, 0);
  assert.equal(await signRequest("/api/sign/recordings"), undefined);
  assert.equal(requests.mock.callCount(), 0);
});

test("the whole practice vocabulary is available before loading weights, including local-only ASL", async (t) => {
  const requested = [];
  let corrupt = true;
  t.mock.method(globalThis, "fetch", async (path) => {
    assert.match(path, /^\/api\/sign\/assets\/model\/(vsl|asl)_basic\.(json|onnx)(\?v=[a-f0-9]+)?$/);
    const name = path.split("?")[0].split("/").pop();
    requested.push(name);
    const bytes = await weights(name);
    if (name.endsWith(".onnx")) return new Response(bytes);
    const meta = JSON.parse(bytes);
    if (corrupt) meta.labels.reverse();
    return Response.json({ ...meta, available: meta.pack === "vsl_basic" });
  });
  assert.equal(await modelMeta("asl_basic"), null);
  corrupt = false;
  for (const [pack, count] of [["vsl", 131], ["asl", 157]]) {
    const { labels } = await modelMeta(pack + "_basic");
    const { signs } = await loadGuidePack(pack);
    assert.equal(labels.length, count);
    assert.deepEqual(practiceSigns(signs, labels).map(s => s.label).sort(), [...labels].sort());
    assert.ok(signs.every(s => s.cue && !s.recording && !s.forms.length));
  }
  assert.deepEqual((await signRequest("/api/sign/status")).models, ["vsl_basic"]);
  await assert.rejects(loadModel("asl_basic", "en"), /Web chưa có mô hình/);
  const bytes = await weights("asl_basic.onnx");
  await assert.rejects(loadModel("asl_basic", "en", new File([new Uint8Array(bytes.length)], "bad.onnx")), /Cần đúng tệp/);
  assert.ok(requested.every(n => n.endsWith(".json")));
  const asl = await loadModel("asl_basic", "en", new File([bytes], "asl_basic.onnx"));
  const vsl = await loadModel("vsl_basic", "vi");
  assert.equal(asl.size, 157);
  assert.equal(vsl.size, 131);
  assert.equal(await loadModel("vsl_basic", "vi"), vsl);
  assert.deepEqual(requested.filter(n => n.endsWith(".onnx")), ["vsl_basic.onnx"]);
  // Exercise both real ONNX models with repeatable synthetic motion. No target gloss is implied.
  const signer = randomSigner(rng(211));
  const frames = performSign({
    shape: "OPEN5", endShape: "B", orient: "palmOutUp", loc: "neutral", move: "arc", hands: "sym",
  }, signer, 42);
  const noHands = frames.map(frame => ({ ...frame, hands: [] }));
  for (const model of [vsl, asl]) {
    const result = await model.classify(frames);
    assert.equal(result.nbest.length, 6);
    assert.ok(result.nbest.every(c => Number.isFinite(c.p) && c.p >= 0 && c.p <= 1));
    assert.ok(result.nbest.every((c, i, all) => !i || all[i - 1].p >= c.p));
    const empty = await model.classify(noHands);
    assert.equal(empty.rejected, true);
    assert.deepEqual(empty.nbest, []);
  }
});

test("single signs, spelled names and digits retain their checked meaning", async () => {
  const { signTranslation } = await import("./signTranslation.ts");
  const { compose } = await import("./compose.ts");
  const token = (concept) => ({kind: "sign", concept, alts: [], uncertain: false});
  const render = (items, lang = "en", pack = "vsl") => signTranslation(items, pack, lang, compose(items, lang));
  assert.equal(render([token("g:Năm")]), "year");
  assert.equal(render([token("g:Năm")], "zh"), null);
  assert.equal(render([token("g:Năm"), token("g:Năm")]), null);
  assert.match(render([{kind: "word", text: "An"}]), /^An\.?$/);
  assert.match(render([{kind: "number", n: 5}]), /^5\.?$/);
  const { guides } = await import("./guides.ts");
  for (const [pack, lang] of [["vsl","en"], ["asl","vi"]]) {
    for (const row of guides[pack]) {
      assert.equal(render([token("g:" + row.label)], lang, pack), row[lang]);
    }
  }
});
