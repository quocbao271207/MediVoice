// Reviewed translations of bare emergency phrases (emergency_translations.json, the
// Vietnamese <-> English part of MediVoice's configs/emergency_translations.json).
//
// A phrase said on its own ("Lịm đi.", "Seizing.") is too short for the translation model,
// which has answered such phrases with wrong sentences. When the WHOLE utterance is one of the
// phrases of emergency_terms.json, the reviewed wording is used instead. Only exact
// whole-utterance matches count (NFKC, lower case, single spaces, final punctuation dropped);
// a question ("Khó thở?") is never replaced: it asks, it does not report.
import TABLE from "./emergency_translations.json" with { type: "json" };

const TRAILING = /[\s.,!;:。！，、…~]+$/u;
const QUESTION = /[?？]\s*[\s.!。！…~]*$/u;

export function normalizePhrase(text: string): string {
  return text.normalize("NFKC").toLowerCase().trim().replace(/\s+/gu, " ").replace(TRAILING, "");
}

const sections = new Map<string, Map<string, string>>();
for (const [direction, entries] of Object.entries((TABLE as { pairs: Record<string, Record<string, string>> }).pairs)) {
  const section = new Map<string, string>();
  for (const [phrase, translation] of Object.entries(entries)) section.set(normalizePhrase(phrase), translation);
  sections.set(direction, section);
}

/** The reviewed translation when `text` is exactly one bare emergency phrase, else null. */
export function reviewedEmergencyPhrase(text: string, from: string, to: string): string | null {
  if (typeof text !== "string" || QUESTION.test(text)) return null;
  const key = normalizePhrase(text);
  if (!key) return null;
  return sections.get(`${from}_to_${to}`)?.get(key) ?? null;
}
