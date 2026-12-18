import { memo, useEffect, useRef, useState } from "react";
import type { Snapshot, Turn } from "../api";
import { Mascot } from "./Mascot";
import { useLaneMascotSize } from "./MascotTrack";
import { baseline, clamp, constrain, freeRanges, hop, inside, limits, smooth, wantsDrag, type Box } from "./motion.ts";
import { useMascotDirector } from "./director";
import { useMascotPlay } from "./play";
import type { PoseId } from "./poses";
import "./mascot.css";

// MediBot living on the blocks of a screen. The top edges of the cards (and the line under a tab
// row) are ledges she stands on; only the stretches of a ledge where she covers no button, field
// or text count. She runs along a ledge easing in and out, pauses for an idle pose, now and then
// jumps down or up to another block in an arc and lands with a squash. When the app works she
// makes her way, ledge by ledge, to where it happens: the mic while it listens, the translation
// while it is translated and read out.
//
// Her place is kept relative to the block she stands on and read from it every frame, so she
// moves with the page when it scrolls (no lag). Her character: curious (she turns to a pointer
// that comes close and says hello), a bit clumsy (a fast scroll shakes her), and she peeks over
// the end of a ledge before going on.

/** Blocks whose top edge is a ledge. */
const BLOCKS =
  ".panel, .source-card, .target-card, .session, .conv-list > li, .lx-ticket, .lx-unit, .lx-p-card, .sum-window, .lf-src-wrap, .lf-tgt-wrap, [data-ledge]";
/** Rows whose bottom line is a ledge (she stands on the line). */
const LINES = ".subtabs, .conv-bar, .lx-tabs, .page-head";
/** Never stand on these. */
const OBSTACLE =
  "button, a[href], input, textarea, select, label, [role=tab], [role=radio], .chip, p, li, h1, h2, h3, strong, video, canvas, img, .skeleton, .speaking, .field-label, .lang-tag, .segmented, [role=button], [role=alert], [role=status], .pr-dual-stage, .df-cam, .conv-bar, .toast";

type Spot = "mic" | "source" | "output" | "side";
const SPOT: Partial<Record<PoseId, Spot>> = {
  listen: "mic",
  nod: "mic",
  miccheck: "mic",
  transcribe: "source",
  think: "source",
  translate: "output",
  speak: "output",
  done: "output",
  heart: "output",
  celebrate: "output",
  confused: "output",
  error: "output",
  blocked: "output",
  alert: "output",
  loading: "side",
};
const SPOT_BLOCKS: Record<Spot, string[]> = {
  mic: [".source-card", ".subtabs", ".conv-bar", ".df-micbox"],
  source: [".source-card", ".conv-list > li:last-child"],
  output: [".target-card", ".conv-list > li:last-child", ".conv-bar"],
  side: [".session"],
};
const SPOT_END: Record<Spot, number> = { mic: 0, source: 0.5, output: 1, side: 0.5 };

const WALK = 52; // px / s
const RUN = 118;
const URGENT = 220;

const SHAKE_LINES = ["Ối, rung quá!", "Từ từ thôi nè!", "Bám chặt nha!"];
const HELLO: [PoseId, string][] = [
  ["wave", "Chào bạn!"],
  ["shy", "Hi hi…"],
  ["look", "Bạn tìm gì đó?"],
  ["heart", "Mình ở đây nè!"],
];
const CHATTER = ["Uống nước chưa nè?", "Cần dịch gì cứ gọi mình!", "Mình đi dạo xíu…", "Hôm nay bạn ổn không?"];

interface Ledge {
  el: Element;
  /** A gap on a dense page is fixed to the viewport, not the scrolling content. */
  edge: "top" | "bottom" | "gap";
  feet?: number;
  /** range of her left side, relative to the block's left */
  rx0: number;
  rx1: number;
}
type Step =
  | { k: "move"; to: number; v: number }
  | { k: "hop"; ledge: Ledge; to: number }
  | { k: "pause"; ms: number };
type Phase = "stand" | "walk" | "run" | "hop" | "land";

const visible = (r: DOMRect) => r.width > 2 && r.height > 2;
const pick = <T,>(a: readonly T[]) => a[Math.floor(Math.random() * a.length)];

