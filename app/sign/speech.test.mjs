// From the repository root after node tools/build-app.mjs: node --test .stage/src/sign/speech.test.mjs
// The recorded clips for the Đọc button of Kí hiệu (public/assets/sign-speech.json) against the
// sentences the screen composes today. No network, no browser, no model.
// The engine side (lookup, fallback order, every clip reachable) is in tests/speak.test.mjs.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { LANGS, key, modelLabels, signSentences } from "../../../tools/sign-sentences.mjs";

const table = JSON.parse(readFileSync("./public/assets/sign-speech.json", "utf8"));
const labels = modelLabels();
const now = signSentences(labels);

test("every label of the VSL model gives a card with a Vietnamese and an English text", () => {
  const single = now.drafts.filter((d) => d.group === "one sign");
  assert.equal(labels.length, 131);
  assert.equal(single.length, labels.length);
  for (const draft of single) {
    assert.ok(draft.vi, "Vietnamese text");
    assert.ok(draft.en, `English text for ${draft.vi} without the translation model`);
  }
  // One sign, a curated sentence, a time word before it, and a duration after a symptom.
  const expected = {
    vi: ["Bác sĩ.", "5.", "Đ.", "Tôi bị sốt.", "Cấp cứu!", "Hôm nay, tôi bị sốt.", "Tôi bị ho (đã 3 ngày)."],
    en: ["doctor", "5.", "Đ.", "I have a fever.", "Emergency!", "Today, I have a fever.", "I have a cough (for 3 days)."],
  };
  for (const lang of LANGS) {
    for (const text of expected[lang]) assert.ok(now[lang].includes(text), `${lang}: ${text}`);
    assert.equal(new Set(now[lang].map(key)).size, now[lang].length, `${lang}: one entry per sentence`);
  }
});

test("the recorded clips cover the sentences the sign screen composes", (t) => {
  for (const lang of LANGS) {
    const recorded = new Set(table.text[lang].map(key));
    const composed = new Set(now[lang].map(key));
    const missing = now[lang].filter((text) => !recorded.has(key(text)));
    const unused = table.text[lang].filter((text) => !composed.has(key(text)));
    t.diagnostic(`${lang}: ${now[lang].length - missing.length} of ${now[lang].length} sentences have a clip`);
    if (missing.length) t.diagnostic(`${lang} without a clip (device voice only): ${missing.join(" | ")}`);
    if (unused.length) t.diagnostic(`${lang} clips the screen no longer asks for: ${unused.join(" | ")}`);
    // A reworded gloss only loses its own clip (the lookup is by the sentence itself), so a few
    // may be missing until the pack is rebuilt. More than that means the list or the pack is off.
    assert.ok(
      missing.length <= now[lang].length / 10,
      `${lang}: ${missing.length} sentences have no clip. Rebuild with tools/build_sign_speech.py (see README).`,
    );
  }
});
