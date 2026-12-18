import { useCallback, useEffect, useRef, useState } from "react";
import { Bluetooth, Check, Search, Speaker } from "lucide-react";
import { Dots } from "../ui";

type Device = { address: string; name: string; connected: boolean; active: boolean; paired: boolean };
type Status = { powered: boolean; devices: Device[]; error?: string };
type Request =
  | { action: "scan" | "status" }
  | { action: "connect" | "disconnect"; address: string }
  | { action: "power"; enabled: boolean };
type Handler = { postMessage(message: string): Promise<string> };

const messages: Record<string, string> = {
  pair: "Không ghép đôi được. Hãy bật lại chế độ ghép đôi trên loa rồi thử lại.",
  missing: "Loa không còn trong danh sách. Hãy tìm lại.",
  audio: "Chưa chọn được loa làm đầu ra. Hãy thử kết nối lại.",
  connect: "Không kết nối được. Hãy bật loa và ngắt loa khỏi thiết bị khác.",
  off: "Bluetooth đang tắt.",
};

/** Only mounted on the RB3 kiosk. Opening Settings never starts discovery. */
export function BluetoothSettings({ handler, onOutput }: { handler: Handler; onOutput: () => void }) {
  const [status, setStatus] = useState<Status | null>(null);
  const [pending, setPending] = useState<Request | null>(null);
  const [error, setError] = useState("");
  const [scanned, setScanned] = useState(false);
  const [confirmOff, setConfirmOff] = useState(false);
  const [loading, setLoading] = useState(true);
  const inFlight = useRef<Promise<void> | null>(null);
  const run = useCallback(async (command: Request) => {
    const passive = command.action === "status";
    if (!passive) {
      setError("");
      setPending(command);
    }
    try {
      const next: Status = JSON.parse(await handler.postMessage(JSON.stringify(command)));
      setStatus(next);
      if (!next.powered) setConfirmOff(false);
      if (!passive) {
        if (next.error) setError(messages[next.error] ?? "Không thực hiện được thao tác Bluetooth. Hãy thử lại.");
        setScanned(command.action === "scan" && !next.error);
        if (command.action !== "scan") onOutput();
      }
    } catch {
      setStatus(null);
      setConfirmOff(false);
    } finally {
      setLoading(false);
      if (!passive) setPending(null);
    }
  }, [handler, onOutput]);

  // Deliver taps that arrive while a background refresh is using the Bluetooth worker.
  const request = useCallback((command: Request) => {
    if (command.action === "status" && inFlight.current) return;
    const task = inFlight.current ? inFlight.current.then(() => run(command)) : run(command);
    inFlight.current = task;
    void task.finally(() => { if (inFlight.current === task) inFlight.current = null; });
  }, [run]);

  useEffect(() => {
    const refresh = () => { if (!document.hidden) void request({ action: "status" }); };
    refresh();
    const interval = window.setInterval(refresh, 5000);
    return () => window.clearInterval(interval);
  }, [request]);

  const locked = !!pending || confirmOff;
  const known = status?.devices.filter((d) => d.paired || d.connected) ?? [];
  const nearby = status?.devices.filter((d) => !d.paired && !d.connected) ?? [];
  const renderDevice = (d: Device) => {
    const label = d.connected ? "Dùng loa này" : d.paired ? "Kết nối" : "Ghép đôi và kết nối";
    const updating = pending && "address" in pending && pending.address === d.address;
    return (
      <li className={d.active ? "is-active" : ""} key={d.address}>
        <div className="bt-device">
          {d.active ? <Check size={19} aria-hidden /> : <Speaker size={18} aria-hidden />}
          <div>
            <bdi className="set-label" translate="no" id={`bt-${d.address}`}>{d.name}</bdi>
            <div className="muted small">
              {d.active ? <strong>Đang dùng</strong> : d.connected ? <span>Đã kết nối</span> : null}
              {status?.devices.some((other) => other.address !== d.address && other.name === d.name) &&
                <span translate="no">ID · {d.address.slice(-8)}</span>}
            </div>
          </div>
        </div>
        <div className="bt-actions">
          {!d.active && (
            <button type="button" className="btn btn-quiet" disabled={locked} aria-describedby={`bt-${d.address}`}
              onClick={() => request({ action: "connect", address: d.address })}>
              {updating && pending.action === "connect" ? "Đang kết nối…" : label}
            </button>
          )}
          {d.connected && (
            <button type="button" className="btn btn-quiet" disabled={locked} aria-describedby={`bt-${d.address}`}
              onClick={() => request({ action: "disconnect", address: d.address })}>
              {updating && pending.action === "disconnect" ? "Đang ngắt…" : "Ngắt kết nối"}
            </button>
          )}
        </div>
      </li>
    );
  };

  return (
    <section className="panel set-card bt-settings" aria-labelledby="set-bluetooth">
      <div className="bt-heading">
        <h2 id="set-bluetooth"><Bluetooth aria-hidden />Bluetooth</h2>
        {status && (
          <label className="switch">
            <input type="checkbox" role="switch" aria-labelledby="set-bluetooth" checked={status.powered}
              disabled={locked} onChange={(e) => {
                if (e.target.checked) void request({ action: "power", enabled: true });
                else setConfirmOff(true);
              }} />
          </label>
        )}
      </div>
      {loading ? <Dots /> : !status ? (
        <div className="bt-heading" role="status">
          <span className="muted small">Bluetooth chưa sẵn sàng</span>
          <button type="button" className="btn btn-quiet" onClick={() => request({ action: "status" })}>Thử lại</button>
        </div>
      ) : !status.powered ? (
        <p className="muted small">Bật Bluetooth để tìm và kết nối loa.</p>
      ) : (
        <>
          {confirmOff && (
            <div className="bt-confirm" role="alert">
              <p>Tắt Bluetooth sẽ ngắt tất cả thiết bị Bluetooth trên bo.</p>
              <div className="bt-actions">
                <button className="btn btn-quiet" type="button" onClick={() => setConfirmOff(false)}>Hủy</button>
                <button className="btn btn-stop" type="button" onClick={() => {
                  setConfirmOff(false);
                  void request({ action: "power", enabled: false });
                }}>Tắt Bluetooth</button>
              </div>
            </div>
          )}
          <div className="bt-heading">
            <span className="muted small">Bật chế độ ghép đôi trên loa.</span>
            <button type="button" className="btn btn-primary" disabled={locked} onClick={() => request({ action: "scan" })}>
              {pending?.action === "scan" ? <><Dots /> Đang tìm…</> : <><Search size={17} aria-hidden /> Tìm loa</>}
            </button>
          </div>
          {known.length > 0 && <div>
            <h3>Loa đã lưu</h3>
            <ul>{known.map(renderDevice)}</ul>
          </div>}
          {(nearby.length > 0 || scanned) && <div>
            <h3>Loa ở gần</h3>
            {nearby.length ? <ul>{nearby.map(renderDevice)}</ul> :
              <p className="muted small" role="status">Không tìm thấy loa mới.</p>}
          </div>}
        </>
      )}
      {error && <p className="set-note" role="alert">{error}</p>}
    </section>
  );
}
