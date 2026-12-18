import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { Check, ChevronDown, Globe2, Hand, Languages, Minus, Plus, RefreshCw, SlidersHorizontal, Volume2 } from "lucide-react";
import { LANG_NAME, get, ms, post, type Pair, type Snapshot, type TranslationMode } from "../api";
import { act, Dots, StateDot, stateWord } from "../ui";
import { playAlertSound } from "../clinical/bus";
import { UI_LANGS, setUiLang, useUiLang } from "../i18n";
import { modelMeta, signModelId, useLoadedModels } from "../sign/models.ts";
import type { ModelMeta } from "../sign/neural.ts";
import { signStatus } from "../sign/store.ts";
import { readPrefs, savePrefs, SPEEDS, type ReversePrefs } from "../sign/reversePrefs.ts";
import { BluetoothSettings } from "./BluetoothSettings";

interface Stat {
  n: number;
  p50: number;
  p95: number;
  max: number;
}
interface Sys {
  fake: boolean;
  app_version: string;
  release_banner: string;
  hardware: string;
  manifest_verifying: boolean;
  models: { id: string; name: string; short: string; state: string; exists: boolean; size_mb: number | null; dtype: string; device: string; sha: string; verified: boolean }[];
  model_states: Record<string, string>;
  tiers: { id: string; label: string }[];
  settings: { auto_play: boolean; voice: string; model_tier: string; safety_gate: string; numbers_as_words: boolean };
  offline: { bind: string; hf_hub_offline: boolean; transformers_offline: boolean; external_assets: boolean };
  latency: { total: Stat | null; tts_first: Stat | null; asr: Stat | null; mt: Stat | null; under_2s: number; simulated: boolean };
  host: Record<string, string | number>;
  worker_log_tail: string[];
  audit: string[];
  uptime_s: number;
  turn_log_dir: string;
  placement?: Placement | null;
}

/** src/pipeline/placement.py snapshot(): measured CPU / NPU / GPU placement and the heat / RAM guard. */
interface PlacementChoice {
  task: string;
  label: string;
  unit: string;
  unit_label: string;
  p50_ms: number | null;
  reason: string;
  alternatives: { unit: string; unit_label: string; p50_ms: number | null; quality: string; quality_label: string; in_app: boolean; note: string }[];
}
interface Placement {
  error?: string;
  device?: { key: string; label: string; units: Record<string, boolean>; runtimes: Record<string, boolean> };
  placement?: PlacementChoice[];
  experiments?: PlacementChoice[];
  guard?: { level: string; temps_c: Record<string, number>; mem_available_mb: number | null; mem_total_mb: number | null; actions: { code: string; text: string }[] };
  governor?: { active: string[]; log: { at: number; level: string; notes: string[] }[]; applies: string[] } | null;
  profiles_updated?: string;
}

const GUARD_LEVEL: Record<string, string> = {
  normal: "Bình thường",
  warm: "Hơi nóng, đang theo dõi",
  hot: "Nóng, đang giảm tải",
  tight: "RAM thấp",
  low_memory: "RAM rất thấp, đang giảm tải",
};
const UNIT_NAMES: Record<string, string> = { cpu: "CPU", htp: "NPU", gpu: "GPU", npu: "NPU", skin: "Vỏ máy" };

