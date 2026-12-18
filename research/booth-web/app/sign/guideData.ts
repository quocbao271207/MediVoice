import type { GuideSign } from "./guideDraw.js";
import { guides } from "./guides.ts";
import { sha256 } from "./models.ts";

interface GuideData {
  packs: Record<string, { signs: GuideSign[] }>;
}

export async function loadGuidePack(lang: string): Promise<{ signs: GuideSign[] }> {
  if (lang !== "vsl" && lang !== "asl") throw new Error("Chưa có bộ hướng dẫn này.");
  return {
    signs: guides[lang].map(({ label, vi, en, how }) => ({
      label, vi, en, cue: how, cat: "", forms: [],
    })),
  };
}

export function guideDataFromPage(html: string): GuideData {
  const marker = "const DATA = ";
  const start = html.indexOf(marker);
  const end = html.indexOf("</script>", start);
  if (start < 0 || end < 0) throw new Error("Không tìm thấy dữ liệu hướng dẫn.");
  const data = JSON.parse(html.slice(start + marker.length, end).trim().replace(/;$/, "")) as GuideData;
  if (!data?.packs) throw new Error("Tệp không có bộ hướng dẫn.");
  return data;
}

// The optional installer guide is read as data only. Never render its HTML, run a
// script, pass a video id to PracticeVideoBox or request a sign-specific resource.
export async function localForms(file: File): Promise<Record<string, Map<string, GuideSign["forms"]>>> {
  const invalid = new Error("Hãy chọn huong-dan-ki-hieu.html trong web/public của bản cài v2.1.1.");
  if (file.size !== 1571842) throw invalid;
  const bytes = await file.arrayBuffer();
  if (await sha256(bytes) !== "f24ff5dfb23bbf561c63e7afae8a0933d92692a56d63ffa430cd4097696b50ca") throw invalid;
  const { packs } = guideDataFromPage(new TextDecoder().decode(bytes));
  return Object.fromEntries(["vsl", "asl"].map(id => [
    id, new Map(packs[id].signs.map(({ label, forms }) => [label, forms])),
  ]));
}
