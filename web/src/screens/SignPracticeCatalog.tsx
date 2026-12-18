// Block-based vocabulary selector for Tập kí: each sign appears as a generous card with its
// Khôi instructional video and bold label/character, responsive
// across desktop, tablet, and phone.

import { memo, useEffect, useMemo, useState } from "react";
import { ArrowRight, CircleCheck, Pause, Play, Search, X } from "lucide-react";
import { Dots } from "../ui";
import { type GuideSign, recordingId } from "../sign/guideDraw.js";
import { normalizeSearch } from "../sign/reverse.ts";
import type { Practice } from "./SignPractice";

const MARKS_CAT = "__marks__";

export function PracticeBlockCatalog({ p, onEnterStage }: { p: Practice; onEnterStage: () => void }) {
  const [query, setQuery] = useState("");
  const [cat, setCat] = useState<string>("all");
  const [previewLabel, setPreviewLabel] = useState<string | null>(null);
  const [reducedMotion] = useState(() =>
    typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
      : false,
  );

  // Reset category filter if pack switches and category no longer exists
  useEffect(() => {
    setCat("all");
    setQuery("");
    setPreviewLabel(null);
  }, [p.pack.id]);

  const catCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const s of p.signs ?? []) {
      counts.set(s.cat, (counts.get(s.cat) ?? 0) + 1);
    }
    return counts;
  }, [p.signs]);

  const categories = useMemo(
    () => p.cats.filter((c) => (catCounts.get(c.id) ?? 0) > 0),
    [p.cats, catCounts],
  );

  const catName = useMemo(() => {
    const map = new Map<string, string>();
    for (const c of p.cats) map.set(c.id, c.vi);
    return map;
  }, [p.cats]);

  const filtered = useMemo(() => {
    const all = p.signs ?? [];
    const q = normalizeSearch(query);
    return all.filter((s) => {
      if (cat === MARKS_CAT) {
        if (!s.mark) return false;
      } else if (cat !== "all" && s.cat !== cat) {
        return false;
      }
      if (!q) return true;
      return (
        normalizeSearch(s.label).includes(q) ||
        normalizeSearch(s.vi).includes(q) ||
        normalizeSearch(s.en).includes(q)
      );
    });
  }, [p.signs, cat, query]);

  const nfc = (s: string) => s.normalize("NFC");

  return (
    <section className="pr-catalog" aria-label="Chọn kí hiệu để tập">
      <div className="pr-cat-head">
        <div className="pr-cat-top">
          <label className="pr-search">
            <Search size={18} aria-hidden />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Tìm chữ cái, số, từ vựng…"
              aria-label="Tìm chữ cái, số, từ vựng"
            />
            {query && (
              <button type="button" className="pr-search-clear" onClick={() => setQuery("")} aria-label="Xóa từ khóa">
                <X size={16} aria-hidden />
              </button>
            )}
          </label>
          {p.target && (
            <button type="button" className="btn btn-primary btn-sm pr-resume-btn" onClick={onEnterStage}>
              <span className="pr-resume-text">
                Đang chọn: <strong lang={p.labelLang}>{p.target.label}</strong>
              </span>
              <span>Vào tập</span>
              <ArrowRight size={15} aria-hidden />
            </button>
          )}
        </div>

        <div className="pr-cat-pills" role="tablist" aria-label="Nhóm kí hiệu">
          <button
            type="button"
            role="tab"
            aria-selected={cat === "all"}
            className="pr-cat-pill"
            onClick={() => setCat("all")}
          >
            <span>Tất cả</span>
            <span className="pr-cat-count num">{p.signs?.length ?? 0}</span>
          </button>
          {categories.map((c) => (
            <button
              key={c.id}
              type="button"
              role="tab"
              aria-selected={cat === c.id}
              className="pr-cat-pill"
              onClick={() => setCat(c.id)}
            >
              <span>{c.vi}</span>
              <span className="pr-cat-count num">{catCounts.get(c.id) ?? 0}</span>
            </button>
          ))}
          {p.markCount > 0 && (
            <button
              type="button"
              role="tab"
              aria-selected={cat === MARKS_CAT}
              className="pr-cat-pill"
              onClick={() => setCat(MARKS_CAT)}
            >
              <span>Động tác thêm</span>
              <span className="pr-cat-count num">{p.markCount}</span>
            </button>
          )}
        </div>
      </div>

      {!p.signs ? (
        <div className="pr-cat-empty">
          <Dots label="đang tải" />
        </div>
      ) : p.error ? (
        <div className="pr-cat-empty">
          <p role="status">{p.error}</p>
        </div>
      ) : !filtered.length ? (
        <div className="pr-cat-empty">
          <strong>Không tìm thấy kí hiệu phù hợp</strong>
          <button
            type="button"
            className="btn btn-quiet btn-sm"
            onClick={() => {
              setQuery("");
              setCat("all");
            }}
          >
            Xóa bộ lọc
          </button>
        </div>
      ) : (
        <div className="pr-block-grid">
          {filtered.map((sign) => {
            const selected = p.target?.label === sign.label;
            const done = p.practiced.has(nfc(sign.label));
            const previewing = previewLabel === sign.label;
            const tr = p.pack.id === "asl" ? sign.vi : sign.en;
            const showTr = tr && nfc(tr).toLocaleLowerCase() !== nfc(sign.label).toLocaleLowerCase() ? tr : "";
            return (
              <SignBlockCard
                key={sign.label}
                sign={sign}
                selected={selected}
                done={done}
                previewing={previewing}
                reducedMotion={reducedMotion}
                labelLang={p.labelLang}
                otherLang={p.pack.id === "asl" ? "vi" : "en"}
                subText={showTr}
                catText={catName.get(sign.cat) ?? ""}
                onSelect={() => {
                  p.pick(sign.label);
                  onEnterStage();
                }}
                onPreview={(active) => setPreviewLabel(active ? sign.label : null)}
              />
            );
          })}
        </div>
      )}
    </section>
  );
}