/** Where a ledge is now: y of the feet and x of the block's left, viewport px. */
function where(l: Ledge): { y: number; left: number } {
  if (l.edge === "gap") return { y: l.feet!, left: 0 };
  const r = l.el.getBoundingClientRect();
  return { y: l.edge === "top" ? r.top + 1 : r.bottom, left: r.left };
}
const same = (a: Ledge, b: Ledge) => a.el === b.el && a.edge === b.edge && a.rx0 <= b.rx1 + 8 && b.rx0 <= a.rx1 + 8;

function viewport(root: Element): Box {
  const r = root.getBoundingClientRect();
  const v = window.visualViewport;
  const left = v?.offsetLeft ?? 0;
  const top = v?.offsetTop ?? 0;
  return {
    left: Math.max(left, r.left),
    top: Math.max(top, r.top),
    right: Math.min(r.right, left + (v?.width ?? window.innerWidth)),
    bottom: Math.min(r.bottom, top + (v?.height ?? window.innerHeight)),
  };
}

function findLedges(root: Element, s: number, bounds: Box, obs: DOMRect[]): Ledge[] {
  const collect = (el: Element) => {
    const r = el.getBoundingClientRect();
    if (visible(r) && r.bottom > 0 && r.top < window.innerHeight) obs.push(r);
  };
  root.querySelectorAll(OBSTACLE).forEach(collect);
  root.parentElement?.querySelectorAll(".mv-header, .phone-tabs, .toast").forEach(collect);

  const out: Ledge[] = [];
  const scan = (el: Element, edge: Ledge["edge"], y: number, left: number, l: number, r: number) => {
    if (y < bounds.top || y > bounds.bottom) return;
    const a = Math.max(bounds.left, l + 4);
    const b = Math.min(bounds.right, r - 4 - s);
    for (const [start, end] of freeRanges(a, b, y, s, obs)) {
      out.push({ el, edge, feet: y, rx0: start - left, rx1: end - left });
    }
  };
  // a ledge counts only where it is really on screen: inside every scrolling box around it
  const view = (el: Element) => {
    const v = { t: 0, b: window.innerHeight, l: 0, r: window.innerWidth };
    for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (/(auto|scroll|hidden|clip)/.test(cs.overflowY + cs.overflowX)) {
        const r = a.getBoundingClientRect();
        v.t = Math.max(v.t, r.top);
        v.b = Math.min(v.b, r.bottom);
        v.l = Math.max(v.l, r.left);
        v.r = Math.min(v.r, r.right);
      }
      if (a === root) break;
    }
    return v;
  };
  const add = (el: Element, edge: "top" | "bottom") => {
    const r = el.getBoundingClientRect();
    if (!visible(r) || r.width < s + 8) return;
    const y = edge === "top" ? r.top + 1 : r.bottom;
    const v = view(el);
    if (y < v.t + 2 || y > v.b - 2) return; // her feet must stand inside the scrolling box
    scan(el, edge, y, r.left, Math.max(r.left, v.l), Math.min(r.right, v.r));
  };
  root.querySelectorAll(BLOCKS).forEach((el) => add(el, "top"));
  root.querySelectorAll(LINES).forEach((el) => add(el, "bottom"));
  // The bottom-right corner can contain a submit button. Try actual gaps
  // instead and use a dedicated seat only when the page is completely full.
  if (!out.length) {
    const r = root.getBoundingClientRect();
    for (let y = bounds.bottom; y >= bounds.top && !out.length; y -= 12) {
      scan(root, "gap", y, 0, r.left, r.right);
    }
  }
  return out;
}

interface MascotProps {
  snap: Snapshot | null;
  history: Turn[];
  connected: boolean;
  scope: React.RefObject<HTMLElement | null>;
  greet?: string;
  portrait?: boolean;
}

export const MascotLedges = memo(function MascotLedges(props: MascotProps) {
  return props.portrait ? <PortraitMascot {...props} /> : <CardMascot {...props} />;
});

