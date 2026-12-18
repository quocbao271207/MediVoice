// The sign-language model the app uses, and one shared cache of loaded ones.
import { useSyncExternalStore } from "react";
import type { Lang } from "./lexicon.ts";
import { type ModelMeta, NeuralRecognizer } from "./neural.ts";

/** On-disk names are stable across Windows, Android and the board. */
type SignModelId = "vsl_basic" | "asl_basic";

export function signModelId(pack: string): SignModelId {
  if (pack === "vsl") return "vsl_basic";
  if (pack === "asl") return "asl_basic";
  throw new Error("Không hỗ trợ ngôn ngữ kí hiệu này.");
}

const listeners = new Set<() => void>();
const notify = () => listeners.forEach((f) => f());
const subscribe = (f: () => void) => {
  listeners.add(f);
  return () => {
    listeners.delete(f);
  };
};

// ------------------------------------------------------------------ loaded models
const cache = new Map<string, Promise<NeuralRecognizer | null>>();
let loadedIds: readonly string[] = [];

/** One recognizer per model and spoken language, created once and kept for the session. */
export function loadModel(id: SignModelId, lang: Lang): Promise<NeuralRecognizer | null> {
  const key = `${id}:${lang}`;
  let p = cache.get(key);
  if (!p) {
    p = NeuralRecognizer.load(id, lang).then(
      (m) => {
        if (!m) cache.delete(key);
        else if (!loadedIds.includes(id)) {
          loadedIds = [...loadedIds, id];
          notify();
        }
        return m;
      },
      (e: unknown) => {
        cache.delete(key);
        throw e;
      },
    );
    cache.set(key, p);
  }
  return p;
}

/** Ids of the models loaded so far (re-renders when one finishes loading). */
export function useLoadedModels(): readonly string[] {
  return useSyncExternalStore(subscribe, () => loadedIds);
}

/** A model's metadata (labels, test accuracy) without loading the model itself. */
export async function modelMeta(id: SignModelId): Promise<ModelMeta | null> {
  try {
    const r = await fetch(`/api/sign/assets/model/${id}.json`, { cache: "no-store" });
    const meta = r.ok ? ((await r.json()) as ModelMeta) : null;
    return meta?.pack === id && Array.isArray(meta.labels) && meta.labels.every((l) => typeof l === "string") ? meta : null;
  } catch {
    return null;
  }
}