function PlacementCard({ p }: { p: Placement }) {
  if (p.error) return null;
  const g = p.guard;
  const temps = g ? Object.entries(g.temps_c) : [];
  const units = p.device ? Object.entries(p.device.units).filter(([, on]) => on).map(([u]) => UNIT_NAMES[u] ?? u) : [];
  return (
    <section className="panel sys-card">
      <h2>Phân bổ mô hình</h2>
      <p className="muted small">
        Mỗi mô hình chạy ở bộ xử lý nhanh nhất <b>đã đạt kiểm tra trên máy này</b>, theo số đo thật
        {p.profiles_updated ? ` (cập nhật ${p.profiles_updated})` : ""}. Máy có: {units.join(", ") || "CPU"}.
      </p>
      <dl className="kv">
        {(p.placement ?? []).map((c) => (
          <Fragment key={c.task}>
            <dt>{c.label}</dt>
            <dd>
              <b>{c.unit_label}</b>
              {c.p50_ms != null && <span className="num"> · {c.p50_ms} ms</span>}
              <span className="muted small"> · {c.reason}</span>
            </dd>
          </Fragment>
        ))}
      </dl>
      {g && (
        <>
          <h3 className="small">Nhiệt và bộ nhớ</h3>
          <dl className="kv">
            <dt>Trạng thái</dt>
            <dd>{GUARD_LEVEL[g.level] ?? g.level}</dd>
            {temps.length > 0 && (
              <>
                <dt>Nhiệt độ</dt>
                <dd className="num">{temps.map(([k, v]) => `${UNIT_NAMES[k] ?? k} ${v.toFixed(0)} °C`).join(" · ")}</dd>
              </>
            )}
            {g.mem_available_mb != null && (
              <>
                <dt>RAM trống</dt>
                <dd className="num">
                  {g.mem_available_mb} MB{g.mem_total_mb ? ` / ${g.mem_total_mb} MB` : ""}
                </dd>
              </>
            )}
            {g.actions.length > 0 && (
              <>
                <dt>Giảm tải</dt>
                <dd>
                  {g.actions.map((a) => (
                    <div key={a.code}>
                      {a.text}
                      {p.governor && !p.governor.applies.includes(a.code) && <span className="muted small"> (đề xuất)</span>}
                    </div>
                  ))}
                </dd>
              </>
            )}
          </dl>
        </>
      )}
    </section>
  );
}

const BUSY = new Set(["RECORDING_MIC", "TRANSCRIBING_ASR", "TRANSLATING_MT"]);

function pairStatus(p: Pair): { dot: string; word: string } {
  switch (p.status) {
    case "loading":
      return { dot: "LOADING", word: "Đang nạp" };
    case "error":
      return { dot: "ERROR", word: "Lỗi" };
    case "preparing":
      return { dot: "", word: "Đang chuẩn bị" };
    default:
      // A ready pair that is not active is installed; its models load when chosen.
      return p.active ? { dot: "READY", word: "Sẵn sàng" } : { dot: "", word: "Có trên máy" };
  }
}

function PairChooser({ snap }: { snap: Snapshot }) {
  const locked = snap.continuous.active || snap.batch?.state === "running" || BUSY.has(snap.stage);
  const choose = (id: string) => act(() => post("/api/translate/pair", { pair: id }));
  const loading = snap.pairs.find((p) => p.active && p.status === "loading");
  return (
    <>
      <div className="pair-list" role="radiogroup" aria-label="Cặp ngôn ngữ">
        {snap.pairs.map((p) => {
          const st = pairStatus(p);
          const usable = p.status === "ready" || p.status === "loading";
          return (
            <button
              key={p.id}
              role="radio"
              aria-checked={p.active}
              className={`pair-opt ${p.active ? "is-on" : ""}`}
              disabled={!p.active && (!usable || locked)}
              onClick={() => {
                if (!p.active) void choose(p.id);
              }}
            >
              <span className="pair-radio" aria-hidden>
                {p.active && <Check size={14} strokeWidth={3} />}
              </span>
              <span className="pair-name">{p.label}</span>
              <span className="pair-state">
                <StateDot state={st.dot} />
                {st.word}
              </span>
              {p.status === "preparing" && p.note && <span className="pair-note">{p.note}</span>}
            </button>
          );
        })}
      </div>
      {loading && (
        <div className="pair-loading" role="status">
          <span className="bar-indeterminate" aria-hidden />
          Đang nạp {loading.label}…
        </div>
      )}
      {locked && <p className="set-note">Dừng hội thoại, loạt file hoặc lượt đang dịch rồi mới đổi cặp được.</p>}
    </>
  );
}

const MODE_LABEL: Record<string, string> = { fast: "Nhanh", accurate: "Chính xác" };

