import type { Practice } from "../screens/SignPractice";
import { Dots } from "../ui";

export function PracticeGuide({ p }: { p: Practice }) {
  const target = p.target;
  return (
    <section className="panel df-box pr-ref-box" aria-label="Hướng dẫn tập kí VSL">
      <div className="pr-ref-head">
        <div className="pr-ref-title">
          <span className="pr-ref-badge">VSL</span>
          <strong className="pr-ref-name" lang="vi">{target?.label}</strong>
          {target && <span className="pr-count num">{p.index + 1}/{p.list.length}</span>}
        </div>
      </div>
      <div className="pr-ref-media booth-steps" aria-live="polite">
        {!target ? (p.error || <Dots label="đang tải" />) : (
          <>
            {target.en && target.en !== target.label && <strong lang="en">{target.en}</strong>}
            <p lang="vi">{target.cue}</p>
            {target.mark && <p className="pr-mark"><b>Động tác thêm</b> · {target.mark.how}</p>}
          </>
        )}
      </div>
    </section>
  );
}
