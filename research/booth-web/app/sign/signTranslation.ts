import type { Token, Composed } from "./compose.ts";
import { CONCEPT, type Lang } from "./lexicon.ts";
import { guides } from "./guides.ts";

// A single label has a checked meaning. Keep names and digits out of sentence MT.
export function signTranslation(items: Token[], pack: string, out: Lang, target: Composed): string | null {
  if (target.method === "phrase" || items.every(t => t.kind === "number" || t.kind === "word")) return target.text;
  const item = items[0];
  if (items.length !== 1 || item.kind !== "sign") return null;
  const known = CONCEPT[item.concept]?.m[out];
  if (known) return known;
  if ((out !== "vi" && out !== "en") || (pack !== "vsl" && pack !== "asl") || !item.concept.startsWith("g:")) return null;
  const label = item.concept.slice(2).normalize("NFC");
  return guides[pack].find(row => row.label.normalize("NFC") === label)?.[out] || null;
}
