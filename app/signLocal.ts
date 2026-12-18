import { availableModels } from "./sign/models.ts";
import type { SignStatus } from "./sign/store.ts";
import type { FrameObs, SignTemplate } from "./sign/types.ts";

// Only landmark coordinates enter this store. Discard imported signer names, camera
// metadata and arbitrary extra fields. No persistence, recordings or HTTP writes.
const packs = new Map<string, SignTemplate[]>();
const MAX_TEMPLATES = 6000;
const MAX_FRAMES = 160;

export function clearSignData() {
  packs.clear();
}
if (typeof window !== "undefined") {
  window.addEventListener("booth-reset", clearSignData);
  window.addEventListener("pagehide", clearSignData);
}

function invalid(): never {
  throw new Error("Mẫu kí hiệu không hợp lệ.");
}

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown> : invalid();
}

function number(value: unknown): number {
  return typeof value === "number" && Number.isFinite(value) ? value : invalid();
}

function points(value: unknown, hand: boolean): number[][] {
  if (!Array.isArray(value) || (hand ? value.length !== 21 : !value.length || value.length > 33)) invalid();
  return value.map((pt) => {
    if (!Array.isArray(pt) || (pt.length !== 3 && (hand || pt.length !== 2))) invalid();
    return pt.map(number);
  });
}

function frame(value: unknown): FrameObs {
  const f = record(value);
  const w = number(f.w ?? 640), h = number(f.h ?? 480);
  const hands = f.hands ?? [];
  if (w <= 0 || h <= 0 || !Array.isArray(hands) || hands.length > 2) invalid();
  return {
    w, h, t: number(f.t ?? 0),
    hands: hands.map((hand) => {
      const { side, score, lm } = record(hand);
      if (side !== "L" && side !== "R") invalid();
      return { side, score: number(score ?? 1), lm: points(lm, true) };
    }),
    pose: f.pose == null ? null : points(f.pose, false),
  };
}

function cleanTemplate(value: unknown): SignTemplate {
  const { id, concept, kind = "sign", dominant, source, created, frames } = record(value);
  if (typeof concept !== "string" || !/^[\p{L}\p{M}\d_.: -]{1,64}$/u.test(concept) || !concept.trim()) invalid();
  if (kind !== "sign" && kind !== "letter" && kind !== "number") invalid();
  if (!Array.isArray(frames) || !frames.length || frames.length > MAX_FRAMES) invalid();
  return {
    id: typeof id === "string" && /^[\w-]{6,40}$/.test(id) ? id : crypto.randomUUID(),
    concept, kind, dominant: dominant === "L" ? "L" : "R",
    source: source === "correction" || source === "import" || source === "synthetic" ? source : "record",
    signer: "", created: number(created ?? Date.now()), frames: frames.map(frame),
  };
}

export async function signRequest(path: string, body?: unknown): Promise<unknown> {
  const endpoint = path.split("?")[0];
  if (endpoint === "/api/sign/status" && body === undefined) {
    const models = await availableModels();
    const missing = ["vsl_basic", "asl_basic"].filter(id => !models.some(m => m === id));
    return {
      ok: models.length > 0, missing, pose: true, models, fake: false,
      packs: Object.fromEntries(Array.from(packs, ([pack, rows]) => [pack, rows.length])),
      message: missing.length ? "Một số mô hình cần chọn từ bản cài v2.1.1." : "",
    } satisfies SignStatus;
  }
  const match = /^\/api\/sign\/templates\/(vsl|asl)(?:\/(clear|import|export|delete))?$/.exec(endpoint);
  if (!match) return undefined;
  const [, pack, action] = match;
  const items = packs.get(pack) ?? [];
  if (body === undefined) {
    if (action && action !== "export") return undefined;
    const data = { pack, templates: structuredClone(items) };
    return action === "export" ? { format: "medivoice-sign-templates", version: 1, ...data } : data;
  }
  const input = Array.isArray(body) ? { templates: body } : record(body);
  if (input.pack != null && input.pack !== pack) invalid();
  if (action === "clear" || action === "delete") {
    if (action === "delete" && typeof input.id !== "string") invalid();
    if (action === "clear" && input.concept !== undefined && typeof input.concept !== "string") invalid();
    const rows = items.filter(t => action === "delete" ? t.id !== input.id : input.concept && t.concept !== input.concept);
    if (action === "delete" && rows.length === items.length) throw new Error("Không tìm thấy mẫu kí hiệu.");
    packs.set(pack, rows);
    return { ok: true, removed: items.length - rows.length, count: rows.length };
  }
  if (action === "export") return undefined;

  const importing = action === "import";
  const raw = input.templates ?? (importing ? null : [input.template]);
  if (!Array.isArray(raw) || !raw.length || raw.length > (importing ? MAX_TEMPLATES : 200)) invalid();
  const rows = importing && input.replace === true ? [] : [...items];
  const seen = new Set(rows.map(t => t.id));
  const ids: string[] = [];
  let skipped_invalid = 0;
  for (const value of raw) {
    let t: SignTemplate;
    try {
      t = cleanTemplate(value);
    } catch (error) {
      if (!importing) throw error;
      skipped_invalid++;
      continue;
    }
    if (seen.has(t.id)) {
      if (importing) continue;
      t.id = crypto.randomUUID();
    }
    if (rows.length >= MAX_TEMPLATES) throw new Error("Đã đủ mẫu kí hiệu trong phiên này.");
    seen.add(t.id);
    ids.push(t.id);
    rows.push(t);
  }
  // An invalid replacement file must leave the current tab's examples intact.
  if (ids.length) packs.set(pack, rows);
  return { ok: true, ids, added: ids.length, skipped_invalid, count: packs.get(pack)?.length ?? 0 };
}