/** Nhanh / Chính xác for one language of a pair (Korean; Chinese once it has two modes). */
function ModeChoice({ lang, m }: { lang: string; m: TranslationMode }) {
  const name = LANG_NAME[lang] ?? lang;
  const set = (mode: string) => act(() => post("/api/settings/translation_mode", { lang, mode }));
  const options = m.options?.length ? m.options : ["fast", "accurate"];
  return (
    <div className="mode-block">
      <div className="mode-head">
        <span className="set-label">
          Chế độ dịch tiếng {name}
        </span>
        {!m.available && m.reason && <span className="chip">{m.reason}</span>}
      </div>
      <div className="segmented mode-seg" role="radiogroup" aria-label={`Chế độ dịch tiếng ${name}`}>
        {options.map((id) => {
          const installed = m.modes.includes(id);
          const on = m.available && m.mode === id;
          return (
            <button
              key={id}
              role="radio"
              aria-checked={on}
              aria-pressed={on}
              disabled={!m.available || !installed}
              onClick={() => {
                if (m.mode !== id) void set(id);
              }}
            >
              <span>{MODE_LABEL[id] ?? id}</span>
              <small>{installed ? m.notes?.[id] : "chưa cài trên máy này"}</small>
            </button>
          );
        })}
      </div>
    </div>
  );
}

/** Interface language: buttons and menus only. Each language is named in itself so anyone
 *  can find theirs (translate="no" keeps the names as written). */
function UiLanguageCard() {
  const lang = useUiLang();
  return (
    <section className="panel set-card" aria-labelledby="set-ui-lang">
      <h2 id="set-ui-lang"><Globe2 aria-hidden />Ngôn ngữ giao diện</h2>
      <div className="segmented ui-lang-seg" role="radiogroup" aria-label="Ngôn ngữ giao diện" translate="no">
        {UI_LANGS.map((l) => (
          <button key={l.id} role="radio" aria-checked={lang === l.id} aria-pressed={lang === l.id} lang={l.id} onClick={() => setUiLang(l.id)}>
            {l.label}
          </button>
        ))}
      </div>
    </section>
  );
}

const SIGN_PACK_KEY = "mv.sign.pack";
type SignPackId = "vsl" | "asl";
function readSignPack(): SignPackId {
  try {
    return localStorage.getItem(SIGN_PACK_KEY) === "asl" ? "asl" : "vsl";
  } catch {
    return "vsl";
  }
}

/** One model per sign language. */
function SignModelsCard() {
  const loaded = useLoadedModels();
  const [packId, setPackId] = useState<SignPackId>(readSignPack);
  const [installed, setInstalled] = useState<string[] | null>(null);
  const [meta, setMeta] = useState<ModelMeta | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const selected = signModelId(packId);

  const pickPack = (next: SignPackId) => {
    setPackId(next);
    try {
      localStorage.setItem(SIGN_PACK_KEY, next);
    } catch {
      /* private window */
    }
    window.dispatchEvent(new CustomEvent("mv-sign-pack", { detail: next }));
  };

  useEffect(() => {
    let alive = true;
    setMeta(null);
    setUnavailable(false);
    setInstalled(null);
    void signStatus()
      .then(async (s) => {
        if (!alive) return;
        setInstalled(s.models ?? []);
        if (s.models?.includes(selected)) {
          const data = await modelMeta(selected);
          if (alive) setMeta(data);
        }
      })
      .catch(() => { if (alive) setUnavailable(true); });
    return () => { alive = false; };
  }, [selected]);

  return (
    <section className="panel set-card" aria-labelledby="set-sign">
      <h2 id="set-sign"><Hand aria-hidden />Ngôn ngữ kí hiệu</h2>
      <div className="segmented sign-pack-seg" role="radiogroup" aria-labelledby="set-sign">
        {([["vsl", "Kí hiệu Việt"], ["asl", "Kí hiệu Mỹ (ASL)"]] as const).map(([id, label]) => (
          <button key={id} type="button" role="radio" aria-checked={packId === id}
            aria-pressed={packId === id} onClick={() => pickPack(id)}>
            {label}
          </button>
        ))}
      </div>
      <div className="muted small" role="status">
        {unavailable ? "Không đọc được trạng thái" : !installed ? <Dots /> :
          !installed.includes(selected) ? "Chưa có trên máy" : (
            <>
              {meta?.pack === selected && <><span className="num">{meta.labels.length}</span> kí hiệu · </>}
              {loaded.includes(selected) ? "Đã nạp" : "Có trên máy"}
            </>
          )}
      </div>
      <p className="set-help">Áp dụng cho chế độ Giao tiếp và Tập kí.</p>
    </section>
  );
}

