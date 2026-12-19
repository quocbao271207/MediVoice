import type { GuideSign } from "./guideDraw.js";
import { guides } from "./guides.ts";

export async function loadGuidePack(lang: string): Promise<{ signs: GuideSign[] }> {
  if (lang !== "vsl") throw new Error("Bản web chỉ hỗ trợ bộ hướng dẫn VSL.");
  return {
    signs: guides.vsl.map(({ label, vi, en, how }) => ({
      label, vi, en, cue: how, cat: "", forms: [],
    })),
  };
}
