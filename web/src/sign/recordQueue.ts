// Progress distinguishes approved clips from raw takes. A raw take never becomes a public sample automatically.
import { recordingId, type GuideSign } from "./guideDraw.js";
import { normalizeSearch } from "./reverse.ts";

export type QueueFilter = "pending" | "recorded" | "published" | "all";

export function recordingQueue(signs: GuideSign[], counts: Record<string, number>, published: ReadonlySet<string>) {
  return signs.map((sign, index) => {
    const label = sign.label.normalize("NFC");
    const recorded = counts[label] ?? 0;
    const hasVideo = !!recordingId(sign) || published.has(label);
    return {
      sign, index, recorded, hasVideo,
      pending: !hasVideo && !recorded,
      search: normalizeSearch([label, sign.vi, sign.en].join(" ")),
    };
  });
}

export type RecordingQueue = ReturnType<typeof recordingQueue>;

export function filterRecordings(queue: RecordingQueue, filter: QueueFilter, category: string, query: string): RecordingQueue {
  const key = normalizeSearch(query);
  return queue.filter((row) =>
    (!category || row.sign.cat === category) &&
    (!key || row.search.includes(key)) &&
    (filter === "all" || (filter === "pending" && row.pending) ||
      (filter === "recorded" && row.recorded > 0) || (filter === "published" && row.hasVideo)),
  );
}

/** Continue in the selected category, wrapping once, never selecting the current label. */
export function nextRecording(queue: RecordingQueue, current: number, category: string) {
  const pending = queue.filter((row) => row.index !== current && row.pending && (!category || row.sign.cat === category));
  return pending.find((row) => row.index > current) ?? pending[0];
}