function ReverseSettings() {
  const [prefs, setPrefs] = useState(readPrefs);
  function change(next: Partial<ReversePrefs>) {
    const updated = { ...prefs, ...next };
    setPrefs(updated);
    savePrefs(updated);
  }
  return (
    <section className="panel set-card" aria-labelledby="set-reverse">
      <h2 id="set-reverse"><Hand aria-hidden />Chữ → Kí hiệu</h2>
      <div className="segmented sign-pack-seg" role="group" aria-label="Bộ kí hiệu khi nhập chữ">
        {(["vsl", "asl"] as const).map((pack) => (
          <button key={pack} aria-pressed={prefs.pack === pack} onClick={() => change({ pack })}>
            {pack === "vsl" ? "Việt → VSL" : "Anh → ASL"}
          </button>
        ))}
      </div>
      <p className="set-help">Chỉ phát video người thật. Bộ phát video và bộ nhận diện camera được chọn riêng.</p>
      <div className="set-row"><span className="set-label">Tốc độ phát</span>
        <div className="segmented segmented-sm" role="group" aria-label="Tốc độ phát kí hiệu">
          {SPEEDS.map(({ value }) => (
            <button key={value} aria-pressed={prefs.speed === value} onClick={() => change({ speed: value })}>{value}×</button>
          ))}
        </div>
      </div>
      {([["spellUnknown", "Đánh vần từ chưa có"], ["mirror", "Lật như gương"], ["loop", "Lặp chuỗi kí hiệu"]] as const).map(([key, title]) => (
        <div className="set-row" key={key}>
          <label className="switch set-switch">
            <input type="checkbox" checked={prefs[key]} onChange={(e) => change({ [key]: e.target.checked })} />
            <span className="set-label">{title}</span>
          </label>
        </div>
      ))}
    </section>
  );
}

type Speaker = { sink: string; name: string; percent: number };
type KioskHandler = { postMessage(message: string): Promise<string> };
const kiosk = (window as Window & {
  webkit?: { messageHandlers?: { mvVolume?: KioskHandler; mvBluetooth?: KioskHandler } };
}).webkit?.messageHandlers;

