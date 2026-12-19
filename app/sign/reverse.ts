// Chữ → Kí (text to sign) for the web build: pure TypeScript with no DOM/React deps.
// Matches typed or spoken Vietnamese text, digits, letters and curated phrases to the recorded
// VSL videos in /ki-hieu-vsl/ (131 core signs + 47 additions), with tone-preserving Vietnamese
// fingerspelling for unknown words and accent-insensitive search.
//
// Web differences from the installed app: the catalogue is bundled (no fetch, so a missing file
// can never be cached as a 404), every media URL is absolute, there is no /api/sign/videos and
// no guide page, and only VSL exists.

import coreIndexJson from "./data/index.json" with { type: "json" };
import extraManifestJson from "./data/extra.json" with { type: "json" };
import { loadGuideData, type GuideData } from "./guideData.ts";

/** Where the sign videos and stills are served from (site root, not /app/). */
export const SIGN_MEDIA_BASE = "/ki-hieu-vsl";

export interface SignVideoCategory {
  id: string;
  vi: string;
  en: string;
}

export interface SignVideoItem {
  id: string;
  label: string;
  cat: string;
  kind: "letter" | "number" | "word";
  videoUrl: string;
  posterUrl: string | null;
  endPosterUrl?: string | null;
  cue: string;
  aliases: string[];
  source: "core" | "extra";
  /** English gloss of a core sign (the 47 additions have none). */
  en?: string;
}

export interface SignVideoCatalog {
  categories: SignVideoCategory[];
  items: SignVideoItem[];
  byLabel: Map<string, SignVideoItem>;
}

export interface QueueStep {
  uid: string;
  item: SignVideoItem;
  matchedText: string;
  via: "exact" | "alias" | "digit" | "spell" | "pick";
}

export interface ParsedToken {
  text: string;
  kind: "matched" | "spelled" | "unmatched";
  stepIndices: number[];
}

export interface ParseResult {
  steps: QueueStep[];
  unmatched: string[];
  tokens: ParsedToken[];
}

export interface CoreIndexEntry {
  id: string;
  cue?: string;
}

export interface ExtraVideoEntry {
  pack?: string;
  label: string;
  file: string;
  poster?: string | null;
  endPoster?: string | null;
  cat?: string;
  aliases?: string[];
  cue?: string;
}

export interface ExtraManifest {
  version?: number;
  categories?: SignVideoCategory[];
  entries?: ExtraVideoEntry[];
}

export const SAMPLE_REVERSE_PHRASES: readonly string[] = [
  "Chào bác sĩ",
  "Tôi mệt, sốt 3 ngày",
  "Cảm ơn bạn",
  "Đi vệ sinh ở đâu",
  "Hôm nay tôi đi bệnh viện",
  "A B C 1 2 3",
];

const VSL_LETTER_ORDER = [
  "A", "Ă", "Â", "B", "C", "D", "Đ", "E", "Ê", "G", "H", "I", "K", "L",
  "M", "N", "O", "Ô", "Ơ", "P", "Q", "R", "S", "T", "U", "Ư", "V", "X", "Y",
];
const VSL_LETTER_RANK = new Map(VSL_LETTER_ORDER.map((ch, idx) => [ch, idx]));

const DEFAULT_CATEGORIES: SignVideoCategory[] = [
  { id: "benh_vien", vi: "Bệnh viện", en: "Hospital" },
  { id: "chao_hoi", vi: "Chào hỏi", en: "Greetings" },
  { id: "giao_tiep", vi: "Giao tiếp đơn giản", en: "Simple communication" },
  { id: "gia_dinh", vi: "Gia đình", en: "Family" },
  { id: "hang_ngay", vi: "Sinh hoạt hằng ngày", en: "Daily life" },
  { id: "cam_xuc", vi: "Cảm xúc", en: "Feelings" },
  { id: "so", vi: "Số đếm", en: "Numbers" },
  { id: "chu_cai", vi: "Chữ cái", en: "Alphabet" },
  { id: "mo_rong", vi: "Mở rộng", en: "Extra" },
];

