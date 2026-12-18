// Produce a printable offline workbook from the same ordered cues as the filming app.
// Run after make_recording_guide.py. Never embed videos, signer identifiers, or landmark data.
import { readFileSync, writeFileSync } from "node:fs";
import { decodeForm, signSteps } from "../../../web/src/sign/guideDraw.js";

const src = new URL("../../../web/record-assets/huong-dan-quay.json", import.meta.url);
const out = new URL("../../../docs/sign_basic/SO_TAY_QUAY_KI_HIEU.html", import.meta.url);
const template = new URL("recording_manual.html", import.meta.url);
const data = JSON.parse(readFileSync(src, "utf8"));
const rows = [];
for (const [lang, pack] of Object.entries(data.packs)) {
  for (const [index, s] of pack.signs.entries()) {
    const video = !!s.recording;
    const source = video ? "video" : s.forms.length ? "motion" : "text";
    const variants = video || s.note ? [s.forms[0]] : s.forms;
    const forms = variants.map((f) => {
      const { steps } = signSteps(s, f, video);
      if (!steps.length) throw new Error("Missing guide for " + s.label);
      const frames = source === "motion" ? decodeForm(f).fr : [];
      const sparse = frames.length > 0 && frames.filter((fr) => fr.hands[0]).length < 4;
      return { steps, sparse, src: source === "motion" ? f.src : undefined };
    });
    rows.push({
      lang, num: index + 1, label: s.label, vi: s.vi, en: s.en, cat: s.cat,
      source, forms, mark: s.mark?.how, reference: s.reference,
    });
  }
}
const json = JSON.stringify({ cats: data.cats, rows }).replaceAll("<", "\\u003c");
const html = readFileSync(template, "utf8").replace("/*DATA*/", () => json);
if (process.argv.includes("--check")) {
  if (html !== readFileSync(out, "utf8")) throw new Error("Regenerate the filming workbook");
} else {
  writeFileSync(out, html);
}
console.log(rows.length, "signs", Buffer.byteLength(html), "bytes");
