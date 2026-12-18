export const SPEEDS = [
  { value: 0.5, note: "Chậm" },
  { value: 0.75, note: "Hơi chậm" },
  { value: 1, note: "Chuẩn" },
  { value: 1.25, note: "Nhanh" },
] as const;
const SPEED_VALUES = SPEEDS.map((s) => s.value);
type Speed = (typeof SPEEDS)[number]["value"];
const PREFS_KEY = "mv.sign.reverse";

export interface ReversePrefs {
  pack: "vsl" | "asl";
  speed: Speed;
  mirror: boolean;
  loop: boolean;
  spellUnknown: boolean;
}

export function readPrefs(): ReversePrefs {
  try {
    const raw = JSON.parse(localStorage.getItem(PREFS_KEY) || "{}") as Partial<ReversePrefs>;
    const speed = SPEED_VALUES.includes(raw.speed as Speed) ? (raw.speed as Speed) : 1;
    return {
      pack: raw.pack === "asl" ? "asl" : "vsl",
      speed,
      mirror: !!raw.mirror,
      loop: !!raw.loop,
      spellUnknown: "spellUnknown" in raw ? !!raw.spellUnknown : true,
    };
  } catch {
    return { pack: "vsl", speed: 1, mirror: false, loop: false, spellUnknown: true };
  }
}

export function savePrefs(p: ReversePrefs): void {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(p));
  } catch {
    /* private window */
  }
}

