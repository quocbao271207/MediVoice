import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Bluetooth, Camera, CameraOff, HeartPulse, ImageUp, Keyboard, Info, RefreshCw, ScanFace, Trash2 } from "lucide-react";
import { get, post, type Snapshot } from "../api";
import { act, toast } from "../ui";
import { useUiLang } from "../i18n";
import { frameSize, grabFrame, useCamera } from "../health/camera";
import { estimateHeartRate, pulseTrace, type RgbSample } from "../health/rppg";
import { TrendChart } from "../health/TrendChart";
import { clearHealth, validExample, type Reading } from "../healthLocal";

type Method = "photo" | "pulse" | "manual" | "ble";

const SOURCE_VI = { camera: "Ảnh máy đo", upload: "Ảnh đã chọn", manual: "Nhập tay" };

function useCopy() {
  const lang = useUiLang();
  return (vi: string, en: string) => (lang === "vi" ? vi : en);
}

function when(ts: number): string {
  const d = new Date(ts * 1000);
  const today = new Date();
  const sameDay = d.toDateString() === today.toDateString();
  const hm = d.toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" });
  if (sameDay) return `Hôm nay, ${hm}`;
  return `${d.toLocaleDateString("vi-VN", { day: "numeric", month: "numeric" })}, ${hm}`;
}