/** Curated spoken Vietnamese aliases -> canonical catalog label. Only attached if the target exists. */
export const BUILTIN_ALIASES: Record<string, string[]> = {
  "1": ["một", "số một", "số 1"],
  "2": ["hai", "số hai", "số 2"],
  "3": ["ba", "số ba", "số 3"],
  "4": ["bốn", "tư", "số bốn", "số 4"],
  "5": ["số năm", "số 5"],
  "6": ["sáu", "số sáu", "số 6"],
  "7": ["bảy", "bẩy", "số bảy", "số 7"],
  "8": ["tám", "số tám", "số 8"],
  "9": ["chín", "số chín", "số 9"],
  "10": ["mười", "số mười", "số 10"],
  "Chào": ["xin chào"],
  "Cảm ơn": ["cám ơn"],
  "Giúp": ["giúp đỡ"],
  "Hỏi giờ": ["mấy giờ"],
  "Đi vệ sinh": ["nhà vệ sinh", "vệ sinh", "toilet", "wc"],
  "Cảm cúm": ["cúm"],
  "Nôn ói": ["nôn", "ói", "buồn nôn"],
  "Khỏe": ["khỏe mạnh"],
  "Bố": ["cha"],
  "Mẹ": ["má"],
  "Thức ăn": ["đồ ăn"],
  "Nghỉ ngơi": ["nghỉ"],
  "Sợ hãi": ["sợ"],
  "Băn khoăn": ["lo lắng"],
  "Tên là gì": ["tên gì"],
  "Cấp cứu": ["khẩn cấp"],
  "Tiêm": ["chích"],
  "Xuất viện": ["ra viện"],
  "Mệt": ["mệt mỏi"],
  "Bàn tay": ["tay"],
  "Buổi sáng": ["sáng"],
  "Buổi trưa": ["trưa"],
  "Buổi chiều": ["chiều"],
  "Buổi tối": ["tối"],
  "Đêm": ["ban đêm"],
  "Chậm lại": ["chậm"],
  "Đồng ý": ["ok"],
  "Vui": ["vui vẻ"],
  "Buồn": ["buồn bã"],
  "Yêu": ["yêu thương"],
};

const TONE_MARKS = /[\u0300\u0301\u0303\u0309\u0323]/g; // huyền, sắc, ngã, hỏi, nặng

