// api.ts dispatches all these operations to signRequest in the current tab.

import { get, post } from "../api";
import { compactFrames } from "./text.ts";
import type { FrameObs, SignTemplate, TemplateKind } from "./types.ts";

export interface SignStatus {
  ok: boolean;
  missing: string[];
  pose: boolean;
  /** Sign languages with a loaded model or a matching weight file offered on this site. */
  models?: string[];
  packs: Record<string, number>;
  fake: boolean;
  message: string;
}

export const signStatus = () => get<SignStatus>("/api/sign/status");

export async function loadTemplates(pack: string): Promise<SignTemplate[]> {
  const r = await get<{ templates: SignTemplate[] }>(`/api/sign/templates/${pack}`);
  return r.templates ?? [];
}

export async function saveTemplate(
  pack: string,
  t: { concept: string; kind: TemplateKind; dominant: "L" | "R"; source: SignTemplate["source"]; frames: FrameObs[] },
): Promise<string> {
  const body = { template: { ...t, signer: "", created: Date.now(), frames: compactFrames(t.frames) } };
  const r = await post<{ ids: string[] }>(`/api/sign/templates/${pack}`, body);
  return r.ids[0];
}

export async function deleteTemplate(pack: string, id: string): Promise<void> {
  await post(`/api/sign/templates/${pack}/delete`, { id });
}

export const clearTemplates = (pack: string, concept?: string) =>
  post<{ removed: number }>(`/api/sign/templates/${pack}/clear`, concept ? { concept } : {});

export const importTemplates = (pack: string, data: unknown, replace = false) =>
  post<{ added: number; skipped_invalid: number; count: number }>(`/api/sign/templates/${pack}/import`, {
    ...(typeof data === "object" && data && !Array.isArray(data) ? data : { templates: data }),
    replace,
  });

export const exportTemplates = (pack: string) => get<{ pack: string; templates: SignTemplate[] }>(`/api/sign/templates/${pack}/export`);