/** The HDMI kiosk controls the board's current output, including Bluetooth speakers. */
function SpeakerVolume({ handler }: { handler: KioskHandler }) {
  const [speaker, setSpeaker] = useState<Speaker | null>(null);
  const [failed, setFailed] = useState(false);
  const busy = useRef(false);
  const queued = useRef<Speaker | null>(null);

  // Keep only the newest slider position while a mixer operation is in flight.
  const sync = useCallback(async () => {
    if (busy.current) return;
    busy.current = true;
    try {
      do {
        const change = queued.current;
        queued.current = null;
        const request = change ? JSON.stringify({ sink: change.sink, percent: change.percent }) : "get";
        const actual: Speaker = JSON.parse(await handler.postMessage(request));
        if (!queued.current) setSpeaker(actual);
      } while (queued.current);
      setFailed(false);
    } catch {
      queued.current = null;
      setSpeaker(null);
      setFailed(true);
    } finally {
      busy.current = false;
    }
  }, [handler]);

  useEffect(() => {
    void sync();
    const timer = window.setInterval(() => { if (!document.hidden) void sync(); }, 3000);
    return () => window.clearInterval(timer);
  }, [sync]);

  if (!speaker) return (
    <div className="set-row" role="status">
      <span className="set-label">Âm lượng loa</span>
      {failed ? <button type="button" className="btn btn-quiet" onClick={sync}>Thử lại</button> : <Dots />}
    </div>
  );

  const adjust = (percent: number) => {
    const next = { ...speaker, percent: Math.max(0, Math.min(100, percent)) };
    setSpeaker(next);
    queued.current = next;
    void sync();
  };
  return (
    <div className="set-row set-volume">
      <div className="volume-heading">
        <label className="set-label" htmlFor="speaker-volume">Âm lượng loa</label>
        <output className="num" htmlFor="speaker-volume">{speaker.percent}%</output>
      </div>
      <div className="volume-controls">
        <button type="button" className="btn btn-quiet" aria-label="Giảm âm lượng"
          disabled={speaker.percent === 0} onClick={() => adjust(speaker.percent - 5)}>
          <Minus size={20} aria-hidden />
        </button>
        <input id="speaker-volume" type="range" min="0" max="100" value={speaker.percent}
          aria-describedby="speaker-name" aria-valuetext={`${speaker.percent}%`}
          onChange={(e) => adjust(e.currentTarget.valueAsNumber)} />
        <button type="button" className="btn btn-quiet" aria-label="Tăng âm lượng"
          disabled={speaker.percent === 100} onClick={() => adjust(speaker.percent + 5)}>
          <Plus size={20} aria-hidden />
        </button>
      </div>
      <span className="muted small" translate="no" id="speaker-name">{speaker.name}</span>
    </div>
  );
}

/** Emergency alert sound: off by default. */
function AlertSoundSetting({ on, onChange }: { on: boolean; onChange: (on: boolean) => void }) {
  return (
    <div className="set-row">
      <label className="switch set-switch">
        <input
          type="checkbox"
          checked={on}
          onChange={(e) => {
            onChange(e.target.checked);
            if (e.target.checked) playAlertSound();
          }}
        />
        <span className="set-label">Âm báo cấp cứu</span>
      </label>
      <button className="btn btn-ghost btn-sm" onClick={playAlertSound}>
        <Volume2 size={15} aria-hidden /> Nghe thử
      </button>
    </div>
  );
}