// On phones and the portrait kiosk there is no reliable free space on the cards.
// A fixed facing direction keeps the sprite visible throughout each pose.
function PortraitMascot({ snap, history, connected, greet }: MascotProps) {
  const director = useMascotDirector(snap, history, connected);
  const { state, tap, play, locked } = useMascotPlay(director);
  useEffect(() => {
    if (greet) play("wave", greet, 2400);
  }, [greet, play]);

  return (
    <button
      type="button"
      className="mv-ledge mv-pocket"
      onClick={tap}
      disabled={locked}
      aria-label="MediBot"
    >
      <span className="mv-stride" style={{ transform: `translateX(${(state.x - 0.5) * 10}px)` }}>
        <Mascot pose={state.pose === "peek" ? "wave" : state.pose} size={44} facing={1} />
      </span>
    </button>
  );
}

function CardMascot({ snap, history, connected, scope, greet }: MascotProps) {
  const size = useLaneMascotSize();
  const d = useMascotDirector(snap, history, connected);
  const p = useMascotPlay(d);
  const { play } = p;
  const pose = p.state.pose;
  const spot = SPOT[pose] ?? null;
  const idle = !spot && pose !== "sleep" && pose !== "loading";

  const el = useRef<HTMLDivElement>(null);
  const [phase, setPhase] = useState<Phase>("stand");
  const [facing, setFacing] = useState<1 | -1>(1);
  const [onRight, setOnRight] = useState(false);
  const [drag, setDrag] = useState(false);
  const [seated, setSeated] = useState(false);
  const [shown, setShown] = useState(false);
  /** A pointer close by: she looks at it (1 = to her right). */
  const [peer, setPeer] = useState<1 | -1 | 0>(0);

  // the engine lives in a ref: it runs every animation frame without React renders
  const eng = useRef({
    ledges: [] as Ledge[],
    scanned: -Infinity,
    bounds: limits({ left: 0, top: 0, right: window.innerWidth, bottom: window.innerHeight }, size),
    obstacles: [] as DOMRect[],
    seated: false,
    reduced: false,
    settleUntil: 0,
    initialized: false,
    ledge: null as Ledge | null,
    /** x relative to the ledge's block (standing / running); absolute x, y while in the air */
    rx: 0,
    x: 0,
    y: 0,
    steps: [] as Step[],
    cur: null as null | { step: Step; t0: number; x0: number; y0: number; rx0: number; dur: number },
    spot: null as Spot | null,
    urgent: false,
    dragging: false,
    idleUntil: 0,
    lastY: NaN,
    shakeAt: 0,
    helloAt: 0,
    chatAt: performance.now() + 30_000,
    idle: true,
  });
  const live = useRef({ setPhase, setFacing, setOnRight, setShown, play, size });
  live.current = { setPhase, setFacing, setOnRight, setShown, play, size };
  eng.current.idle = idle;

  useEffect(() => {
    if (greet) play("wave", greet, 2800);
  }, [greet, play]);

  useEffect(() => {
    const e = eng.current;
    e.urgent = d.urgent;
    if (e.spot !== spot) {
      e.spot = spot;
      e.steps = [];
      e.idleUntil = 0;
    }
  }, [spot, d.urgent]);

  useEffect(() => {
    const e = eng.current;
    let raf = 0;
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    e.reduced = motion.matches;
    const draw = () => {
      const node = el.current;
      if (!node || !e.initialized) return;
      const s = live.current.size;
      const point = constrain(e.x, e.y, e.bounds);
      e.x = point.x;
      e.y = point.y;
      node.style.transform = `translate3d(${e.x}px, ${e.y - baseline(s)}px, 0)`;
      // A speech bubble is optional. Never let it cover a control or spill off screen.
      const bubble = node.querySelector<HTMLElement>(".mv-say");
      if (bubble) {
        const b = bubble.getBoundingClientRect();
        const fits = b.left >= e.bounds.left && b.top >= e.bounds.top - baseline(s) &&
          b.right <= e.bounds.right + s && b.bottom <= e.bounds.bottom + s - baseline(s);
        const busy = e.obstacles.some((o) => b.left < o.right && b.right > o.left && b.top < o.bottom && b.bottom > o.top);
        bubble.style.visibility = fits && !busy ? "visible" : "hidden";
      }
    };
    const interrupt = () => {
      if (e.cur?.step.k === "hop") e.ledge = null;
      e.cur = null;
      e.steps = [];
      live.current.setPhase("stand");
    };
    const stick = () => {
      if (!e.ledge) return;
      const w = where(e.ledge);
      e.x = w.left + e.rx;
      e.y = w.y;
    };
    const rescan = (now: number) => {
      const root = scope.current;
      if (!root) return;
      const s = live.current.size;
      e.bounds = limits(viewport(root), s);
      e.scanned = now;
      if (e.seated || e.dragging) return;
      e.obstacles = [];
      e.ledges = findLedges(root, s, e.bounds, e.obstacles);
      if (!e.ledges.length) {
        // Reserve a strip until the next screen or resize, avoiding an
        // oscillation between adding space and detecting that space as free.
        interrupt();
        e.seated = true;
        setSeated(true);
        e.ledge = null;
        e.x = e.bounds.right;
        e.y = e.bounds.top;
      } else {
        const flight = e.cur?.step;
        if (flight?.k === "hop") {
          if (e.ledges.some((l) => same(l, flight.ledge) && flight.to >= l.rx0 && flight.to <= l.rx1)) return;
          interrupt();
        }
        const mine = e.ledge && e.ledges.find((l) => same(l, e.ledge!) && e.rx >= l.rx0 - 2 && e.rx <= l.rx1 + 2);
        if (mine) {
          e.ledge = mine;
          e.rx = clamp(e.rx, mine.rx0, mine.rx1);
          if (flight?.k === "move" && (flight.to < mine.rx0 || flight.to > mine.rx1)) interrupt();
        } else {
          // A replaced card, scroll or interrupted drag is not a new arrival.
          // Re-anchor at the nearest safe point without an artificial drop.
          interrupt();
          const best = nearest(e.ledges, e.x, e.y);
          e.ledge = best;
          e.rx = clamp(e.x - where(best).left, best.rx0, best.rx1);
          e.idleUntil = Math.max(e.idleUntil, now + 1200);
          e.lastY = NaN;
        }
        stick();
      }
      e.initialized = true;
      live.current.setOnRight(e.x + s / 2 > window.innerWidth / 2);
      live.current.setShown(true);
    };
    const safeHop = (step: Extract<Step, { k: "hop" }>) => {
      const landing = e.ledges.find((l) => same(l, step.ledge) && step.to >= l.rx0 && step.to <= l.rx1);
      if (!landing || !landing.el.isConnected) return false;
      const w = where(landing);
      const end = { x: w.left + step.to, y: w.y };
      if (!inside(end.x, end.y, e.bounds)) return false;
      step.ledge = landing;
      const size = live.current.size;
      const count = Math.max(2, Math.ceil(Math.hypot(end.x - e.x, end.y - e.y) / (size / 3)));
      for (let i = 1; i <= count; i++) {
        const { x, y } = hop(e, end, i / count, e.bounds);
        if (!freeRanges(x, x, y, size, e.obstacles).length) return false;
      }
      return true;
    };
    const plan = (now: number) => {
      const cur = e.ledge;
      if (!cur || !e.ledges.length || e.reduced || now < e.settleUntil) return;
      const s = live.current.size;
      const run = e.urgent ? URGENT : RUN;
      if (e.spot) {
        const tgt = spotLedge(e.ledges, e.spot, cur, e.x, e.y);
        const end = SPOT_END[e.spot];
        if (tgt && !same(tgt, cur)) {
          const wt = where(tgt);
          const wantAbs = wt.left + tgt.rx0 + (tgt.rx1 - tgt.rx0) * end;
          const take = clamp(wantAbs - where(cur).left, cur.rx0, cur.rx1);
          if (Math.abs(take - e.rx) > 20) e.steps.push({ k: "move", to: take, v: run });
          e.steps.push({ k: "hop", ledge: tgt, to: clamp(wantAbs - wt.left, tgt.rx0, tgt.rx1) });
        } else {
          const l = tgt ?? cur;
          const want = l.rx0 + (l.rx1 - l.rx0) * end;
          if (Math.abs(want - e.rx) > 8) e.steps.push({ k: "move", to: want, v: run });
          else e.steps.push({ k: "pause", ms: 600 });
        }
        return;
      }
      if (now < e.idleUntil) return;
      const wc = where(cur);
      const others = e.ledges.filter((l) => {
        if (same(l, cur)) return false;
        const dy = Math.abs(where(l).y - wc.y);
        return dy > 12 && dy < 360;
      });
      if (others.length && Math.random() < 0.38) {
        const tgt = pick(others);
        const wt = where(tgt);
        const to = tgt.rx0 + Math.random() * (tgt.rx1 - tgt.rx0);
        const take = clamp(wt.left + to - wc.left, cur.rx0, cur.rx1);
        if (Math.abs(take - e.rx) > 20) e.steps.push({ k: "move", to: take, v: Math.random() < 0.5 ? RUN : WALK });
        e.steps.push({ k: "hop", ledge: tgt, to });
      } else if (cur.rx1 - cur.rx0 > s * 0.6) {
        const mid = (cur.rx0 + cur.rx1) / 2;
        const span = cur.rx1 - cur.rx0;
        const far = e.rx < mid ? cur.rx1 - Math.random() * span * 0.2 : cur.rx0 + Math.random() * span * 0.2;
        e.steps.push({ k: "move", to: far, v: Math.random() < 0.55 ? RUN : WALK });
      }
      e.steps.push({ k: "pause", ms: 1300 + Math.random() * 2800 });
    };
    const tick = (now: number) => {
      raf = requestAnimationFrame(tick);
      if (now - e.scanned > 450) rescan(now);
      if (!e.initialized) return;
      if (e.dragging || e.seated) {
        draw();
        return;
      }
      const stepNow = e.cur?.step;
      const anchor = stepNow?.k === "hop" ? stepNow.ledge : e.ledge;
      if (anchor && !anchor.el.isConnected) {
        interrupt();
        rescan(now);
      }
      if (e.cur?.step.k !== "hop") {
        if (e.ledge) {
          const w = where(e.ledge);
          if (inside(w.left + e.rx, w.y, e.bounds)) {
            e.x = w.left + e.rx;
            e.y = w.y;
          } else rescan(now);
        }
        // a fast scroll shakes her (she holds on, a little clumsy)
        if (!e.reduced && e.ledge && !Number.isNaN(e.lastY) && Math.abs(e.y - e.lastY) > 22 && now - e.shakeAt > 7000 && e.idle) {
          e.shakeAt = now;
          live.current.play("boing", pick(SHAKE_LINES), 1100);
        }
        e.lastY = e.y;
      } else e.lastY = NaN;
      if (!e.cur) {
        if (!e.steps.length) plan(now);
        // now and then she says something of her own while idle
        if (e.idle && now > e.chatAt && !e.steps.length) {
          e.chatAt = now + 45_000 + Math.random() * 40_000;
          live.current.play("look", pick(CHATTER), 2600);
        }
        const step = e.steps.shift();
        if (!step) {
          draw();
          return;
        }
        let dur = 0;
        if (step.k === "move") {
          if (!e.ledge) return;
          step.to = clamp(step.to, e.ledge.rx0, e.ledge.rx1);
          const dist = Math.abs(step.to - e.rx);
          dur = dist < 1 ? 0 : (dist / step.v) * 1000 + 260; // + easing in and out
          if (dist >= 1) {
            live.current.setFacing(step.to > e.rx ? 1 : -1);
            live.current.setPhase(step.v >= RUN ? "run" : "walk");
          }
        } else if (step.k === "hop") {
          if (!safeHop(step)) {
            interrupt();
            e.settleUntil = now + 1200;
            if (!e.ledge) rescan(now);
            draw();
            return;
          }
          const wt = where(step.ledge);
          const tx = wt.left + step.to;
          const dist = Math.hypot(tx - e.x, wt.y - e.y);
          dur = clamp(420 + dist * 1.1, 480, 1150);
          if (Math.abs(tx - e.x) > 2) live.current.setFacing(tx > e.x ? 1 : -1);
          live.current.setPhase("hop");
        } else dur = step.ms;
        e.cur = { step, t0: now, x0: e.x, y0: e.y, rx0: e.rx, dur };
      }
      const c = e.cur!;
      const u = c.dur ? clamp((now - c.t0) / c.dur, 0, 1) : 1;
      if (c.step.k === "move") {
        e.rx = c.rx0 + (c.step.to - c.rx0) * smooth(u);
        stick();
      } else if (c.step.k === "hop") {
        // the landing place is read every frame: she lands right even while the page scrolls
        const wt = where(c.step.ledge);
        const tx = wt.left + c.step.to;
        if (!inside(tx, wt.y, e.bounds)) {
          interrupt();
          rescan(now);
          draw();
          return;
        }
        const point = hop({ x: c.x0, y: c.y0 }, { x: tx, y: wt.y }, u, e.bounds);
        e.x = point.x;
        e.y = point.y;
      }
      draw();
      if (u >= 1) {
        const st = c.step;
        e.cur = null;
        if (st.k === "hop") {
          e.ledge = st.ledge;
          e.rx = st.to;
          stick();
          live.current.setPhase("land");
          e.steps.unshift({ k: "pause", ms: 380 });
        } else {
          live.current.setPhase("stand");
          // at the end of a ledge she peeks over the edge first
          const l = e.ledge;
          if (st.k === "move" && l && e.idle && (e.rx - l.rx0 < 10 || l.rx1 - e.rx < 10) && Math.random() < 0.45) {
            live.current.play("look", "", 1500);
            e.steps.unshift({ k: "pause", ms: 1500 });
          }
        }
        live.current.setOnRight(e.x + live.current.size / 2 > window.innerWidth / 2);
      }
    };
    raf = requestAnimationFrame(tick);
    let afterScroll = 0;
    const settle = () => {
      e.reduced = motion.matches;
      if (e.dragging || e.seated) return;
      interrupt();
      e.scanned = -Infinity;
      e.settleUntil = performance.now() + 250;
    };
    const onScroll = () => {
      // Follow a moving card every frame, but don't remeasure a long transcript
      // at touch-sampling frequency. Always validate the final resting place.
      const now = performance.now();
      if (now >= e.settleUntil || now - e.scanned >= 90) settle();
      e.settleUntil = now + 250;
      window.clearTimeout(afterScroll);
      afterScroll = window.setTimeout(settle, 100);
    };
    const resetLayout = () => {
      e.seated = false;
      setSeated(false);
      settle();
      e.scanned = -Infinity;
    };
    motion.addEventListener("change", settle);
    window.addEventListener("resize", resetLayout);
    window.addEventListener("hashchange", resetLayout);
    window.addEventListener("scroll", onScroll, { capture: true, passive: true });
    window.visualViewport?.addEventListener("resize", resetLayout);
    window.visualViewport?.addEventListener("scroll", settle);
    return () => {
      cancelAnimationFrame(raf);
      motion.removeEventListener("change", settle);
      window.removeEventListener("resize", resetLayout);
      window.removeEventListener("hashchange", resetLayout);
      window.clearTimeout(afterScroll);
      window.removeEventListener("scroll", onScroll, true);
      window.visualViewport?.removeEventListener("resize", resetLayout);
      window.visualViewport?.removeEventListener("scroll", settle);
    };
  }, [scope]);

  // curious: a pointer coming close makes her turn to it, and now and then say hello
  useEffect(() => {
    const e = eng.current;
    let last = 0;
    const on = (ev: PointerEvent) => {
      if (ev.pointerType === "touch" || e.dragging || e.reduced) return;
      const now = performance.now();
      if (now - last < 120) return;
      last = now;
      const s = live.current.size;
      const cx = e.x + s / 2;
      const cy = e.y - s / 2;
      const near = Math.hypot(ev.clientX - cx, ev.clientY - cy) < s * 2.2;
      setPeer(near && e.idle && !e.cur ? (ev.clientX > cx ? 1 : -1) : 0);
      if (near && e.idle && !e.dragging && now - e.helloAt > 14_000) {
        e.helloAt = now;
        const [ps, line] = pick(HELLO);
        live.current.play(ps, line, 1800);
      }
    };
    window.addEventListener("pointermove", on, { passive: true });
    return () => window.removeEventListener("pointermove", on);
  }, []);

  // Drag inside the visible workspace; release onto the nearest free spot.
  const grip = useRef<{ id: number; dx: number; dy: number; x0: number; y0: number; moved: boolean } | null>(null);
  const onDown = (ev: React.PointerEvent) => {
    if (p.locked || ev.button !== 0 || grip.current || !ev.isPrimary) return;
    const e = eng.current;
    ev.currentTarget.setPointerCapture(ev.pointerId);
    grip.current = { id: ev.pointerId, dx: ev.clientX - e.x, dy: ev.clientY - e.y, x0: ev.clientX, y0: ev.clientY, moved: false };
  };
  const onMove = (ev: React.PointerEvent) => {
    const g = grip.current;
    if (!g || g.id !== ev.pointerId) return;
    if (eng.current.seated || (!g.moved && !wantsDrag(ev.clientX - g.x0, ev.clientY - g.y0, ev.pointerType))) return;
    const e = eng.current;
    if (!g.moved) {
      g.moved = true;
      e.dragging = true;
      e.cur = null;
      e.steps = [];
      e.ledge = null;
      setDrag(true);
      p.grab();
    }
    const point = constrain(ev.clientX - g.dx, ev.clientY - g.dy, e.bounds);
    e.x = point.x;
    e.y = point.y;
  };
  const onUp = (ev: React.PointerEvent, tapped: boolean) => {
    const g = grip.current;
    if (!g || g.id !== ev.pointerId) return;
    grip.current = null;
    const e = eng.current;
    if (g.moved) {
      e.dragging = false;
      setDrag(false);
      e.scanned = -Infinity;
      e.idleUntil = performance.now() + 8000;
      if (tapped) p.drop();
    } else if (tapped && !p.locked) {
      // A small touch is a reaction, never a change of anchor.
      if (e.ledge && e.cur?.step.k !== "hop") {
        e.cur = null;
        e.steps = [];
        e.idleUntil = performance.now() + 1800;
        setPhase("stand");
      }
      p.tap();
    }
  };

  const moving = phase === "walk" || phase === "run";
  const show: PoseId = drag ? "held" : phase === "hop" ? "boing" : phase === "land" ? "land" : moving ? (phase === "run" ? "run" : "walk") : pose === "peek" ? "look" : pose;
  // standing: face a pointer close by, else the work (mic left, loudspeaker right), else the middle
  const rest: 1 | -1 = peer || (spot === "mic" ? -1 : spot === "output" ? 1 : onRight ? -1 : 1);
  const say = drag || seated || moving || phase === "hop" ? "" : p.state.say;

  return (
    <div
      ref={el}
      className={`mv-ledge${onRight ? " on-right" : ""}${drag ? " is-dragging" : ""}${phase === "hop" ? " is-hopping" : ""}${shown ? "" : " is-hidden"}`}
      data-seated={seated || undefined}
      style={{ pointerEvents: p.locked || phase === "hop" ? "none" : undefined }}
      aria-hidden
      onPointerDown={onDown}
      onPointerMove={onMove}
      onPointerUp={(ev) => onUp(ev, true)}
      onPointerCancel={(ev) => onUp(ev, false)}
      onLostPointerCapture={(ev) => onUp(ev, false)}
    >
      {say && (
        <span className="mv-say" key={say}>
          {say}
        </span>
      )}
      <Mascot pose={show} size={size} facing={drag || moving || phase === "hop" ? facing : rest} />
    </div>
  );
}