/** Lowercase + strip all Vietnamese diacritics (for search bars and multi-char fallback matching). */
export function normalizeSearch(s: string): string {
  return s
    .normalize("NFC")
    .toLocaleLowerCase("vi")
    .replace(/đ/g, "d")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

/** Strip ONLY Vietnamese tone marks while preserving base letters Ă, Â, Đ, Ê, Ô, Ơ, Ư. */
export function stripVietnameseToneOnly(ch: string): string {
  const norm = ch.normalize("NFC");
  if (!norm) return "";
  // Decompose, drop only the 5 tone marks, recompose so Ă/Â/Ê/Ô/Ơ/Ư stay intact.
  const base = norm.normalize("NFD").replace(TONE_MARKS, "").normalize("NFC");
  return base.toLocaleUpperCase("vi");
}

function inferKind(label: string, cat?: string): "letter" | "number" | "word" {
  const norm = label.normalize("NFC").trim();
  if (cat === "so" || /^\d+$/.test(norm)) return "number";
  if (cat === "chu_cai" || VSL_LETTER_RANK.has(norm.toLocaleUpperCase("vi"))) return "letter";
  return "word";
}

function inferCat(kind: "letter" | "number" | "word", explicit?: string): string {
  if (explicit) return explicit;
  if (kind === "letter") return "chu_cai";
  if (kind === "number") return "so";
  return "mo_rong";
}

function joinAssetUrl(base: string, rel: string): string {
  if (/[:\\?#]|(^|\/)\.\.?(\/|$)|^\//.test(rel)) return "";
  return `${base.replace(/\/$/, "")}/${rel.replace(/^\//, "")}`;
}

function mergeAliases(label: string, extra?: string[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of [...(BUILTIN_ALIASES[label] ?? []), ...(extra ?? [])]) {
    const a = raw.normalize("NFC").trim();
    if (!a) continue;
    const key = a.toLocaleLowerCase("vi");
    if (key === label.toLocaleLowerCase("vi") || seen.has(key)) continue;
    seen.add(key);
    out.push(a);
  }
  return out;
}

function sortItems(a: SignVideoItem, b: SignVideoItem): number {
  if (a.kind !== b.kind) {
    const rank = { word: 0, number: 1, letter: 2 };
    return rank[a.kind] - rank[b.kind];
  }
  if (a.kind === "number") {
    return Number(a.label) - Number(b.label);
  }
  if (a.kind === "letter") {
    const ra = VSL_LETTER_RANK.get(a.label.toLocaleUpperCase("vi")) ?? 999;
    const rb = VSL_LETTER_RANK.get(b.label.toLocaleUpperCase("vi")) ?? 999;
    if (ra !== rb) return ra - rb;
  }
  return a.label.localeCompare(b.label, "vi");
}

export function buildReverseCatalog(input: {
  coreIndex?: Record<string, CoreIndexEntry> | null;
  guideData?: GuideData | null;
  extraManifest?: ExtraManifest | null;
}): SignVideoCatalog {
  const guideSigns = new Map(
    (input.guideData?.packs?.vsl?.signs ?? []).map((s) => [s.label.normalize("NFC"), s]),
  );

  const byLabel = new Map<string, SignVideoItem>();

  // 1. Core 131 videos (data/index.json). Only real video assets may contribute playback steps.
  if (input.coreIndex) {
    for (const [rawLabel, entry] of Object.entries(input.coreIndex)) {
      const label = rawLabel.normalize("NFC").trim();
      if (!label || !entry?.id || !/^[a-zA-Z0-9_-]+$/.test(entry.id)) continue;
      const guide = guideSigns.get(label);
      const kind = inferKind(label, guide?.cat);
      const cat = inferCat(kind, guide?.cat);
      const aliases = mergeAliases(label, guide?.vi && guide.vi !== label ? [guide.vi] : undefined);
      byLabel.set(label, {
        id: entry.id,
        label,
        cat,
        kind,
        videoUrl: `${SIGN_MEDIA_BASE}/${entry.id}.mp4`,
        posterUrl: `${SIGN_MEDIA_BASE}/${entry.id}-1.jpg`,
        endPosterUrl: `${SIGN_MEDIA_BASE}/${entry.id}-2.jpg`,
        cue: (entry.cue ?? guide?.cue ?? "").trim(),
        aliases,
        source: "core",
        en: guide?.en || undefined,
      });
    }
  }

  // 2. The 47 additional videos (data/extra.json).
  const manifest = input.extraManifest;
  for (let i = 0; i < (manifest?.entries?.length ?? 0); i++) {
    const e = manifest!.entries![i];
    const label = e.label?.normalize("NFC").trim();
    if (!label || !e.file || (e.pack ?? "vsl") !== "vsl") continue;
    if (/[:\\?#]|(^|\/)\.\.?(\/|$)|^\//.test(e.file) || !/\.(mp4|webm)$/i.test(e.file)) continue;
    const existing = byLabel.get(label);
    const kind = inferKind(label, e.cat ?? existing?.cat);
    const cat = inferCat(kind, e.cat ?? existing?.cat);
    const aliases = mergeAliases(label, [...(existing?.aliases ?? []), ...(e.aliases ?? [])]);
    byLabel.set(label, {
      id: existing?.id ?? `extra-${i}-${normalizeSearch(label).replace(/\s+/g, "-")}`,
      label,
      cat,
      kind,
      videoUrl: joinAssetUrl(SIGN_MEDIA_BASE, e.file),
      posterUrl: e.poster ? joinAssetUrl(SIGN_MEDIA_BASE, e.poster) || null : null,
      endPosterUrl: e.endPoster ? joinAssetUrl(SIGN_MEDIA_BASE, e.endPoster) || null : existing?.endPosterUrl ?? null,
      cue: (e.cue ?? existing?.cue ?? "").trim(),
      aliases,
      source: "extra",
      en: existing?.en,
    });
  }

  const items = Array.from(byLabel.values()).sort(sortItems);

  // Merge category list: guide cats -> default cats -> manifest cats, keeping only categories with items
  const catMap = new Map<string, SignVideoCategory>();
  for (const c of [...(input.guideData?.cats ?? []), ...DEFAULT_CATEGORIES, ...(manifest?.categories ?? [])]) {
    if (c?.id && !catMap.has(c.id)) catMap.set(c.id, c);
  }
  const usedCats = new Set(items.map((x) => x.cat));
  const categories: SignVideoCategory[] = [];
  for (const c of catMap.values()) {
    if (usedCats.has(c.id)) categories.push(c);
  }
  for (const id of usedCats) {
    if (!catMap.has(id)) categories.push({ id, vi: id, en: id });
  }

  return { categories, items, byLabel };
}

/** The bundled catalogue: 131 core signs + 47 additions. Nothing is fetched. */
export async function loadReverseCatalog(): Promise<SignVideoCatalog> {
  const guideData = await loadGuideData().catch(() => null);
  const catalog = buildReverseCatalog({
    coreIndex: coreIndexJson as Record<string, CoreIndexEntry>,
    guideData,
    extraManifest: extraManifestJson as ExtraManifest,
  });
  if (!catalog.items.length) throw new Error("Không tải được danh sách video kí hiệu.");
  return catalog;
}

interface LookupEntry {
  item: SignVideoItem;
  via: "exact" | "alias";
}

function buildLookupTables(catalog: SignVideoCatalog) {
  const exactMap = new Map<string, LookupEntry>();
  const ambiguous = new Set<string>();
  const asciiMap = new Map<string, LookupEntry>();
  let maxWords = 1;

  const register = (phrase: string, item: SignVideoItem, via: "exact" | "alias", allowOverwriteAlias: boolean) => {
    const clean = phrase.normalize("NFC").toLocaleLowerCase("vi").replace(/\s+/g, " ").trim();
    if (!clean) return;
    const words = clean.split(" ").filter(Boolean);
    if (words.length > maxWords) maxWords = words.length;

    const existingExact = exactMap.get(clean);
    // A recorded phrase supersedes an old alias in both accented and plain input.
    if (via === "alias" && existingExact?.via === "exact") return;
    if (!existingExact || (via === "exact" && existingExact.via !== "exact") || allowOverwriteAlias) {
      exactMap.set(clean, { item, via });
    }

    if (clean.length >= 2) {
      const key = normalizeSearch(clean);
      const old = asciiMap.get(key);
      if (old && old.item.label !== item.label) ambiguous.add(key);
      else asciiMap.set(key, { item, via });
    }
  };

  for (const item of catalog.items) {
    register(item.label, item, "exact", true);
  }
  for (const item of catalog.items) {
    for (const alias of item.aliases) {
      register(alias, item, "alias", false);
    }
  }

  // Also index upper-case letter items by stripVietnameseToneOnly for direct single-letter matching
  const letterByBase = new Map<string, SignVideoItem>();
  for (const item of catalog.items) {
    if (item.kind === "letter") {
      letterByBase.set(item.label.normalize("NFC").toLocaleUpperCase("vi"), item);
    }
  }

  for (const key of ambiguous) asciiMap.delete(key);
  return { exactMap, asciiMap, letterByBase, maxWords };
}

let uidSeq = 0;
function makeStep(item: SignVideoItem, matchedText: string, via: QueueStep["via"]): QueueStep {
  uidSeq += 1;
  return { uid: `rv-${uidSeq}`, item, matchedText, via };
}

export function parseTextToSignQueue(
  text: string,
  catalog: SignVideoCatalog,
  options: { spellUnknown?: boolean } = {},
): ParseResult {
  const spellUnknown = options.spellUnknown ?? true;
  const { exactMap, asciiMap, letterByBase, maxWords } = buildLookupTables(catalog);

  const steps: QueueStep[] = [];
  const unmatched: string[] = [];
  const tokens: ParsedToken[] = [];

  // Keep numeric separators visible as a single unresolved token. Never spell 1.5 as 15.
  const clauses = text.normalize("NFC").split(/(?<!\d)[,.:/]+|[,.:/]+(?!\d)|[;!?()\n\r]+/);
  for (const rawClause of clauses) {
    const words = rawClause
      .trim()
      .split(/\s+/)
      .map((w) => w.replace(/^["'“”‘’«»[\]{}]+|["'“”‘’«»[\]{}]+$/g, ""))
      .filter(Boolean);
    if (!words.length) continue;

    let i = 0;
    while (i < words.length) {
      let matchedLen = 0;
      let matchedEntry: LookupEntry | null = null;
      let matchedPhrase = "";

      const upperBound = Math.min(maxWords, words.length - i);
      for (let len = upperBound; len >= 1; len--) {
        const slice = words.slice(i, i + len);
        const rawPhrase = slice.join(" ");
        const lower = rawPhrase.toLocaleLowerCase("vi");

        // Contextual rule for "năm": "1 năm" / "2 năm" / "hai năm" -> year ("Năm"), not number 5
        if (len === 1 && lower === "năm") {
          const prev = i > 0 ? words[i - 1].toLocaleLowerCase("vi") : "";
          if (prev === "số") {
            const five = catalog.byLabel.get("5");
            if (five) {
              matchedLen = 1;
              matchedEntry = { item: five, via: "alias" };
              matchedPhrase = rawPhrase;
              break;
            }
          }
          const year = catalog.byLabel.get("Năm");
          if (year) {
            matchedLen = 1;
            matchedEntry = { item: year, via: "exact" };
            matchedPhrase = rawPhrase;
            break;
          }
        }

        const hitExact = exactMap.get(lower);
        if (hitExact) {
          matchedLen = len;
          matchedEntry = hitExact;
          matchedPhrase = rawPhrase;
          break;
        }
        if (lower.length >= 2) {
          // Only fall back to full ASCII matching when the typed phrase itself has no diacritics
          if (!/[^\x00-\x7F]/.test(lower)) {
            const hitAscii = asciiMap.get(normalizeSearch(rawPhrase));
            if (hitAscii) {
              matchedLen = len;
              matchedEntry = hitAscii;
              matchedPhrase = rawPhrase;
              break;
            }
          }
        }
      }

      if (matchedEntry && matchedLen > 0) {
        const idx = steps.length;
        steps.push(makeStep(matchedEntry.item, matchedPhrase, matchedEntry.via));
        tokens.push({ text: matchedPhrase, kind: "matched", stepIndices: [idx] });
        i += matchedLen;
        continue;
      }

      const word = words[i];
      i += 1;

      // Multi-digit number fallback (e.g., "25" -> "2", "5")
      if (/^\d+$/.test(word)) {
        const indices: number[] = [];
        let allDigitsFound = true;
        for (const digit of word) {
          const item = catalog.byLabel.get(digit);
          if (!item) {
            allDigitsFound = false;
            break;
          }
          indices.push(steps.length);
          steps.push(makeStep(item, digit, "digit"));
        }
        // A missing digit must never turn 20 into 2, for example.
        if (!allDigitsFound) steps.splice(steps.length - indices.length);
        if (allDigitsFound && indices.length) {
          tokens.push({ text: word, kind: "matched", stepIndices: indices });
          continue;
        }
      }

      // Single Vietnamese letter (with tone stripped, e.g. "á" -> "A", "ắ" -> "Ă")
      const chars = [...word];
      if (chars.length === 1) {
        const base = stripVietnameseToneOnly(chars[0]);
        const letterItem = letterByBase.get(base);
        if (letterItem) {
          const idx = steps.length;
          steps.push(makeStep(letterItem, word, "exact"));
          tokens.push({ text: word, kind: "matched", stepIndices: [idx] });
          continue;
        }
      }

      // Unknown word -> optional tone-preserving Vietnamese fingerspelling
      if (spellUnknown && !/^\d+$/.test(word)) {
        const indices: number[] = [];
        for (const ch of chars) {
          const base = stripVietnameseToneOnly(ch);
          const letterItem = letterByBase.get(base);
          if (letterItem) {
            indices.push(steps.length);
            steps.push(makeStep(letterItem, ch, "spell"));
          }
        }
        if (indices.length !== chars.length) steps.splice(steps.length - indices.length);
        if (indices.length === chars.length && indices.length > 0) {
          tokens.push({ text: word, kind: "spelled", stepIndices: indices });
          continue;
        }
      }

      unmatched.push(word);
      tokens.push({ text: word, kind: "unmatched", stepIndices: [] });
    }
  }

  return { steps, unmatched, tokens };
}
