import { useMemo, useRef, useState } from "react";
import { PracticeVideoBox, type Practice } from "../screens/SignPractice";
import { Dots, toast } from "../ui";
import { localForms } from "./guideData.ts";

export function PracticeGuide({ p }: { p: Practice }) {
  const input = useRef<HTMLInputElement>(null);
  const [loaded, setLoaded] = useState<Awaited<ReturnType<typeof localForms>>>();
  const [animate, setAnimate] = useState(false);
  const target = p.target;
  const forms = target && loaded?.[p.pack.id].get(target.label);
  const illustrated = useMemo(() => target && forms?.length ? { ...target, forms } : null, [target, forms]);
  const other = p.pack.id === "asl" ? "vi" : "en";

  async function open(file: File) {
    try {
      setLoaded(await localForms(file));
      setAnimate(true);
    } catch (error) {
      toast(error instanceof Error ? error.message : "Không mở được hướng dẫn.");
    }
  }

  if (animate && illustrated) {
    return (
      <div className="booth-illustration">
        <PracticeVideoBox p={{ ...p, target: illustrated }} />
        <button className="btn btn-quiet btn-sm" onClick={() => setAnimate(false)}>Xem hướng dẫn bằng chữ</button>
      </div>
    );
  }
  return (
    <section className="panel df-box pr-ref-box" aria-label="Hướng dẫn tập kí">
      <div className="pr-ref-head">
        <div className="pr-ref-title">
          <span className="pr-ref-badge">{p.pack.short}</span>
          <strong className="pr-ref-name" lang={p.labelLang}>{target?.label}</strong>
          {target && <span className="pr-count num">{p.index + 1}/{p.list.length}</span>}
        </div>
      </div>
      <div className="pr-ref-media booth-steps" aria-live="polite">
        {!target ? (p.error || <Dots label="đang tải" />) : (
          <>
            {target[other] !== target.label && <strong lang={other}>{target[other]}</strong>}
            <p lang="vi">{target.cue}</p>
            {target.mark && <p className="pr-mark"><b>Động tác thêm cho bản thử</b> · {target.mark.how}</p>}
          </>
        )}
      </div>
      <input type="file" accept=".html" ref={input} hidden onChange={e => {
        const file = e.currentTarget.files?.[0];
        e.currentTarget.value = "";
        if (file) void open(file);
      }} />
      <button className="btn btn-quiet btn-sm" disabled={!target}
        title="Mở huong-dan-ki-hieu.html trong web/public của bản cài v2.1.1"
        onClick={() => forms?.length ? setAnimate(true) : input.current?.click()}>
        {forms?.length ? "Xem hình động" : "Mở hình động từ bản cài"}
      </button>
    </section>
  );
}
