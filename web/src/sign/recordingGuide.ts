// The full playback/recording vocabulary is independent of the classifier's label set.
import type { GuideData } from "./guideData.ts";

let pending: Promise<GuideData> | null = null;

export function loadRecordingGuide(): Promise<GuideData> {
  pending ??= fetch(import.meta.env.DEV ? "/record-assets/huong-dan-quay.json" : "/huong-dan-quay.json", { cache: "no-cache" })
    .then(async (r) => {
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const data = (await r.json()) as GuideData;
      if (!Array.isArray(data?.cats) || !["vsl", "asl"].every((id) => data.packs?.[id]?.signs?.length)) {
        throw new Error("Thiếu danh mục hướng dẫn quay.");
      }
      return data;
    })
    .catch((error: unknown) => {
      pending = null;
      throw error;
    });
  return pending;
}
