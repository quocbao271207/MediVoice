// Build-specific picker. Switching a target should leave the signer, consent and preview intact.
import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowRight, ChevronLeft, ChevronRight, ListVideo, Search, X } from "lucide-react";
import { recordingProgress } from "../sign/recorder.ts";
import { filterRecordings, nextRecording, recordingQueue, type QueueFilter } from "../sign/recordQueue.ts";
import { loadReverseCatalog } from "../sign/reverse.ts";
import type { Practice } from "./SignPractice";
import "../sign/recording.css";

const FILTERS = [
  ["pending", "Cần quay"],
  ["all", "Tất cả"],
  ["recorded", "Đã quay"],
  ["published", "Đã có video mẫu"],
] as const;
const PAGE_SIZE = 36;

/** Key by pack so filters, progress and published labels never cross sign languages. */
export function RecordCatalog({ p, busy }: { p: Practice; busy: boolean }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const [filter, setFilter] = useState<QueueFilter>("pending");
  const [category, setCategory] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const [counts, setCounts] = useState<Record<string, number> | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [published, setPublished] = useState(() => new Set<string>());

  useEffect(() => {
    let active = true;
    void loadReverseCatalog(p.pack.id === "asl" ? "asl" : "vsl").then((catalog) => {
      if (active) setPublished(new Set(catalog.items.filter((s) => !!s.videoUrl).map((s) => s.label.normalize("NFC"))));
    }).catch(() => { /* built-in videos are also flagged on each guide sign */ });
    return () => { active = false; };
  }, [p.pack.id]);

  useEffect(() => {
    if (busy) return;
    let active = true;
    void recordingProgress(p.pack.id).then((data) => {
      if (active) {
        setCounts(data);
        setUnavailable(false);
      }
    }).catch(() => {
      if (active) {
        setUnavailable(true);
        setCounts(null);
        setFilter("all");
      }
    });
    return () => { active = false; };
  }, [p.pack.id, busy, refresh]);

  const queue = useMemo(() => recordingQueue(p.signs ?? [], counts ?? {}, published), [p.signs, counts, published]);
  const cats = useMemo(() => {
    const ids = new Set(queue.map((r) => r.sign.cat));
    return p.cats.filter((c) => ids.has(c.id));
  }, [p.cats, queue]);
  const pending = queue.filter((r) => r.pending && (!category || r.sign.cat === category)).length;
  const next = nextRecording(queue, p.index, category);
  const results = filterRecordings(queue, filter, category, query);
  const pages = Math.max(1, Math.ceil(results.length / PAGE_SIZE));
  const current = Math.min(page, pages - 1);
  useEffect(() => { list.current?.scrollTo(0, 0); }, [current, filter, category, query]);
  const openCatalog = () => {
    setRefresh((v) => v + 1);
    dialog.current?.showModal();
    search.current?.focus();
    search.current?.select();
  };
  const pick = (label: string) => {
    if (busy) return;
    dialog.current?.close();
    p.pick(label);
    // Free Space for the Quay shortcut instead of opening the picker again.
    if (document.activeElement instanceof HTMLButtonElement) document.activeElement.blur();
  };
  const move = (offset: number) => {
    p.move(offset);
    if (document.activeElement instanceof HTMLButtonElement) document.activeElement.blur();
  };
  return (
    <div className="pr-topbar rc-actions">
      <button className="btn btn-soft btn-sm" disabled={busy || !queue.length} onClick={openCatalog}>
        <ListVideo size={17} aria-hidden /> Danh mục {p.pack.short} · {queue.length}
      </button>
      <div className="pr-stepper">
        <button className="btn btn-quiet btn-sm" onClick={() => move(-1)} disabled={busy || queue.length < 2} aria-label="Kí hiệu trước">
          <ChevronLeft size={16} aria-hidden /> Trước
        </button>
        <button className="btn btn-quiet btn-sm" onClick={() => move(1)} disabled={busy || queue.length < 2} aria-label="Kí hiệu sau">
          Sau <ChevronRight size={16} aria-hidden />
        </button>
      </div>
      <div className="rc-next">
        <span aria-live="polite">
          {unavailable ? "Chưa đọc được số lần quay" : counts ? `${pending} mục cần quay` : "Đang đọc danh mục…"}
          {category && ` · ${cats.find((c) => c.id === category)?.vi}`}
        </span>
        <button className="btn btn-primary btn-sm" disabled={busy || !next || !counts}
          onClick={() => next && pick(next.sign.label)} title={next?.sign.label}>
          Mục chưa quay <ArrowRight size={16} aria-hidden />
        </button>
      </div>
      <dialog ref={dialog} className="rc-dialog" aria-labelledby="rc-heading">
        <div className="rc-dialog-body">
          <div className="rc-title-row">
            <h2 id="rc-heading">Chọn kí hiệu để quay · {p.pack.short}</h2>
            <button onClick={() => dialog.current?.close()} className="btn btn-quiet btn-sm" aria-label="Đóng danh mục"><X size={20} aria-hidden /></button>
          </div>
          <div className="rc-filter-row">
            <label>
              <Search size={18} aria-hidden />
              <input type="search" ref={search} placeholder="Tìm tên có dấu hoặc không dấu" aria-label="Tìm kí hiệu"
                value={query} onChange={(e) => { setQuery(e.target.value); setPage(0); }} />
            </label>
            <select value={category} aria-label="Chọn nhóm" onChange={(e) => { setCategory(e.target.value); setPage(0); }}>
              <option value="">Tất cả nhóm</option>
              {cats.map((c) => <option key={c.id} value={c.id}>{c.vi}</option>)}
            </select>
          </div>
          <div className="rc-filter-tabs" role="group" aria-label="Tình trạng video">
            {FILTERS.map(([key, name]) => (
              <button key={key} className="btn btn-sm" aria-pressed={filter === key}
                disabled={!counts && (key === "pending" || key === "recorded")}
                onClick={() => { setFilter(key); setPage(0); }}>{name}</button>
            ))}
          </div>
          <p className="rc-note">
            {unavailable ? "Chưa đọc được thư mục quay. Hãy mở bản quay bằng tệp .bat." :
              "Bộ lọc Cần quay bỏ qua các mục đã có video mẫu hoặc bản quay trên máy. Hãy duyệt video trước khi đưa vào chiều chữ → kí hiệu."}
          </p>
          <div className="rc-list" ref={list}>
            {results.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE).map((r) => (
              <button key={r.sign.label} className="rc-card" aria-current={p.target === r.sign ? "true" : undefined}
                onClick={() => pick(r.sign.label)}>
                <strong lang={p.labelLang}>{r.sign.label}</strong>
                {p.pack.id === "asl" && r.sign.vi && r.sign.vi !== r.sign.label && <span>{r.sign.vi}</span>}
                <small className={r.recorded || r.hasVideo ? "rc-done" : ""}>
                  {r.recorded > 0 && `Đã quay ${r.recorded} lần`}
                  {r.recorded > 0 && r.hasVideo && " · "}
                  {r.hasVideo && "Có video mẫu"}
                  {r.pending && "Hướng dẫn bằng chữ"}
                </small>
              </button>
            ))}
            {!results.length && (
              <div className="rc-empty">
                <p>Không có kí hiệu phù hợp với bộ lọc.</p>
                <button className="btn btn-soft btn-sm" onClick={() => { setQuery(""); setCategory(""); setFilter("all"); setPage(0); }}>
                  Xem toàn bộ
                </button>
              </div>
            )}
          </div>
          <div className="rc-title-row">
            <span role="status">{results.length} kí hiệu · Trang {current + 1}/{pages}</span>
            <div className="pr-stepper">
              <button className="btn btn-quiet btn-sm" aria-label="Trang trước" disabled={!current} onClick={() => setPage(current - 1)}><ChevronLeft size={17} aria-hidden /></button>
              <button className="btn btn-quiet btn-sm" aria-label="Trang sau" disabled={current + 1 >= pages} onClick={() => setPage(current + 1)}><ChevronRight size={17} aria-hidden /></button>
            </div>
          </div>
        </div>
      </dialog>
    </div>
  );
}