function nearest(ls: Ledge[], x: number, y: number): Ledge {
  let best = ls[0];
  let bd = Infinity;
  for (const l of ls) {
    const w = where(l);
    const a = w.left + l.rx0;
    const b = w.left + l.rx1;
    const dx = x < a ? a - x : x > b ? x - b : 0;
    const dd = Math.hypot(dx, w.y - y);
    if (dd < bd) [best, bd] = [l, dd];
  }
  return best;
}

/** A ledge on the block where this part of the work happens. */
function spotLedge(ls: Ledge[], spot: Spot, cur: Ledge, x: number, y: number): Ledge | null {
  for (const sel of SPOT_BLOCKS[spot]) {
    const on = ls.filter((l) => l.el.matches(sel));
    if (!on.length) continue;
    const mine = on.find((l) => same(l, cur));
    if (mine) return mine;
    const end = SPOT_END[spot];
    return on.sort((a, b) => {
      if (end === 0) return where(a).left + a.rx0 - (where(b).left + b.rx0);
      if (end === 1) return where(b).left + b.rx1 - (where(a).left + a.rx1);
      return Math.abs(where(a).y - y) - Math.abs(where(b).y - y) || Math.abs(where(a).left - x) - Math.abs(where(b).left - x);
    })[0];
  }
  return null;
}