export function HealthScreen(_props: { snap: Snapshot }) {
  const copy = useCopy();
  const [method, setMethod] = useState<Method>("photo");
  const [bp, setBp] = useState<Reading[]>([]);
  const [epoch, setEpoch] = useState(0);

  const refresh = useCallback(async () => {
    const data = await act(() => get<{ items: Reading[] }>("/api/health/readings?kind=bp&limit=60"));
    if (data) setBp(data.items);
  }, []);

  useEffect(() => {
    void refresh();
    const reset = () => {
      setBp([]);
      setEpoch((value) => value + 1);
    };
    window.addEventListener("mv-health-clear", reset);
    return () => window.removeEventListener("mv-health-clear", reset);
  }, [refresh]);

  const latest = bp[0];
  const manual = () => setMethod("manual");

  return (
    <div className="page health">
      <div className="page-head">
        <div>
          <h1 className="page-title">Sức khỏe · Trạm Xa</h1>
        </div>
        <span className="chip chip-warn not-device">
          <Info size={15} aria-hidden /> Không phải thiết bị y tế · số liệu để tham khảo
        </span>
      </div>

      <div className="health-grid">
        <section key={epoch} className="panel measure" aria-label="Đo mới">
          <div className="segmented segmented-sm method-tabs" role="tablist" aria-label="Cách đo">
            {(
              [
                ["photo", Camera, "Chụp máy đo"],
                ["pulse", ScanFace, "Mạch camera"],
                ["manual", Keyboard, "Nhập tay"],
                ["ble", Bluetooth, "Bluetooth"],
              ] as const
            ).map(([id, Icon, label]) => (
              <button key={id} role="tab" aria-pressed={method === id} aria-selected={method === id} onClick={() => setMethod(id)}>
                <Icon size={16} aria-hidden />
                {label}
              </button>
            ))}
          </div>
          {method === "photo" && <PhotoReader onSaved={refresh} manual={manual} />}
          {method === "pulse" && <PulseCam manual={manual} />}
          {method === "manual" && (
            <div className="measure-body">
              <p className="measure-hint">
                {copy("Chỉ nhập số liệu giả định. Dữ liệu sẽ mất khi tải lại trang.", "Use made-up values only. Reloading clears the data.")}
              </p>
              <BpForm source="manual" onSaved={refresh} />
            </div>
          )}
          {method === "ble" && (
            <div className="measure-body">
              <div className="empty ble-empty">
                <Bluetooth size={30} aria-hidden />
                <strong>{copy("Bluetooth cần bản cài MediVoice", "Bluetooth requires the installed MediVoice app")}</strong>
                {copy("Bản web không ghép nối với máy đo. Bạn có thể thử nhập tay.", "This web demo does not pair with monitors. Try manual entry.")}
                <button className="btn btn-quiet" onClick={manual}><Keyboard size={17} aria-hidden /> Nhập tay</button>
              </div>
            </div>
          )}
        </section>

        <section className="health-side" aria-label="Kết quả và xu hướng">
          <div className="panel latest">
            {latest ? (
              <>
                <div className="latest-top">
                  <span className="field-label">Huyết áp gần nhất</span>
                  <span className="latest-when">
                    {when(latest.ts)} · {SOURCE_VI[latest.source] ?? latest.source}
                  </span>
                </div>
                <div className="latest-value">
                  <span className="bp-big num">
                    {latest.values.systolic}/{latest.values.diastolic}
                  </span>
                  <span className="unit">mmHg</span>
                  {latest.values.pulse ? (
                    <span className="pulse-small num">
                      <HeartPulse size={18} aria-hidden /> {latest.values.pulse} <span className="unit">lần/phút</span>
                    </span>
                  ) : null}
                </div>
                <p className="baseline-line">
                  {copy("Dữ liệu thực hành trong phiên này, không có đánh giá y tế.", "Practice data for this session only. No medical assessment.")}
                </p>
              </>
            ) : (
              <div className="empty">
                <strong>Chưa có lần đo nào</strong>
                {copy("Chọn Nhập tay để thử với số liệu giả định.", "Select Manual entry to try an example.")}
              </div>
            )}
          </div>

          {bp.length >= 2 && (
            <div className="panel chart-panel">
              <div className="chart-head">
                <h2>Huyết áp các lần đo</h2>
                <span className="chart-note">{copy("Trong phiên này", "This session")}</span>
              </div>
              <TrendChart readings={bp.slice(0, 30).reverse()} baseline={null} />
            </div>
          )}

          <div className="panel history">
            <div className="chart-head">
              <h2>Lịch sử</h2>
              {bp.length > 0 && (
                <button className="btn btn-ghost btn-sm" onClick={clearHealth} aria-label={copy("Xóa lịch sử", "Clear history")}>
                  <Trash2 size={15} aria-hidden /> {copy("Xóa", "Clear")}
                </button>
              )}
              <button className="btn btn-ghost btn-sm" onClick={() => void refresh()}>
                <RefreshCw size={15} aria-hidden /> Làm mới
              </button>
            </div>
            {bp.length === 0 ? (
              <p className="muted">Các lần đo đã lưu sẽ hiện ở đây.</p>
            ) : (
              <div className="table-scroll">
                <table className="htable">
                  <thead><tr><th>Thời gian</th><th>Chỉ số</th><th>Nguồn</th></tr></thead>
                  <tbody>
                    {bp.map((r) => (
                      <tr key={r.id}>
                        <td>{when(r.ts)}</td>
                        <td className="num">
                          <strong>{r.values.systolic}/{r.values.diastolic}</strong> mmHg
                          {r.values.pulse ? ` · ${copy("mạch", "pulse")} ${r.values.pulse}` : ""}
                        </td>
                        <td className="muted">{SOURCE_VI[r.source]}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}


function CameraPreview({ cam, mirror }: { cam: ReturnType<typeof useCamera>; mirror?: boolean }) {
  const className = mirror ? "camera-feed mirror" : "camera-feed";
  return (
    <>
      <video className={className} ref={cam.videoRef} muted playsInline aria-label="Hình camera" />
      {cam.state === "starting" && <div className="viewport-msg">Đang mở camera…</div>}
      {cam.state === "error" && <div role="alert" className="viewport-msg viewport-err">{cam.error}</div>}
    </>
  );
}

function CameraToggle({ on, setOn, manual, error }: {
  on: boolean; setOn: (on: boolean) => void; manual: () => void; error: boolean;
}) {
  const copy = useCopy();
  return (
    <>
      {error && <button className="btn btn-primary" onClick={manual}><Keyboard size={17} aria-hidden /> Nhập tay</button>}
      {on ? (
        <button className="btn btn-quiet" onClick={() => setOn(false)}>
          <CameraOff size={17} aria-hidden /> {copy("Đóng camera", "Close camera")}
        </button>
      ) : (
        <button className="btn btn-primary btn-lg" onClick={() => setOn(true)}>
          <Camera size={19} aria-hidden /> {copy("Mở camera", "Open camera")}
        </button>
      )}
    </>
  );
}

function PhotoReader({ onSaved, manual }: { onSaved: () => void; manual: () => void }) {
  const copy = useCopy();
  const [on, setOn] = useState(false);
  const [file, setFile] = useState<Blob | null>(null);
  const [image, setImage] = useState("");
  const [source, setSource] = useState<"camera" | "upload">("camera");
  const cam = useCamera(on, "environment");
  const upload = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!file) {
      setImage("");
      return;
    }
    const url = URL.createObjectURL(file);
    setImage(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  const review = (blob: Blob, src: "camera" | "upload") => {
    setOn(false);
    setSource(src);
    setFile(blob);
  };

  const capture = async () => {
    const v = cam.frame();
    if (!v) return;
    const blob = await act(() => grabFrame(v));
    if (blob && v.srcObject) review(blob, "camera");
  };

  return (
    <div className="measure-body">
      <p className="measure-note">
        <Info size={15} aria-hidden />
        {copy("Dùng ảnh mẫu và nhập số bằng tay. Bản web chỉ hiển thị ảnh trên máy, không tự đọc số.",
          "Use a sample image and type the values. This demo previews the image locally without reading values.")}
      </p>
      {!file ? (
        <>
          <div className="viewport">
            <CameraPreview cam={cam} />
            {!on && <div className="viewport-msg">{copy("Mở camera hoặc chọn ảnh mẫu từ máy.", "Open the camera or choose a sample image.")}</div>}
            {cam.state === "on" && <div className="frame-guide" aria-hidden><span>Đặt màn hình máy đo vào khung</span></div>}
          </div>
          <div className="measure-actions">
            <button className="btn btn-quiet" onClick={() => upload.current?.click()}>
              <ImageUp size={17} aria-hidden /> {copy("Chọn ảnh", "Choose image")}
            </button>
            <CameraToggle on={on} setOn={setOn} manual={manual} error={cam.state === "error"} />
            {cam.state === "on" && (
              <button className="btn btn-primary btn-lg" onClick={capture}>
                <Camera size={19} aria-hidden /> {copy("Chụp ảnh", "Take photo")}
              </button>
            )}
          </div>
        </>
      ) : (
        <div className="review">
          <div className="shot">
            {image && <img src={image} alt="Ảnh máy đo" onError={() => {
              toast(copy("Không mở được ảnh. Chọn ảnh khác.", "Cannot open this image. Try another."));
              setFile(null);
            }} />}
          </div>
          <div className="review-form">
            <BpForm source={source} onSaved={() => { onSaved(); setFile(null); }}
              extra={<button className="btn btn-ghost" onClick={() => setFile(null)}>{copy("Bỏ ảnh", "Remove image")}</button>} />
          </div>
        </div>
      )}
      <input ref={upload} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={(e) => {
        const f = e.target.files?.[0];
        e.target.value = "";
        if (!f) return;
        if (!["image/jpeg", "image/png", "image/webp"].includes(f.type)) {
          toast(copy("Hãy chọn ảnh PNG, JPEG hoặc WebP.", "Choose a PNG, JPEG or WebP image."));
          return;
        }
        review(f, "upload");
      }} />
    </div>
  );
}

function BpForm({ source, onSaved, extra }: { source: Reading["source"]; onSaved: () => void; extra?: React.ReactNode }) {
  const copy = useCopy();
  const [sys, setSys] = useState("");
  const [dia, setDia] = useState("");
  const [pulse, setPulse] = useState("");
  const [saving, setSaving] = useState(false);
  const s = Number(sys);
  const d = Number(dia);
  const valid = validExample(s, d, pulse ? Number(pulse) : null);
  const problem = sys && dia && !valid && copy("Kiểm tra lại các số đã nhập.", "Check your sample values.");

  const save = async () => {
    setSaving(true);
    const res = await act(() =>
      post("/api/health/readings", {
        kind: "bp",
        source,
        values: { systolic: s, diastolic: d, pulse: pulse ? Number(pulse) : null },
      }),
    );
    setSaving(false);
    if (res) {
      toast(copy("Đã lưu trong phiên.", "Saved for this session."));
      onSaved();
      setSys("");
      setDia("");
      setPulse("");
    }
  };

  return (
    <div className="bp-form">
      <div className="bp-fields">
        <label>
          <span className="field-label">Tâm thu (SYS)</span>
          <input className="bp-input num" autoComplete="off" inputMode="numeric" value={sys} onChange={(e) => setSys(e.target.value.replace(/\D/g, "").slice(0, 3))} aria-describedby="bp-unit" />
        </label>
        <span className="bp-slash" aria-hidden>
          /
        </span>
        <label>
          <span className="field-label">Tâm trương (DIA)</span>
          <input className="bp-input num" autoComplete="off" inputMode="numeric" value={dia} onChange={(e) => setDia(e.target.value.replace(/\D/g, "").slice(0, 3))} aria-describedby="bp-unit" />
        </label>
        <label className="bp-pulse">
          <span className="field-label">Mạch</span>
          <input className="bp-input num" autoComplete="off" inputMode="numeric" value={pulse} onChange={(e) => setPulse(e.target.value.replace(/\D/g, "").slice(0, 3))} />
        </label>
      </div>
      <p id="bp-unit" className="muted small">
        mmHg · mạch (lần/phút)
      </p>
      {problem && <p className="form-err">{problem}</p>}
      <div className="measure-actions">
        {extra}
        <button className="btn btn-primary btn-lg" onClick={save} disabled={!valid || saving}>
          Lưu chỉ số
        </button>
      </div>
    </div>
  );
}

const PULSE_SECONDS = 20;

function PulseCam({ manual }: { manual: () => void }) {
  const copy = useCopy();
  const [on, setOn] = useState(false);
  const cam = useCamera(on, "user");
  const [phase, setPhase] = useState<"ready" | "measuring" | "done">("ready");
  const [progress, setProgress] = useState(0);
  const [trace, setTrace] = useState<number[]>([]);
  const [est, setEst] = useState<{ bpm: number; quality: number } | null>(null);
  const samples = useRef<RgbSample[]>([]);
  const raf = useRef(0);

  useEffect(() => () => cancelAnimationFrame(raf.current), []);

  useEffect(() => {
    if (phase === "measuring" && cam.state !== "on") {
      cancelAnimationFrame(raf.current);
      samples.current = [];
      setPhase("ready");
      setProgress(0);
      setTrace([]);
    }
  }, [cam.state, phase]);

  const start = () => {
    const v = cam.frame();
    if (!v) return;
    samples.current = [];
    setEst(null);
    setTrace([]);
    setPhase("measuring");
    const c = document.createElement("canvas");
    c.width = 48;
    c.height = 48;
    const ctx = c.getContext("2d", { willReadFrequently: true })!;
    const t0 = performance.now();
    let lastTrace = 0;
    let shown = -1;
    const tick = () => {
      const now = performance.now();
      const { width: w, height: h } = frameSize(v);
      if (w && h) {
        // Forehead and cheeks: the middle of the oval guide.
        ctx.drawImage(v, w * 0.38, h * 0.22, w * 0.24, h * 0.36, 0, 0, 48, 48);
        const d = ctx.getImageData(0, 0, 48, 48).data;
        let r = 0;
        let g = 0;
        let b = 0;
        for (let i = 0; i < d.length; i += 4) {
          r += d[i];
          g += d[i + 1];
          b += d[i + 2];
        }
        const n = d.length / 4;
        samples.current.push({ t: now, r: r / n, g: g / n, b: b / n });
      }
      const elapsed = (now - t0) / 1000;
      // Whole-percent steps: the bar and the countdown re-render 5 times a second, not on
      // every camera frame.
      const step = Math.min(1, Math.floor((elapsed / PULSE_SECONDS) * 100) / 100);
      if (step !== shown) {
        shown = step;
        setProgress(step);
      }
      if (now - lastTrace > 500 && samples.current.length > 60) {
        lastTrace = now;
        const tr = pulseTrace(samples.current.slice(-30 * 8));
        setTrace(tr.slice(-30 * 6));
      }
      if (elapsed >= PULSE_SECONDS) {
        const e = estimateHeartRate(samples.current);
        setEst(Number.isFinite(e.bpm) ? { bpm: e.bpm, quality: e.quality } : { bpm: NaN, quality: 0 });
        samples.current = [];
        setTrace([]);
        setPhase("done");
        setOn(false);
        return;
      }
      raf.current = requestAnimationFrame(tick);
    };
    raf.current = requestAnimationFrame(tick);
  };

  const qWord = !est ? "" : est.quality >= 0.6 ? "Tín hiệu tốt" : est.quality >= 0.35 ? "Tín hiệu tạm được" : "Tín hiệu yếu";
  const path = useMemo(() => {
    if (trace.length < 2) return "";
    const min = Math.min(...trace);
    const max = Math.max(...trace);
    const span = max - min || 1;
    return trace
      .map((v, i) => `${i ? "L" : "M"}${((i / (trace.length - 1)) * 100).toFixed(2)},${(36 - ((v - min) / span) * 32).toFixed(2)}`)
      .join(" ");
  }, [trace]);

  return (
    <div className="measure-body">
      <div className="viewport viewport-face">
        <CameraPreview cam={cam} mirror />
        {!on && <div className="viewport-msg">{phase === "done"
          ? copy("Đã kết thúc thử nghiệm. Camera đã tắt.", "Experiment complete. Camera is off.")
          : copy("Mở camera trước để thử ước tính mạch.", "Open the front camera to try pulse estimation.")}</div>}
        {cam.state === "on" && <div className="face-guide" aria-hidden />}
        {phase === "measuring" && (
          <div className="pulse-progress" aria-hidden>
            <span style={{ transform: `scaleX(${progress})` }} />
          </div>
        )}
      </div>
      {phase === "measuring" && (
        <div className="trace">
          <svg viewBox="0 0 100 40" preserveAspectRatio="none" aria-label="Sóng mạch ước tính từ camera">
            <path d={path} />
          </svg>
          <span className="muted small num">Giữ yên mặt · còn {Math.ceil(PULSE_SECONDS * (1 - progress))} giây</span>
        </div>
      )}
      {phase === "done" && est && (
        <div className={`pulse-result ${est.quality < 0.35 ? "weak" : ""}`}>
          {Number.isFinite(est.bpm) && est.quality >= 0.35 ? (
            <>
              <span className="bp-big num">{est.bpm}</span>
              <span className="unit">lần/phút</span>
              <span className={`chip ${est.quality >= 0.6 ? "chip-ok" : est.quality >= 0.35 ? "chip-warn" : "chip-bad"}`}>
                {qWord} · {Math.round(est.quality * 100)}%
              </span>
            </>
          ) : (
            <span>Chưa đủ dữ liệu. Giữ yên và đủ sáng rồi đo lại.</span>
          )}
        </div>
      )}
      <div className="measure-actions">
        <CameraToggle on={on} manual={manual} error={cam.state === "error"} setOn={(enabled) => {
          cancelAnimationFrame(raf.current);
          samples.current = [];
          setPhase("ready");
          setEst(null);
          setTrace([]);
          setProgress(0);
          setOn(enabled);
        }} />
        {cam.state === "on" && (
          <button className="btn btn-primary btn-lg" onClick={start} disabled={phase === "measuring"}>
            <HeartPulse size={19} aria-hidden /> {copy("Đo 20 giây", "Measure for 20 seconds")}
          </button>
        )}
      </div>
      <p className="measure-hint">
        {copy("Giữ yên mặt trong khung oval, đủ sáng. Ước tính thử nghiệm trên máy, không lưu ảnh hay kết quả.",
          "Keep your face still inside the oval in good light. Experimental estimate only. No images or results are saved.")}
      </p>
    </div>
  );
}
