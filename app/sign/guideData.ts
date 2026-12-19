import type { GuideSign } from "./guideDraw.js";
import { guideCats, guides } from "./guides.ts";

export interface GuidePack {
  signs: GuideSign[];
}

export interface GuideData {
  packs: Record<string, GuidePack>;
  cats: { id: string; vi: string; en: string }[];
}

export async function loadGuidePack(lang: string): Promise<{ signs: GuideSign[] }> {
  if (lang !== "vsl") throw new Error("Bản web chỉ hỗ trợ bộ hướng dẫn VSL.");
  return {
    signs: guides.vsl.map(({ label, vi, en, how, recording }) => ({
      label, vi, en, cue: how, recording, cat: "", forms: [],
    })),
  };
}

/** Labels, glosses and categories of the 131 VSL signs for Chữ → Kí. Built from guides.ts:
 *  the web build has no guide page to read, so nothing is fetched. */
export async function loadGuideData(): Promise<GuideData> {
  return {
    packs: {
      vsl: {
        signs: guides.vsl.map(({ label, cat, vi, en, how, recording }) => ({
          label, cat, vi, en, cue: how, recording, forms: [],
        })),
      },
    },
    cats: guideCats.map((c) => ({ ...c })),
  };
}