const SignBlockCard = memo(function SignBlockCard({
  sign,
  selected,
  done,
  previewing,
  reducedMotion,
  labelLang,
  otherLang,
  subText,
  catText,
  onSelect,
  onPreview,
}: {
  sign: GuideSign;
  selected: boolean;
  done: boolean;
  previewing: boolean;
  reducedMotion: boolean;
  labelLang: string;
  otherLang: string;
  subText: string;
  catText: string;
  onSelect: () => void;
  onPreview: (active: boolean) => void;
}) {
  const recId = recordingId(sign);
  const [imgFailed, setImgFailed] = useState(false);
  const glyph = sign.cat === "chu_cai" || sign.cat === "so";

  return (
    <article
      className={`pr-block${selected ? " is-selected" : ""}${done ? " is-done" : ""}`}
      onPointerEnter={(e) => {
        if (e.pointerType === "mouse" && !reducedMotion) onPreview(true);
      }}
      onPointerLeave={(e) => {
        if (e.pointerType === "mouse" && previewing) onPreview(false);
      }}
    >
      <div className="pr-block-media">
        {recId && !imgFailed ? (
          previewing ? (
            <video
              key={recId}
              src={`ki-hieu-vsl/${recId}.mp4`}
              poster={`ki-hieu-vsl/${recId}-1.jpg`}
              width={320}
              height={180}
              autoPlay
              loop
              muted
              playsInline
              onError={() => setImgFailed(true)}
            />
          ) : (
            <img
              src={`ki-hieu-vsl/${recId}-1.jpg`}
              alt={`Video mẫu ${sign.label}`}
              width={320}
              height={180}
              loading="lazy"
              decoding="async"
              onError={() => setImgFailed(true)}
            />
          )
        ) : (
          <div className="pr-block-fallback" aria-hidden>
            <span>{sign.label}</span>
          </div>
        )}

        <button
          type="button"
          className="pr-block-select"
          onClick={onSelect}
          aria-label={`Tập kí ${sign.label}`}
        />

        {done && (
          <span className="pr-block-done" title="Đã tập đúng" aria-label="Đã tập đúng">
            <CircleCheck size={16} aria-hidden />
          </span>
        )}
        {sign.mark && (
          <span className="pr-block-mark" title="Có động tác thêm">
            ＋
          </span>
        )}
        {recId && !imgFailed && (
          <button
            type="button"
            className="pr-block-play"
            aria-pressed={previewing}
            aria-label={previewing ? `Dừng xem thử ${sign.label}` : `Xem thử video ${sign.label}`}
            title={previewing ? "Dừng xem thử" : "Xem thử video hướng dẫn"}
            onClick={(e) => {
              e.stopPropagation();
              onPreview(!previewing);
            }}
          >
            {previewing ? <Pause size={15} aria-hidden /> : <Play size={15} aria-hidden />}
          </button>
        )}
      </div>

      <button type="button" className="pr-block-body" onClick={onSelect}>
        <span className={`pr-block-label${glyph ? " is-glyph" : ""}`} lang={labelLang}>
          {sign.label}
        </span>
        {(subText || catText) && (
          <span className="pr-block-meta">
            {subText ? <span lang={otherLang}>{subText}</span> : <span>{catText}</span>}
          </span>
        )}
      </button>
    </article>
  );
});
