// Anonymous examples only. No records, images or pulse traces leave this tab.
export interface Reading {
  id: string;
  kind: "bp";
  values: { systolic: number; diastolic: number; pulse: number | null };
  ts: number;
  source: "manual" | "camera" | "upload";
}

const readings: Reading[] = [];
const capacity = 60;
let nextId = 1;

export function clearHealth(): void {
  readings.length = 0;
  if (typeof window !== "undefined") window.dispatchEvent(new Event("mv-health-clear"));
}

if (typeof window !== "undefined") window.addEventListener("pagehide", clearHealth);

function record(input: unknown): input is Record<string, unknown> {
  return input !== null && typeof input === "object" && !Array.isArray(input);
}

function integerIn(value: unknown, min: number, max: number): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= min && value <= max;
}

export function validExample(s: number, d: number, pulse: number | null): boolean {
  // Match the entry constraints of the installed form. These are not clinical categories.
  return integerIn(s, 50, 260) && integerIn(d, 30, 160) && d < s &&
    (pulse === null || integerIn(pulse, 1, 999));
}

function addExample(body: unknown) {
  if (!record(body) || body.kind !== "bp" || !record(body.values)) {
    throw new Error("Thiếu số liệu mẫu.");
  }
  const { source } = body;
  const { systolic, diastolic, pulse = null } = body.values;
  if ((source !== "manual" && source !== "camera" && source !== "upload") ||
      typeof systolic !== "number" || typeof diastolic !== "number" ||
      (pulse !== null && typeof pulse !== "number") || !validExample(systolic, diastolic, pulse)) {
    throw new Error("Kiểm tra lại số liệu mẫu.");
  }
  readings.unshift({
    id: String(nextId++), ts: Date.now() / 1000, kind: "bp", source,
    values: { systolic, diastolic, pulse },
  });
  if (readings.length > capacity) readings.pop();
  return { ok: true };
}

function copy(entry: Reading): Reading {
  return { ...entry, values: { ...entry.values } };
}

export async function healthRequest(path: string, body?: unknown): Promise<unknown> {
  const { pathname, searchParams } = new URL(path, "https://local.invalid");
  switch (pathname) {
    case "/api/health/status":
      return {
        reader_ready: false, ble_available: false, ble_connected: null,
        classifier: "unavailable", store: "memory", fake: false,
      };
    case "/api/health/readings": {
      if (body !== undefined) return addExample(body);
      const kind = searchParams.get("kind") ?? "bp";
      const n = Number(searchParams.get("limit") ?? capacity);
      const limit = integerIn(n, 0, capacity) ? n : capacity;
      return { items: kind === "bp" ? readings.slice(0, limit).map(copy) : [] };
    }
    case "/api/health/trend":
      return {
        latest: readings[0] && searchParams.get("kind") !== "hr" ? copy(readings[0]) : null,
        baseline: null, alerts: [], status_vi: "Số liệu mẫu trong phiên này.",
      };
    case "/api/health/classify":
      return null;
    case "/api/health/bp/read":
      return { ok: false, boxes: [], needs_retake: false, reason_vi: "Bản web cần nhập số bằng tay." };
    case "/api/health/ble/scan":
    case "/api/health/ble/connect":
    case "/api/health/ble/disconnect":
      return { ok: false, devices: [], message: "Kết nối Bluetooth cần bản cài MediVoice." };
    default:
      return undefined;
  }
}
