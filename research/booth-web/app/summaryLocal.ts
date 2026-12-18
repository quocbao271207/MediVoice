import qrcode from "qrcode-generator";
import type { SumItem } from "./clinical/Summary";
import { readSession } from "./runtime";

const encoder = new TextEncoder();
qrcode.stringToBytes = (text: string) => Array.from(encoder.encode(text));
const maxBytes = 680;
const title = { vi: "Hội thoại", en: "Conversation", zh: "对话", ko: "대화" };
const notice = { vi: "Bản thử, cần đối chiếu.", en: "Demo only. Verify with the speaker.", zh: "仅限演示。", ko: "시연용입니다." };

// Only encode selected lines, never a patient name, URL or server-side record.
function makeQr(items: SumItem[], langs: string[]) {
  const chunks: string[] = [];
  for (const item of items) {
    if (!item.include) continue;
    const content = item.summary ?? item.text;
    const text = langs.map(lang => lang.toUpperCase() + " " + (content[lang] || "")).join("\n");
    const last = chunks.length - 1;
    if (last >= 0 && encoder.encode(chunks[last] + "\n\n" + text).length <= maxBytes) {
      chunks[last] += "\n\n" + text;
    } else {
      let chunk = "", length = 0;
      for (const c of text) {
        const size = encoder.encode(c).length;
        if (length + size > maxBytes) {
          chunks.push(chunk);
          length = 0;
          chunk = "";
        }
        chunk += c;
        length += size;
      }
      if (chunk) chunks.push(chunk);
    }
  }
  const parts = chunks.map((text, i) => {
    const qr = qrcode(0, "M");
    qr.addData(text, "Byte");
    qr.make();
    const modules = qr.getModuleCount();
    return {
      index: i + 1, total: chunks.length, text, modules, ecc: "M",
      bytes: encoder.encode(text).length, version: (modules - 17) / 4,
      svg: qr.createSvgTag({ scalable: true, cellSize: 2, margin: 8 }),
    };
  });
  return { parts, library: "qrcode-generator", omitted_note: "", max_bytes: maxBytes,
    total_bytes: parts.reduce((n, p) => n + p.bytes, 0) };
}

export function summaryRequest(path: string, body?: unknown) {
  const { snap, history } = readSession();
  const url = new URL(path, location.origin);
  if (url.pathname === "/api/summary/qr") {
    const { items, meta } = body as { items: SumItem[]; meta: { langs: string[] } };
    return makeQr(items, meta.langs);
  }
  const after = Number(url.searchParams.get("after") ?? 0);
  const upto = Number(url.searchParams.get("upto") ?? Infinity);
  const turns = history.filter(t => t.request_id > after && t.request_id <= upto);
  const langs = snap.pair.split("-");
  const selected = turns.filter(t => langs.includes(t.source_lang) && langs.includes(t.target_lang));
  const items: SumItem[] = [];
  const excluded = [];
  for (const [i, turn] of selected.entries()) {
    const common = { turn: turn.request_id, no: i + 1, time: turn.time, spoken_lang: turn.source_lang };
    if (!turn.translated_text || turn.kind === "blocked" || turn.kind === "error") {
      excluded.push({ ...common, source_text: turn.source_text });
      continue;
    }
    items.push({ ...common, id: "t-" + turn.request_id, section: "conversation", include: true,
      kind: turn.kind, check: [], notes: turn.reasons, tag: "", summary: null, emergency: "",
      text: { [turn.source_lang]: turn.source_text, [turn.target_lang]: turn.translated_text } });
  }
  const now = new Date();
  return {
    title, notice, pair: snap.pair, langs, date: now.toLocaleDateString("vi-VN"),
    created: now.toTimeString().slice(0, 5), time_from: selected[0]?.time ?? "", time_to: selected.at(-1)?.time ?? "",
    turn_count: selected.length, used_turns: items.length, sections: [{ id: "conversation", title, items }],
    excluded, other_pair_turns: turns.length - selected.length, method: "verbatim", fake: false, qr: makeQr(items, langs),
  };
}