export function SettingsScreen({ snap }: { snap: Snapshot }) {
  const [outputVersion, setOutputVersion] = useState(0);
  const refreshOutput = useCallback(() => setOutputVersion((v) => v + 1), []);
  const [expanded, setExpanded] = useState(false);
  const [sys, setSys] = useState<Sys | null>(null);
  const [failed, setFailed] = useState(false);
  const load = useCallback(async () => {
    try {
      const data = await get<Sys>("/api/system");
      setSys(data);
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, []);
  useEffect(() => {
    if (!expanded) return;
    void load();
    const id = window.setInterval(load, 5000);
    return () => window.clearInterval(id);
  }, [expanded, load]);

  const setting = (body: Record<string, unknown>) =>
    act(() => post("/api/settings", body)).then(() => { if (expanded) return load(); });
  const hasError = ["asr", snap.effective_tier, "tts"].some((id) => snap.models[id] === "ERROR");

  return (
    <div className="page settings-page">
      <div className="page-head">
        <div>
          <h1 className="page-title">Cài đặt</h1>
        </div>
      </div>

      <div className="set-grid">
        <section className="panel set-card" aria-labelledby="set-lang">
          <h2 id="set-lang"><Languages aria-hidden />Cặp ngôn ngữ</h2>
          <PairChooser snap={snap} />
          {Object.entries(snap.translation_modes ?? {}).filter(([lang]) => snap.pair === `vi-${lang}`).map(([lang, m]) => (
            <ModeChoice key={lang} lang={lang} m={m} />
          ))}
        </section>

        {kiosk?.mvBluetooth && <BluetoothSettings handler={kiosk.mvBluetooth} onOutput={refreshOutput} />}
        <section className="panel set-card" aria-labelledby="set-voice">
          <h2 id="set-voice"><Volume2 aria-hidden />Đọc bản dịch</h2>
          {kiosk?.mvVolume && <SpeakerVolume key={outputVersion} handler={kiosk.mvVolume} />}
          <div className="set-row">
            <label className="switch set-switch">
              <input type="checkbox" checked={snap.auto_play} onChange={(e) => setting({ auto_play: e.target.checked })} />
              <span className="set-label">
                {snap.platform === "android" ? "Tự đọc bản dịch" : "Tự đọc sau kiểm tra an toàn"}
              </span>
            </label>
          </div>
          <div className="set-row">
            <span className="set-label">Giọng đọc</span>
            <div className="segmented segmented-sm" role="radiogroup" aria-label="Giọng đọc">
              {(
                [
                  ["female", "Nữ"],
                  ["male", "Nam"],
                ] as const
              ).map(([id, label]) => (
                <button
                  key={id}
                  role="radio"
                  aria-checked={snap.voice === id}
                  aria-pressed={snap.voice === id}
                  onClick={() => snap.voice !== id && setting({ voice: id })}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          <AlertSoundSetting on={!!snap.alert_sound} onChange={(on) => void setting({ alert_sound: on })} />
        </section>
        <UiLanguageCard />
        <SignModelsCard />
        <ReverseSettings />
      </div>

      <details className="set-advanced" onToggle={(e) => setExpanded(e.currentTarget.open)}>
        <summary className="panel">
          <SlidersHorizontal size={19} aria-hidden />
          <span>Mô hình và hệ thống</span>
          {hasError && <span className="chip chip-warn">Lỗi</span>}
          <ChevronDown size={20} aria-hidden />
        </summary>
        {expanded && (failed ? (
          <div className="empty" role="alert">
            Không đọc được trạng thái
            <button className="btn btn-ghost btn-sm" onClick={load}>Thử lại</button>
          </div>
        ) : !sys ? (
          <div className="empty" role="status"><Dots /> Đang đọc trạng thái hệ thống…</div>
        ) : (
          <SystemPanels snap={snap} sys={sys} onSetting={setting} onReload={load} />
        ))}
      </details>
    </div>
  );
}

function SystemPanels({
  snap,
  sys,
  onSetting,
  onReload,
}: {
  snap: Snapshot;
  sys: Sys;
  onSetting: (body: Record<string, unknown>) => Promise<unknown>;
  onReload: () => void;
}) {
  const L = sys.latency;
  const row = (label: string, s: Stat | null) => (
    <tr>
      <th scope="row">{label}</th>
      <td className="num">{s ? ms(s.p50) : "—"}</td>
      <td className="num">{s ? ms(s.p95) : "—"}</td>
      <td className="num">{s ? ms(s.max) : "—"}</td>
      <td className="num">{s ? s.n : 0}</td>
    </tr>
  );
  return (
    <>
      <div className="sys-grid">
        <section className="panel sys-card">
          <div className="chart-head">
            <h2>Mô hình đang dùng</h2>
            {snap.platform !== "android" && (
              <button className="btn btn-ghost btn-sm" onClick={() => act(() => post("/api/system/reverify")).then(onReload)}>
                <RefreshCw size={15} aria-hidden /> Kiểm tra lại
              </button>
            )}
          </div>
          <ul className="model-list">
            {([["asr", "Nhận giọng"], [snap.effective_tier, "Dịch"], ["tts", "Giọng đọc"]] as const).map(([id, label]) => {
              const st = snap.models[id];
              const model = sys.models.find((m) => m.id === id);
              return (
                <li key={id}>
                  <span className="model-name">
                    {label}
                    {model?.short && <small>{model.short}</small>}
                  </span>
                  <span className="model-state">
                    <StateDot state={st} />
                    {stateWord(st, snap.fake)}
                  </span>
                </li>
              );
            })}
          </ul>
          {sys.tiers.length > 1 && snap.pair === "vi-en" && (
            <div className="set-row">
              <label className="set-label" htmlFor="mt-tier">Dịch Việt ⇄ Anh</label>
              <select id="mt-tier" className="select" value={snap.model_tier}
                disabled={snap.busy || snap.continuous.active || snap.batch?.state === "running"}
                onChange={(e) => onSetting({ model_tier: e.target.value })}>
                {sys.tiers.map((t) => (
                  <option key={t.id} value={t.id} disabled={!snap.fake && sys.models.some((m) => m.id === t.id && !m.exists)}>
                    {t.label}
                  </option>
                ))}
              </select>
            </div>
          )}
          <p className="muted small">
            Cổng an toàn: {sys.settings.safety_gate === "block" ? "chặn câu sai số, liều, phủ định" : "cảnh báo vàng"}
          </p>
          {sys.manifest_verifying && <p className="muted small">Đang kiểm tra mô hình…</p>}
          {snap.tts_note && <p className="form-err">{snap.tts_note}</p>}
        </section>

        <section className="panel sys-card">
          <div className="chart-head">
            <h2>Độ trễ trong phiên</h2>
            <span className={`chip ${L.simulated ? "chip-warn" : "chip-info"}`}>{L.simulated ? "giả lập" : "đo trên máy này"}</span>
          </div>
          {L.total || L.mt ? (
            <>
              <div className="table-scroll">
                <table className="lat-table">
                  <thead>
                    <tr>
                      <th />
                      <th>Trung vị</th>
                      <th>p95</th>
                      <th>Chậm nhất</th>
                      <th>Số lượt</th>
                    </tr>
                  </thead>
                  <tbody>
                    {row("Hết câu → có tiếng", L.total)}
                    {row("Nhận dạng", L.asr)}
                    {row("Dịch + kiểm tra", L.mt)}
                    {row("Đến âm thanh đầu", L.tts_first)}
                  </tbody>
                </table>
              </div>
              {L.total && (
                <p className="lat-goal">
                  <strong className="num">
                    {L.under_2s}/{L.total.n}
                  </strong>{" "}
                  lượt dưới 2 giây.
                </p>
              )}
            </>
          ) : (
            <div className="empty">
              <strong>Chưa có số đo</strong>
            </div>
          )}
        </section>

        <section className="panel sys-card">
          <h2>Máy chạy</h2>
          <dl className="kv">
            <dt>Phần cứng</dt>
            <dd>{sys.hardware}</dd>
            <dt>Hệ điều hành</dt>
            <dd>{sys.host.platform}</dd>
            {sys.host.cpu_count && (
              <>
                <dt>CPU</dt>
                <dd>
                  {sys.host.processor || "CPU"} · {sys.host.cpu_count} luồng
                </dd>
                <dt>RAM</dt>
                <dd className="num">
                  {sys.host.ram_free_gb} GB trống / {sys.host.ram_total_gb} GB
                </dd>
                <dt>Bộ nhớ app</dt>
                <dd className="num">
                  giao diện {sys.host.server_rss_mb} MB{sys.host.worker_rss_mb ? ` · model ${sys.host.worker_rss_mb} MB` : ""}
                </dd>
              </>
            )}
            <dt>Mạng</dt>
            <dd>{sys.offline.bind}</dd>
            <dt>Phiên bản</dt>
            <dd>{sys.app_version}</dd>
          </dl>
        </section>

        {sys.placement && <PlacementCard p={sys.placement} />}

        <section className="panel sys-card">
          <h2>Nhật ký ẩn danh</h2>
          <p className="muted small">Chỉ độ dài câu, thời gian và mã an toàn; không ghi nội dung bệnh nhân.</p>
          {sys.audit.length ? <pre className="audit">{sys.audit.slice(-20).join("\n")}</pre> : <p className="muted">Chưa có lượt nào.</p>}
        </section>
      </div>
      <p className="disclaimer sys-disclaimer">{sys.release_banner}</p>
    </>
  );
}
