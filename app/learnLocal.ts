// The booth has no server or account. Every profile and attempt lives only in this tab.
import book from "./learn/content/phrasebook.json";
import vocab from "./learn/content/vocab.json";
import scripts from "./learn/content/dialogues.json";
import sounds from "./learn/content/sounds.json";
import { canListen, hasLocalVoice, listen, micPackSize, pairs, speak, voicesReady } from "./engine.js";
import type { Turn } from "./api";
import type { Exercise, Lang, MyCard, Role, Session, Skill, SrsItem, ReviewRow, SkipKind, Speaker, StatusMap } from "./learn/types";

const langs: Lang[] = ["vi", "en"];
const language = (value: unknown): Lang => langs.includes(value as Lang) ? value as Lang : "en";
const day = (delta = 0) => {
  const now = new Date();
  now.setDate(now.getDate() + delta);
  return new Date(+now - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
};
const percent = (n: number, total: number) => total ? Math.round(100 * n / total) : 0;
const dictionary = <T>() => Object.create(null) as Record<string, T>;
const perLang = <T>(fn: (l: Lang) => T) => Object.fromEntries(langs.map(l => [l, fn(l)])) as Record<Lang, T>;
const norm = (s: string) => s.normalize("NFC").toLowerCase().replace(/[.,!?。，！？…]/gu, "").replace(/\s+/gu, " ").trim();
const clips = perLang(l => new Set((pairs as Partial<Record<Lang, string>>[]).map(p => norm(p[l] || "")).filter(Boolean)));
const hasVoice = (l: Lang) => hasLocalVoice(l);
const canRead = (l: Lang, text: string) => hasVoice(l) || (clips[l].has(norm(text)) && !!globalThis.AudioContext);
async function capabilities(lang: Lang): Promise<StatusMap> {
  // The voice list can arrive a moment after the page opens; asked too early, a whole session
  // would be built without listening exercises. One wait per page load (1.5 s at most).
  await voicesReady();
  const ready = await canListen(lang) && micPackSize(lang) === 0;
  return perLang(l => {
    const local = hasVoice(l);
    const audio = local || (clips[l].size > 0 && !!globalThis.AudioContext);
    return { speak: audio, listen: l === lang && ready, loaded: l === lang && ready,
      note: local ? "" : audio ? "Chỉ nghe được những câu có sẵn giọng đọc." : "Thiết bị chưa có giọng đọc này." };
  });
}
async function play(text: string, lang: Lang, slow = false) {
  const start = performance.now();
  try {
    if (!text) throw new Error();
    await speak(text, lang, slow);
    return { ok: true, seconds: (performance.now() - start) / 1000 };
  } catch (error) {
    // Stopped on purpose (second tap on Nghe, another sound, leaving the screen): no message.
    if ((error as { name?: string } | null)?.name === "AbortError") return { ok: false, aborted: true };
    return { ok: false, message: "Không phát được câu này. Hãy kiểm tra giọng đọc ngoại tuyến trên thiết bị." };
  }
}
type Item = {
  ref: string; type: "phrase" | "word" | "my"; category: string; speaker: Speaker;
  text: string; meaning: string; roman: string; meaning_lang: Lang;
};
type Mark = { best_pct: number; runs: number; day: string; done_day?: string; via?: string };
type Attempt = { day: string; lang: Lang; skill: Skill; kind: string; ok: boolean; xp: number; mode: string };
type Body = {
  lang?: Lang; meaning_lang?: Lang; skip?: SkipKind[]; mode?: Session["mode"]; size?: string; count?: number;
  lesson_id?: string; unit_id?: string; topic_id?: string; dialogue_id?: string; role?: Role; reveal?: string;
  kinds?: string[]; refs?: string[]; name?: string; color?: number; activate?: boolean; goal_xp?: number;
  request_id?: number; ref?: string; card_id?: string; slow?: boolean; text?: string; exercise_id?: string;
  answer?: { skip?: boolean; choice?: string; order?: string[]; text?: string };
};
let sequence = 0;
function newProfile(name: string, color: number) {
  return { id: String(++sequence), name, color, created: day(), goal_xp: 20, attempts: [] as Attempt[],
    cards: [] as MyCard[], start: perLang<string | null>(() => null),
    marks: perLang(() => dictionary<Mark>()), items: perLang(() => dictionary<SrsItem>()) };
}
type Person = ReturnType<typeof newProfile>;
let active = newProfile("Khách", 0);
const users = new Map([[active.id, active]]);
function history(p: Person, n: number) {
  return Array.from({ length: n }, (_, i) => {
    const date = day(i + 1 - n);
    const list = p.attempts.filter(a => a.day === date);
    const skills: Record<Skill, [number, number]> = { read: [0,0], write: [0,0], listen: [0,0], speak: [0,0] };
    const counts: Partial<Record<Lang, number>> = {};
    let xp = 0;
    for (const a of list) {
      skills[a.skill][0]++;
      if (a.ok) skills[a.skill][1]++;
      counts[a.lang] = (counts[a.lang] || 0) + 1;
      xp += a.xp;
    }
    return { day: date, xp, answers: list.length, correct: list.filter(a => a.ok).length, goal_met: xp >= p.goal_xp, skills, langs: counts };
  });
}
function profile(p: Person) {
  const xp = p.attempts.reduce((sum, a) => sum + a.xp, 0);
  const today_xp = history(p, 1)[0].xp;
  const dates = new Set(p.attempts.map(a => a.day));
  let streak = 0;
  while (dates.has(day(-streak))) streak++;
  const level = Math.min(10, 1 + Math.floor(xp / 100));
  const floor = (level - 1) * 100;
  return { id: p.id, name: p.name, created: p.created, color: p.color, goal_xp: p.goal_xp, xp, today_xp, streak,
    languages: [...new Set(p.attempts.map(a => a.lang))], active: p === active, last_day: p.attempts.at(-1)?.day || null,
    level: { level, title_vi: xp + " XP", title_en: xp + " XP", xp, floor, next: level < 10 ? floor + 100 : null,
      to_next: level < 10 ? floor + 100 - xp : 0, progress: Math.min(1, (xp - floor) / 100), max_level: 10 } };
}
function today(p: Person) {
  const me = profile(p);
  return { xp: me.today_xp, total_xp: me.xp, goal_xp: me.goal_xp, streak: me.streak, goal_met: me.today_xp >= me.goal_xp };
}
function profiles(id: string, action: string, data: Body, writing: boolean) {
  if (writing && !id) {
    if (!data.name?.trim() || users.size >= 8) throw new Error("Không thể thêm hồ sơ.");
    const p = newProfile(data.name.trim(), data.color || 0);
    users.set(p.id, p);
    if (data.activate) active = p;
  } else if (id) {
    const p = users.get(id);
    if (!p) throw new Error("Không tìm thấy hồ sơ trong tab này.");
    if (action === "activate") active = p;
    else if (action === "delete") {
      if (users.size === 1) throw new Error("Cần giữ lại một hồ sơ.");
      users.delete(id);
      if (active === p) active = [...users.values()][0];
    } else if (data.name?.trim()) {
      p.name = data.name.trim();
      p.color = data.color ?? p.color;
    }
    if (action) sessions.clear();
  }
  return { active: active.id, max: 8, profiles: [...users.values()].map(profile) };
}
async function myPhrases(p: Person, id: string, data: Body) {
  if (id === "candidates" || data.request_id != null) {
    const { get } = await import("./api");
    const { items } = await get<{items: Turn[]}>("/api/history");
    const turns = items.filter(t => ["ok", "advisory"].includes(t.kind) && t.translated_text && t.source_text &&
      langs.includes(t.source_lang as Lang) && langs.includes(t.target_lang as Lang)).map(t => ({
      ...t, advisory: t.kind === "advisory", too_long: Math.max(t.source_text.length, t.translated_text.length) > 240,
      saved: p.cards.some(c => c.texts[language(t.source_lang)] === t.source_text && c.texts[language(t.target_lang)] === t.translated_text)
    }));
    if (id === "candidates") return { turns };
    const t = turns.find(t => t.request_id === data.request_id);
    if (!t || t.too_long || active !== p) throw new Error("Không thể lưu câu này.");
    if (!t.saved) {
      const key = String(++sequence), source_lang = language(t.source_lang), target_lang = language(t.target_lang);
      p.cards.unshift({ id: key, ref: "my:" + key, created: day(), source_lang, target_lang, langs: [source_lang, target_lang],
        texts: { [source_lang]: t.source_text, [target_lang]: t.translated_text }, advisory: t.advisory, reasons: t.reasons || [], state: {} });
    }
    return { ok: true, duplicate: t.saved };
  }
  if (id) {
    p.cards = p.cards.filter(c => c.id !== id);
    langs.forEach(l => delete p.items[l]["my:" + id]);
    sessions.clear();
  }
  return { cards: p.cards.map(c => ({ ...c, state: perLang(l => p.items[l][c.ref]) })), count: p.cards.length,
    by_lang: perLang(l => p.cards.filter(c => c.langs.includes(l)).length) };
}
function catalogue(p: Person, lang: Lang, meaning_lang: Lang) {
  const items = dictionary<Item>();
  for (const entry of [...book.phrases, ...vocab.words]) {
    const word = "topic" in entry;
    const ref = word ? "w:" + entry.id : entry.id;
    items[ref] = { ref, type: word ? "word" : "phrase", category: word ? entry.topic : entry.category,
      speaker: word ? "" : entry.speaker as Speaker, text: entry[lang], meaning: entry[meaning_lang], meaning_lang,
      roman: lang === "zh" ? entry.zh_pinyin : lang === "ko" ? entry.ko_rr : "" };
  }
  for (const c of p.cards) {
    const other = c.langs.find(l => l !== lang);
    if (c.texts[lang] && other) items[c.ref] = { ref: c.ref, type: "my", category: "my", speaker: "", roman: "",
      text: c.texts[lang]!, meaning: c.texts[other]!, meaning_lang: other };
  }
  return items;
}
function counts(refs: string[], progress: Record<string,SrsItem>) {
  const seen = refs.map(r => progress[r]).filter(Boolean);
  return { total: refs.length, seen: seen.length, learned: seen.filter(s => s.box >= 2).length,
    due: seen.filter(s => s.due <= day()).length, mastery: percent(seen.reduce((n,s) => n + s.box, 0), refs.length * 4) };
}
function learningPath(p: Person, lang: Lang) {
  const marks = p.marks[lang];
  const start_lesson = p.start[lang];
  const start = Math.max(0, book.lessons.findIndex(l => l.id === start_lesson));
  const current = book.lessons.find((l,i) => i >= start && !marks[l.id]?.done_day);
  const lessons = book.lessons.map((l, index) => {
    const mark = marks[l.id], done_day = mark?.done_day || null;
    const best_pct = mark?.best_pct || 0;
    return { ...l, index, count: l.phrases.length, ...counts(l.phrases, p.items[lang]), current: l === current, skipped: index < start && !done_day,
      state: done_day ? "done" : l === current || index < start ? "open" : "locked", stars: stars(best_pct), stars_max: 3,
      best_pct, runs: mark?.runs || 0, done_day, via: done_day ? mark.via : null };
  });
  function totals(list: typeof lessons) {
    return { lessons_total: list.length, lessons_done: list.filter(l => l.done_day).length,
      stars: list.reduce((n,l) => n + l.stars, 0), stars_max: list.length * 3,
      mastery: Math.round(list.reduce((n,l) => n + l.mastery, 0) / Math.max(1,list.length)) };
  }
  const units = book.units.map((u,index) => {
    const list = lessons.filter(l => l.unit === u.id);
    const test = marks["unit:" + u.id];
    const complete = list.every(l => l.done_day);
    return { ...u, index, ...totals(list), lessons: list, state: complete ? "done" : list.some(l => l.state === "open") ? "open" : "locked",
      done_day: complete ? list.map(l => l.done_day).sort().at(-1) : null, test: { best_pct: test?.best_pct || 0, passed_day: test?.done_day || null } };
  });
  return { units, totals: { ...totals(lessons), units_total: units.length, units_done: units.filter(u => u.done_day).length,
    current_lesson: current?.id ?? null, current_lesson_vi: current?.vi ?? null, current_unit: current?.unit ?? null, start_lesson } };
}
const stars = (pct: number) => pct >= 95 ? 3 : pct >= 80 ? 2 : pct >= 60 ? 1 : 0;
function achievements(p: Person) {
  const list = [
    { id:"first", icon:"star", group:"skills", title_vi:"Khởi đầu", desc_vi:"Trả lời đúng một câu.", title_en:"First step", target:1, dates:p.attempts.filter(a => a.ok).map(a => a.day) },
    { id:"lesson", icon:"book", group:"lessons", title_vi:"Qua bài đầu", desc_vi:"Hoàn thành một bài học.", title_en:"First lesson", target:1,
      dates:langs.flatMap(l => book.lessons.map(b => p.marks[l][b.id]?.done_day).filter(Boolean)).sort() },
    { id:"review", icon:"repeat", group:"content", title_vi:"Ôn kỹ", desc_vi:"Trả lời đúng năm câu ôn tập.", title_en:"Review", target:5,
      dates:p.attempts.filter(a => a.mode === "review" && a.ok).map(a => a.day) },
  ];
  const achievements = list.map(({dates,...a}) => ({...a, value: dates.length, unlocked: dates[a.target - 1] || null}));
  return { achievements, total: list.length, unlocked: achievements.filter(a => a.unlocked).length };
}

type Task = { ex: Exercise; item: Item; key?: string; row?: ReviewRow };
type Practice = { session: Session; tasks: Task[]; person: Person; request: Body; result?: unknown; initial: ReturnType<typeof today> };
const sessions = new Map<string, Practice>();
if (typeof window !== "undefined") {
  window.addEventListener("booth-reset", () => {
    sessions.clear();
    users.clear();
    active = newProfile("Khách", 0);
    users.set(active.id, active);
  });
}
function shuffle<T>(values: T[]) {
  const list = values.slice();
  for (let i = list.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [list[i], list[j]] = [list[j], list[i]];
  }
  return list;
}
function tally(tasks: Task[]) {
  const graded = tasks.filter(t => !["line", "card"].includes(t.ex.kind));
  const correct = graded.filter(t => t.row?.verdict === "correct").length;
  const skipped = tasks.filter(t => t.row?.verdict === "skipped").length;
  const seen = tasks.filter(t => t.row?.verdict === "seen").length;
  const remaining = tasks.filter(t => !t.row).map(t => t.ex.id);
  const pct = percent(correct, graded.length);
  return { total: tasks.length, graded: graded.length, answered: tasks.length - remaining.length - skipped - seen,
    skipped, seen, correct, pct, completed: !remaining.length, perfect: pct === 100 && !skipped, stars: stars(pct), remaining };
}
function begin(person: Person, lang: Lang, meaning_lang: Lang, request: Body, items: Record<string, Item>, status: StatusMap) {
  const mode = request.mode || "practice", skip = request.skip || [];
  const canSpeak = status[lang].listen && !skip.includes("speak");
  const caps = { tts: status[lang].speak, asr: status[lang].listen, skip };
  const progress = person.items[lang];
  const tasks: Task[] = [];
  const all = Object.values(items);
  const phrases = all.filter(i => i.type === "phrase");
  const words = all.filter(i => i.type === "word");
  function add(item: Item, kind: string, speaker = item.speaker, turn = 0) {
    const index = tasks.length;
    const audio = canRead(lang, item.text);
    const info = { id:"e" + index, index, lang, meaning_lang:item.meaning_lang, audio, done:false, skipped:false, verdict:null,
      item:{ type:item.type, category:item.category, new:!progress[item.ref] }, speaker, turn };
    const origin = { text:item.text, lang, roman:item.roman };
    const target = { text:item.meaning, lang:item.meaning_lang };
    const face = { text:item.text, ref:item.ref, roman:item.roman, meaning:item.meaning };
    if (kind === "line" || kind === "card") {
      const front = { ...info, ...face, skills:["read"] as Skill[] };
      tasks.push({ item, ex:kind === "line" ? { ...front, kind, autoplay:audio } : { ...front, kind } });
      return;
    }
    if (kind === "speak" && canSpeak) {
      const reveal = request.reveal === "meaning" ? "meaning" : "full";
      tasks.push({ item, ex:{ ...info, kind, skills:["speak"], prompt:target, reveal, ref:item.ref,
        text:reveal === "full" ? item.text : null, roman:item.roman } });
      return;
    }
    if (kind === "order") {
      const joiner = lang === "zh" ? "" : " ";
      const parts = joiner ? item.text.split(/\s+/) : [...item.text];
      if (parts.length >= 2 && parts.length <= 16) {
        tasks.push({ item, ex:{ ...info, kind, skills:["write"], prompt:target, joiner, tiles:shuffle(parts.map((text,i) => ({ id:String(i), text }))) } });
        return;
      }
    }
    if (kind === "dictation" && audio && !skip.includes("type") && !skip.includes("listen")) {
      tasks.push({ item, ex:{ ...info, kind, skills:["listen","write"], meaning:target, accepts:["script"], units:item.text.length, autoplay:true } });
      return;
    }
    const hearing = kind.startsWith("listen") && audio && !skip.includes("listen");
    const forward = kind === "text_meaning" || kind === "listen_meaning";
    const type = hearing ? (forward ? "listen_meaning" : "listen_text") : forward ? "text_meaning" : "meaning_pick";
    const candidates = [item];
    for (const other of shuffle(item.type === "word" ? words : phrases)) {
      if (candidates.some(c => norm(c.text) === norm(other.text) || norm(c.meaning) === norm(other.meaning))) continue;
      candidates.push(other);
      if (candidates.length === 4) break;
    }
    const order = shuffle(candidates);
    const choices = order.map((c, i) => forward ? { id:String(i), text:c.meaning, lang:c.meaning_lang } : { id:String(i), text:c.text, roman:c.roman, lang });
    tasks.push({ item, key:String(order.indexOf(item)), ex:{ ...info, kind:type, skills:[hearing ? "listen" : "read"],
      autoplay:hearing, prompt:hearing ? null : forward ? origin : target, choices } });
  }
  const titles = { lesson:"Bài học", vocab:"Từ vựng", review:"Ôn lại", practice:"Luyện tập", quiz:"Đố nhanh",
    placement:"Kiểm tra đầu vào", unit_test:"Kiểm tra chương", my:"Câu của tôi", roleplay:"Hội thoại" };
  let title_vi = titles[mode];
  const count = Math.max(1, Math.min(request.count || 10, 30));
  const lesson = book.lessons.find(l => l.id === request.lesson_id);
  const unit = book.units.find(u => u.id === request.unit_id);
  const script = scripts.dialogues.find(d => d.id === request.dialogue_id);
  if (mode === "roleplay" && script) {
    title_vi = script.vi;
    script.turns.forEach((line, i) => add(items[line.phrase_id], line.speaker !== request.role ? "line" : canSpeak ? "speak" : "meaning_pick", line.speaker as Role, i));
  } else {
    let list: Item[] = [];
    if (mode === "lesson" && lesson) {
      list = lesson.phrases.map(ref => items[ref]);
      title_vi = lesson.vi;
    } else if (mode === "unit_test" && unit) {
      list = shuffle(book.lessons.filter(l => l.unit === unit.id).flatMap(l => shuffle(l.phrases).slice(0,2))).map(ref => items[ref]);
      title_vi = unit.vi;
    } else if (mode === "vocab") {
      const topic = vocab.topics.find(t => t.id === request.topic_id);
      title_vi = topic?.vi || titles.vocab;
      list = shuffle(words.filter(w => w.category === request.topic_id)).sort((a,b) => (progress[a.ref]?.box ?? -1) - (progress[b.ref]?.box ?? -1)).slice(0,count);
    } else if (mode === "placement") {
      list = book.units.map(u => items[book.lessons.find(l => l.unit === u.id)!.phrases[0]]);
    } else if (mode === "quiz") list = shuffle(phrases).slice(0,count);
    else if (mode === "my") list = all.filter(i => i.type === "my").slice(0,count);
    else if (mode === "review") list = shuffle(all.filter(i => progress[i.ref]?.due <= day())).slice(0,count);
    else if (mode === "practice") list = (request.refs || []).map(ref => items[ref]).filter(Boolean);
    list.forEach((item,i) => {
      if (mode === "practice" && request.kinds?.length) {
        for (const k of request.kinds) {
          if (k === "speak" && !canSpeak || k === "dictation" && (skip.includes("type") || skip.includes("listen") || !canRead(lang,item.text))) continue;
          add(item,k);
        }
        return;
      }
      if ((mode === "lesson" && request.size !== "short") || mode === "my" || mode === "vocab") add(item,"card");
      const kinds = ["text_meaning", "meaning_pick", "listen_meaning", "order", canSpeak ? "speak" : "meaning_pick"];
      add(item,mode === "placement" ? "text_meaning" : kinds[i % kinds.length]);
    });
  }
  if (!tasks.length) throw new Error("Chưa có nội dung phù hợp để luyện tập.");
  const session: Session = { id:"s" + ++sequence, mode, lang, meaning_lang, seed:sequence, title_vi, params:{ ...request },
    profile_id:person.id, content_version:String(book.version), caps, exercises:tasks.map(t => t.ex), state:tally(tasks),
    xp:0, finished:false, result:null, simulated:false };
  if (sessions.size >= 8) sessions.delete([...sessions.keys()][0]);
  sessions.set(session.id, { session, tasks, person, request, initial:today(person) });
  return session;
}
async function answer(run: Practice, task: Task, input: NonNullable<Body["answer"]>) {
  const { person, session, tasks } = run, { ex, item } = task;
  const { lang, mode } = session;
  const detail: Record<string, unknown> = {};
  let correct = false;
  const seen = ex.kind === "card" || ex.kind === "line";
  const base = { session_id:session.id, exercise_id:ex.id, kind:ex.kind };
  if (!input.skip && !seen) {
    if (ex.kind === "speak" || ex.kind === "dictation") {
      let text = input.text || "";
      if (ex.kind === "speak") {
        try { text = await listen(lang); } catch { text = ""; }
        if (!text || person !== active || !sessions.has(session.id)) return { ...base, ok:false, session:tally(tasks),
          reason:"no_speech", message:"Chưa nhận được lời nói. Hãy kiểm tra micrô rồi thử lại hoặc bỏ qua." };
        detail.heard = text;
      } else detail.typed = text;
      correct = norm(text) === norm(item.text);
      detail.answer = item.text;
      detail.input_mode = "script";
    } else if (ex.kind === "order") {
      const order = input.order || [];
      const sequence = order.map(id => ex.tiles.find(t => t.id === id)?.text);
      correct = order.length === ex.tiles.length && new Set(order).size === order.length && sequence.join(ex.joiner) === item.text;
      detail.tiles = order.map((id,i) => ({ id, ok:sequence[i] === ex.tiles.find(t => t.id === String(i))?.text }));
      detail.order = ex.tiles.map((_,i) => String(i));
    } else {
      correct = task.key != null && input.choice === task.key;
      detail.chosen = input.choice;
      detail.choice = task.key;
    }
  }
  const first = !task.row;
  const verdict = input.skip ? "skipped" : seen ? "seen" : correct ? "correct" : "wrong";
  const counted = first && !seen && !input.skip && mode !== "placement";
  const xp_gained = counted && correct ? 5 : 0;
  const score = correct ? 100 : 0;
  if (!task.row) {
    task.row = { id:ex.id, kind:ex.kind, mode, refs:[item.ref], text:item.text, meaning:item.meaning,
      verdict, score:seen || input.skip ? null : score, credit:Number(correct), tries:1 };
  } else task.row.tries++;
  if (counted) {
    person.attempts.push({ day:day(), lang, mode, kind:ex.kind, skill:ex.skills[0], ok:correct, xp:xp_gained });
    const progress = person.items[lang], old = progress[item.ref];
    const box = correct ? Math.min(4,(old?.box || 0)+1) : 0;
    progress[item.ref] = { box, due:day([0,1,3,7,16][box]), best:Math.max(score,old?.best || 0), last:score,
      attempts:(old?.attempts || 0)+1, stars:Math.min(box,3), day:day(), ok:(old?.ok || 0)+Number(correct) };
  }
  return { ...base, ok:true, verdict, correct, skipped:!!input.skip, score, first_try:first, counted, xp_gained, detail,
    solution:{ ...item, audio:ex.audio ? { lang, ref:item.ref } : null }, session:tally(tasks), today:today(person) };
}
function finish(run: Practice) {
  if (run.result) return run.result;
  const { session, person, tasks, request, initial } = run;
  const { id, lang, mode, title_vi, params } = session;
  const state = tally(tasks);
  if (!state.completed) throw new Error("Bạn còn bài tập chưa trả lời.");
  const review = tasks.map(t => t.row!);
  const weak_refs = [...new Set(tasks.filter(t => ["wrong","skipped"].includes(t.row!.verdict!)).map(t => t.item.ref))];
  const passed = state.pct >= (mode === "unit_test" ? 80 : 60);
  const marks = person.marks[lang];
  function save(key: string, via = "session") {
    const old = marks[key];
    const mark = { best_pct:Math.max(old?.best_pct || 0,state.pct), runs:(old?.runs || 0)+1, day:day(),
      done_day:old?.done_day || (passed ? day() : undefined), via:old?.via || via };
    marks[key] = mark;
    return mark;
  }
  const extra:Record<string, unknown> = {};
  if (mode === "lesson" && request.lesson_id) {
    const key = request.lesson_id;
    extra.first_time = !marks[key]?.done_day;
    const mark = save(key);
    extra.lesson = { id:key, stars:stars(mark.best_pct), best:mark.best_pct, runs:mark.runs, done:mark.done_day, via:mark.via };
    const unit = book.units.find(u => u.lessons.includes(key));
    extra.unit_done = !!unit?.lessons.every(k => marks[k]?.done_day);
  } else if (mode === "unit_test" && request.unit_id) {
    const mark = save("unit:" + request.unit_id);
    const tested = passed ? book.lessons.filter(l => l.unit === request.unit_id && !marks[l.id]?.done_day).map(l => l.id) : [];
    tested.forEach(k => save(k,"test"));
    extra.tested_out = tested;
    extra.unit = { id:request.unit_id, test_best:mark.best_pct, test_passed:mark.done_day };
  } else if (mode === "roleplay") {
    const mark = save(request.dialogue_id + ":" + request.role);
    extra.dialogue = { id:request.dialogue_id, role:request.role, best:mark.best_pct, runs:mark.runs, day:mark.day };
  } else if (mode === "placement") {
    const miss = tasks.findIndex(t => t.row?.verdict !== "correct");
    const checked = tasks.map(t => book.lessons.find(l => l.phrases.includes(t.item.ref))!);
    const next = checked[miss < 0 ? checked.length - 1 : miss];
    const index = book.lessons.indexOf(next);
    extra.placement = { lesson_id:next.id, lesson_index:index, lesson_vi:next.vi, unit_id:next.unit,
      known_lessons:checked.filter((_,i) => tasks[i].row?.verdict === "correct").map(l => l.id), checked_lessons:checked.map(l => l.id),
      skipped:index, all_known:miss < 0, message_vi:"Dựa vào câu trả lời, bạn có thể bắt đầu từ bài «" + next.vi + "»." };
  }
  const current = today(person);
  const xp = current.total_xp - initial.total_xp;
  run.result = { ...state, ...extra, ok:true, session_id:id, lang, mode, title_vi, params, review, weak_refs,
    stars:mode === "placement" ? null : state.stars, passed:mode === "placement" ? null : passed, xp_answers:xp, xp_bonus:0, xp_total:xp,
    today:current, goal_reached:current.goal_met && !initial.goal_met, session_achievements:[], new_achievements:[], level_up:null };
  return run.result;
}
function sessionAction(id: string, action: string, data: Body) {
  if (!action) return { ok:sessions.delete(id) };
  const run = sessions.get(id);
  if (!run || active !== run.person) throw Object.assign(new Error("Buổi học đã kết thúc. Hãy mở lại bài."), { reason:"session_gone" });
  if (action === "finish") return finish(run);
  const task = run.tasks.find(t => t.ex.id === data.exercise_id);
  if (!task) throw new Error("Không tìm thấy bài tập.");
  if (action === "speak") return play(task.item.text,run.session.lang,data.slow);
  if (action === "answer" && !run.result) return answer(run,task,data.answer || {});
  throw new Error("Buổi học đã kết thúc.");
}

export async function learnRequest(path: string, body?: unknown): Promise<unknown> {
  const url = new URL(path,"https://local.invalid");
  const [route,id,action] = url.pathname.replace(/^\/api\/learn\//,"").split("/");
  const data = (body || {}) as Body;
  const p = active;
  const lang = language(data.lang || url.searchParams.get("lang"));
  const other = language(data.meaning_lang || url.searchParams.get("meaning_lang"));
  const meaning_lang = lang === "vi" ? (other === "vi" ? "en" : other) : "vi";
  const progress = p.items[lang];
  const days = Math.max(1,Math.min(90,Number(url.searchParams.get("days")) || 7));
  if (route === "profiles") return profiles(id,action,data,body !== undefined);
  if (route === "goal") { p.goal_xp = Math.max(1,Math.min(500,data.goal_xp || 20)); return today(p); }
  if (route === "my") return myPhrases(p,id,data);
  if (route === "history") return { days:history(p,days), today:today(p) };
  if (route === "achievements") return achievements(p);
  if (route === "progress") {
    if (id === "reset") {
      sessions.clear();
      const { name, color, created, id:key, goal_xp } = p;
      active = { ...newProfile(name,color), id:key, created, goal_xp };
      users.set(key,active);
      return { ok:true };
    }
    return { lang, items:progress };
  }
  if (route === "placement") { p.start[lang] = data.lesson_id || null; return { ok:true }; }
  if (route === "session" && id) return sessionAction(id,action,data);
  if (route === "attempt") return { ok:false, message:"Bản thử không lưu bản ghi âm." };
  const items = catalogue(p,lang,meaning_lang);
  if (route === "speak") return play(data.text || items[data.ref || "my:" + data.card_id]?.text,lang,data.slow);
  const all = Object.values(items);
  const due = all.filter(i => progress[i.ref]?.due <= day());
  const totals = (type:Item["type"]) => counts(all.filter(i => i.type === type).map(i => i.ref),progress);
  const phrases = totals("phrase"), words = totals("word"), my = totals("my");
  if (route === "review") return { lang, count:due.length, by_type:{ phrase:phrases.due, word:words.due, my:my.due }, items:due };
  const status = await capabilities(lang);
  if (p !== active) throw Object.assign(new Error("Hồ sơ đã thay đổi. Hãy mở lại bài."), { reason:"session_gone" });
  const base = { lang, meaning_lang, available:true, content_version:String(book.version), status };
  if (route === "phrasebook") return { ...book, status };
  if (route === "sounds") return { ...sounds.languages[lang], ...base };
  if (route === "session") return begin(p,lang,meaning_lang,data,items,status);
  if (route === "dialogues") return { ...base, dialogues:scripts.dialogues.map(d => ({
    ...d, playable:true,
    roles:{ staff:d.turns.filter(t => t.speaker === "staff").length, patient:d.turns.filter(t => t.speaker === "patient").length },
    turns:d.turns.map(t => ({ ...items[t.phrase_id], ...t })),
    best:{ staff:p.marks[lang][d.id + ":staff"] || null, patient:p.marks[lang][d.id + ":patient"] || null }
  })) };
  const topics = () => vocab.topics.map(t => {
    const list = vocab.words.filter(w => w.topic === t.id).map(w => {
      const ref = "w:" + w.id, state = progress[ref] || null;
      return { ...w, ...items[ref], texts:w, romans:{ zh:w.zh_pinyin, ko:w.ko_rr }, examples:w.phrases.map(k => items[k]).filter(Boolean),
        homonyms:[], state, strength:(state?.box || 0) * 25, due:!!state && state.due <= day() };
    });
    return { ...t, ...counts(list.map(w => w.ref),progress), words:list };
  });
  if (route === "vocab") return { ...base, topics:topics(), totals:{ ...words, words:words.total, topics:vocab.topics.length } };
  const pathView = learningPath(p,lang);
  if (route === "path") return { ...base, ...pathView };
  const me = profile(p), pathTotals = pathView.totals;
  const common = { lang, profile:me, level:me.level, today:today(p) };
  if (route === "overview") {
    const badges = achievements(p);
    const fresh = !phrases.seen && !words.seen && !my.seen && !pathTotals.start_lesson;
    return { ...common, fake:false, status, path:pathTotals, phrases, words, my, dialogues:scripts.dialogues.length,
      continue:pathTotals.current_lesson ? { lesson_id:pathTotals.current_lesson, lesson_vi:pathTotals.current_lesson_vi, unit_id:pathTotals.current_unit } : null,
      due:{ count:due.length, phrases:phrases.due, words:words.due, my:my.due },
      new_learner:fresh, placement:{ suggested:fresh, start_lesson:pathTotals.start_lesson },
      content:{ version:base.content_version, phrases:phrases.total, lessons:book.lessons.length, units:book.units.length, words:words.total,
        topics:vocab.topics.length, dialogues:scripts.dialogues.length, sounds:langs, warnings:[] },
      storage:{ file:"", version:1, saved:false, save_error:"", recovered:null, migrated_from_v1:false, backup:null },
      achievements:{ total:badges.total, unlocked:badges.unlocked } };
  }
  if (route === "stats") {
    const attempts = p.attempts.filter(a => a.lang === lang);
    const accuracy = (a:Attempt[]) => {
      const correct = a.filter(i => i.ok).length;
      return { answers:a.length, correct, accuracy:a.length ? percent(correct,a.length) : null };
    };
    const skills = Object.fromEntries(["read","write","listen","speak"].map(k => [k,accuracy(attempts.filter(a => a.skill === k))]));
    const kinds = Object.fromEntries([...new Set(attempts.map(a => a.kind))].map(k => [k,accuracy(attempts.filter(a => a.kind === k))]));
    const quiz = accuracy(attempts.filter(a => a.mode === "quiz"));
    const past = history(p,days);
    return { ...common, skills, kinds, missed:[], quiz:{ answered:quiz.answers, correct:quiz.correct }, history:past,
      mastery:{ categories:book.categories.map(c => ({ ...c,...counts(book.phrases.filter(i => i.category === c.id).map(i => i.id),progress) })),
        units:pathView.units, topics:topics() },
      totals:{ phrases, words, path:pathTotals },
      languages:Object.fromEntries(me.languages.map(l => [l, Object.values(p.items[l]).filter(item => item.due <= day()).length])),
      counters:{ lessons_done:pathTotals.lessons_done, perfect_lessons:book.lessons.filter(l => p.marks[lang][l.id]?.best_pct === 100).length,
        roleplays:Object.entries(p.marks[lang]).reduce((n,[k,v]) => n + (k.endsWith(":staff") || k.endsWith(":patient") ? v.runs : 0),0),
        reviews:attempts.filter(a => a.mode === "review").length, dictations:kinds.dictation?.answers || 0, speak_good:skills.speak.correct,
        goal_days:past.filter(d => d.goal_met).length, best_streak:me.streak, my_phrases:my.total } };
  }
  throw new Error("Chức năng học này chưa có trên bản thử.");
}
