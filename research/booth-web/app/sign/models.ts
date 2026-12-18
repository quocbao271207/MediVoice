// v2.1.1 has one fixed output order and one weight file for each spoken language.
// A local file follows the same checks as a download and never leaves the tab.
import { useSyncExternalStore } from "react";
import type { Lang } from "./lexicon.ts";
import { type ModelMeta, NeuralRecognizer } from "./neural.ts";

const BASE = "/api/sign/assets";
const releases = {
  vsl_basic: {
    lang: "vi", labels: 131, bytes: 4501993,
    weights: "b3a8b37314dd3770ae25ae673db288177a8ee71c33d457cd96396ac7a40337e5",
    order: "d1c90d0b94a90002043b4a0e736bb8bfd267f9891368ae33f3eddf318de784d4",
  },
  asl_basic: {
    lang: "en", labels: 157, bytes: 4555449,
    weights: "4f1b0f474d0019895bd10a42053e353370a5f58e8de5600d333b57303d702572",
    order: "26dfd29a0ccbee207f8a29c052ac05047c672144bf6fbed6f2eaa804417eb3b4",
  },
} as const;
export type SignModelId = keyof typeof releases;
type WebMeta = ModelMeta & { available?: boolean };
export class SignModelError extends Error {}

export function signModelId(pack: string): SignModelId {
  if (pack === "vsl") return "vsl_basic";
  if (pack === "asl") return "asl_basic";
  throw new Error("Không hỗ trợ ngôn ngữ kí hiệu này.");
}

const listeners = new Set<() => void>();
const subscribe = (f: () => void) => {
  listeners.add(f);
  return () => { listeners.delete(f); };
};

const metadata = new Map<SignModelId, Promise<WebMeta | null>>();
const cache = new Map<SignModelId, Promise<NeuralRecognizer>>();
let loadedIds: readonly SignModelId[] = [];
export function useLoadedModels(): readonly SignModelId[] {
  return useSyncExternalStore(subscribe, () => loadedIds);
}

export async function sha256(bytes: ArrayBuffer): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), (n) => n.toString(16).padStart(2, "0")).join("");
}

async function readMeta(id: SignModelId): Promise<WebMeta | null> {
  const r = await fetch(`${BASE}/model/${id}.json`, { cache: "no-cache", credentials: "omit" });
  if (!r.ok) return null;
  const meta: WebMeta = await r.json();
  const expected = releases[id];
  if (meta?.pack !== id || meta.input !== "v1" || meta.sha !== expected.weights.slice(0, 16) ||
      !Array.isArray(meta.labels) || meta.labels.length !== expected.labels ||
      !Number.isFinite(meta.temperature) || meta.temperature <= 0 ||
      !Number.isFinite(meta.reject) || meta.reject <= 0 || meta.reject > 1 ||
      (meta.available !== undefined && typeof meta.available !== "boolean")) return null;
  const order = await sha256(new TextEncoder().encode(JSON.stringify(meta.labels)).buffer);
  return order === expected.order ? meta : null;
}

// Only small label files are needed to browse the vocabulary or open Settings.
export function modelMeta(id: SignModelId): Promise<WebMeta | null> {
  let pending = metadata.get(id);
  if (!pending) {
    pending = readMeta(id).catch(() => null).then((meta) => {
      if (!meta) metadata.delete(id);
      return meta;
    });
    metadata.set(id, pending);
  }
  return pending;
}

export async function availableModels(): Promise<SignModelId[]> {
  const ids = Object.keys(releases) as SignModelId[];
  const meta = await Promise.all(ids.map(modelMeta));
  return ids.filter((id, i) => loadedIds.includes(id) || (meta[i] && meta[i].available !== false));
}

async function createRecognizer(id: SignModelId, file?: File): Promise<NeuralRecognizer> {
  const meta = await modelMeta(id);
  if (!meta) throw new SignModelError("Không đọc được bộ nhãn v2.1.1. Kiểm tra kết nối và thử lại.");
  const expected = releases[id];
  const mismatch = `Cần đúng tệp ${id}.onnx trong models/sign của bản cài v2.1.1.`;
  let bytes: ArrayBuffer;
  if (file) {
    if (file.size !== expected.bytes) throw new SignModelError(mismatch);
    bytes = await file.arrayBuffer();
  } else {
    const missing = `Web chưa có mô hình ${id}. Chọn tệp từ bản cài để dùng trên máy này.`;
    if (meta.available === false) throw new SignModelError(missing);
    const r = await fetch(`${BASE}/model/${id}.onnx?v=${meta.sha}`, { credentials: "omit" });
    if (!r.ok) {
      if (r.status === 404) meta.available = false;
      throw new SignModelError(r.status === 404 ? missing : "Không tải được mô hình kí hiệu. Hãy thử lại.");
    }
    bytes = await r.arrayBuffer();
  }
  if (bytes.byteLength !== expected.bytes || await sha256(bytes) !== expected.weights) throw new SignModelError(mismatch);

  const ort = await import("onnxruntime-web/wasm");
  if (typeof location !== "undefined") ort.env.wasm.wasmPaths = new URL(`${BASE}/ort/`, location.origin).href;
  ort.env.wasm.numThreads = 1;
  const session = await ort.InferenceSession.create(new Uint8Array(bytes), { executionProviders: ["wasm"] });
  return NeuralRecognizer.fromSession(ort, session, meta, expected.lang);
}

export function loadModel(id: SignModelId, lang: Lang, file?: File): Promise<NeuralRecognizer> {
  if (releases[id].lang !== lang) return Promise.reject(new Error("Bộ nhãn không khớp ngôn ngữ."));
  let pending = cache.get(id);
  if (!pending) {
    pending = createRecognizer(id, file).then((model) => {
      loadedIds = [...loadedIds, id];
      listeners.forEach((f) => f());
      return model;
    }, (error: unknown) => {
      cache.delete(id);
      throw error;
    });
    cache.set(id, pending);
  }
  return pending;
}
