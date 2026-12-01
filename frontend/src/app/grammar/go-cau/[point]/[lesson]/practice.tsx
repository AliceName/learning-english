"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type FormEvent } from "react";
import { checkDictation, type DictationToken } from "@/lib/dictation";
import { grammarHref } from "@/lib/grammar";
import { playPracticeAudio, stopPracticeAudio } from "@/lib/practice-audio";
import { defaultSbSettings, difficultyLabels, isSbChoice, isSbGrade, isSbLessonView, isSbPoints, isSbSettings, isSbSummary, modeLabels,
  SB_DIFFICULTIES, SB_MODES, sbChoiceKey, sbSettingsKey, sentenceBuilderHref, slotWidths, slotWords, tierLabels,
  type SbDifficulty, type SbItem, type SbLessonSummary, type SbLessonView, type SbPoint, type SbMode, type SbSettings, type SbSummary } from "@/lib/sentence-builder";
import { AnswerView, SpeakPanel } from "./parts";
import styles from "../../sentence-builder.module.css";

type Phase = "typing" | "wrong" | "correct";
type Choice = { mode: SbMode; difficulty: SbDifficulty };

function save(key: string, value: unknown) { try { window.localStorage.setItem(key, JSON.stringify(value)); } catch { /* optional */ } }
const noSubscription = () => () => {};
/** A remembered value from this browser (null on the server and when nothing valid is stored). */
function useStored<T>(key: string, valid: (value: unknown) => value is T): T | null {
  const raw = useSyncExternalStore(noSubscription, () => { try { return window.localStorage.getItem(key); } catch { return null; } }, () => null);
  return useMemo(() => raw === null ? null : parse(raw, valid), [raw, valid]);
}
function parse<T>(raw: string, valid: (value: unknown) => value is T): T | null {
  try { const value: unknown = JSON.parse(raw); return valid(value) ? value : null; } catch { return null; }
}

export default function SentenceBuilderPractice({ account, pointKey, lessonKey }: { account: string; pointKey: string; lessonKey: string }) {
  const storedSettings = useStored(sbSettingsKey(account), isSbSettings);
  const storedChoice = useStored(sbChoiceKey(account), isSbChoice);
  const [settingsOverride, setSettings] = useState<SbSettings | null>(null);
  const [draftOverride, setDraftChoice] = useState<Choice | null>(null);
  const settings = settingsOverride ?? storedSettings ?? defaultSbSettings;
  const draftChoice = draftOverride ?? storedChoice ?? { mode: "meaning" as const, difficulty: "basic" as const };
  const [choice, setChoice] = useState<Choice | null>(null);
  const [view, setView] = useState<SbLessonView | null>(null);
  const [queue, setQueue] = useState<number[]>([]);
  const [position, setPosition] = useState(0);
  const [typed, setTyped] = useState("");
  const [phase, setPhase] = useState<Phase>("typing");
  const [check, setCheck] = useState<{ tokens: DictationToken[]; extra: string[] } | null>(null);
  const [revealed, setRevealed] = useState(false);
  const [firstTry, setFirstTry] = useState<Record<string, boolean>>({});
  const [summary, setSummary] = useState<SbSummary | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const startedAt = useRef(new Date().toISOString());
  const input = useRef<HTMLInputElement>(null);
  const player = useRef<HTMLAudioElement | null>(null);

  useEffect(() => { const audio = player; return () => stopPracticeAudio(audio); }, []);

  // Titles for the heading before the learner starts (the lesson itself loads per difficulty).
  const [meta, setMeta] = useState<{ point: SbPoint; lesson: SbLessonSummary } | null>(null);
  const [missing, setMissing] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/sentence-builder/points", { cache: "no-store", signal: controller.signal })
      .then(response => response.json())
      .then((value: unknown) => {
        if (!isSbPoints(value)) return;
        const point = value.find(entry => entry.key === pointKey);
        const lesson = point?.lessons.find(entry => entry.key === lessonKey);
        if (point && lesson) setMeta({ point, lesson }); else setMissing(true);
      })
      .catch(() => { /* the heading falls back to generic titles */ });
    return () => controller.abort();
  }, [pointKey, lessonKey]);

  const item: SbItem | undefined = view ? view.items[queue[position]] : undefined;
  const finished = view !== null && queue.length > 0 && position >= queue.length;

  const play = useCallback((target = item, slow = false) => {
    if (!target) return;
    playPracticeAudio({ id: target.audioId, text: target.answer, voices: target.voices, voice: settings.voice,
      rate: slow ? Math.min(settings.rate, .8) * .85 : settings.rate, player, onError: setError });
  }, [item, settings.rate, settings.voice]);

  async function start(next: Choice, onlyMissed?: string[]) {
    save(sbChoiceKey(account), next);
    setChoice(next); setBusy(true); setError(""); setSummary(null);
    try {
      const response = await fetch(`/api/sentence-builder/points/${pointKey}/lessons/${lessonKey}?difficulty=${next.difficulty}`, { cache: "no-store" });
      const value: unknown = await response.json().catch(() => null);
      if (!response.ok || !isSbLessonView(value)) throw new Error((value as { title?: string } | null)?.title ?? "Chưa tải được bài.");
      const all = value.items.map((_, index) => index);
      const order = onlyMissed ? all.filter(index => onlyMissed.includes(value.items[index].id)) : all;
      setView(value); setQueue(order);
      setPosition(onlyMissed || value.resumeIndex >= value.items.length ? 0 : value.resumeIndex);
      startedAt.current = new Date().toISOString();
      setFirstTry({}); resetItem();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Chưa tải được bài."); setChoice(null);
    } finally { setBusy(false); }
  }

  function resetItem() {
    setTyped(""); setPhase("typing"); setCheck(null); setRevealed(false);
    requestAnimationFrame(() => input.current?.focus());
  }

  // Autoplay each new item (after the learner chose how to study, so the browser allows sound).
  useEffect(() => {
    if (item && choice && settings.autoplay && phase === "typing" && !typed) play(item);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when the item changes
  }, [item?.id, choice]);

  async function submit(event?: FormEvent) {
    event?.preventDefault();
    if (!item || busy) return;
    if (phase === "correct") { next(); return; }
    if (!typed.trim()) return;
    setBusy(true); setError("");
    try {
      const response = await fetch("/api/sentence-builder/attempts", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ itemId: item.id, typed }) });
      const grade: unknown = await response.json().catch(() => null);
      if (!response.ok || !isSbGrade(grade)) throw new Error((grade as { title?: string } | null)?.title ?? "Chưa chấm được. Hãy thử lại.");
      setFirstTry(current => item.id in current ? current : { ...current, [item.id]: grade.perfect && !revealed });
      const local = checkDictation(grade.answer, typed);
      setCheck({ tokens: local.tokens, extra: local.extra });
      setPhase(grade.perfect ? "correct" : "wrong");
      if (grade.perfect && !settings.autoplay) return;
      if (grade.perfect && item.tier !== "word") play(item);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Chưa chấm được. Hãy thử lại.");
    } finally { setBusy(false); }
  }

  async function reveal() {
    if (!item || revealed || phase === "correct") return;
    setRevealed(true);
    setFirstTry(current => item.id in current ? current : { ...current, [item.id]: false });
    // Recorded as a miss so the lesson summary stays honest; failure here does not block the learner.
    void fetch("/api/sentence-builder/attempts", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ itemId: item.id, revealed: true }) }).catch(() => undefined);
    play(item);
  }

  function next() {
    stopPracticeAudio(player);
    const following = position + 1;
    setPosition(following);
    if (view && following >= queue.length) void complete();
    else resetItem();
  }

  async function complete() {
    if (!view || !choice) return;
    if (choice.mode === "speak") { setSummary({ items: queue.length, completed: queue.length, firstTry: 0, score: 0, missed: [], countedForMastery: false }); return; }
    try {
      const response = await fetch(`/api/sentence-builder/points/${pointKey}/lessons/${lessonKey}/complete`, { method: "POST",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ difficulty: choice.difficulty, startedAtUtc: startedAt.current }) });
      const value: unknown = await response.json().catch(() => null);
      if (response.ok && isSbSummary(value)) setSummary(value);
      else setError("Chưa lưu được kết quả bài. Các mục bạn đã làm vẫn được ghi lại.");
    } catch { setError("Chưa lưu được kết quả bài. Các mục bạn đã làm vẫn được ghi lại."); }
  }

  useEffect(() => {
    function shortcuts(event: KeyboardEvent) {
      if (!item || !choice) return;
      if (event.ctrlKey && event.code === "Space") { event.preventDefault(); play(item, event.shiftKey); }
      else if (event.ctrlKey && event.key === "Enter") { event.preventDefault(); void reveal(); }
      else if (event.key === "Enter" && phase === "correct" && document.activeElement !== input.current) { event.preventDefault(); next(); }
    }
    window.addEventListener("keydown", shortcuts);
    return () => window.removeEventListener("keydown", shortcuts);
  });

  const accuracy = useMemo(() => {
    const values = Object.values(firstTry);
    return values.length ? Math.round(100 * values.filter(Boolean).length / values.length) : null;
  }, [firstTry]);

  function updateSettings(change: Partial<SbSettings>) {
    const value = { ...settings, ...change };
    setSettings(value); save(sbSettingsKey(account), value);
  }

  const title = view?.lesson.title ?? meta?.lesson.title ?? "Gõ câu";
  const summaryText = view?.lesson.summary ?? meta?.lesson.summary;
  const backToPoint = sentenceBuilderHref(pointKey);

  return <main id="main-content" className={styles.page} tabIndex={-1}>
    <header className={styles.heading}>
      <nav className={styles.breadcrumb} aria-label="Đường dẫn trang"><Link href="/grammar">Ngữ pháp</Link><span aria-hidden="true">›</span>
        <Link href="/grammar/go-cau">Gõ câu</Link><span aria-hidden="true">›</span><Link href={backToPoint}>{view?.point.title ?? meta?.point.title ?? "Điểm ngữ pháp"}</Link></nav>
      <h1>{title}</h1>
      {summaryText && <p>{summaryText}</p>}
    </header>

    {missing && !choice && <section className={styles.panel} role="status"><h2>Bài này chưa có hoặc chưa được duyệt</h2>
      <p><Link className={styles.textLink} href="/grammar/go-cau">Về danh sách bài gõ câu</Link></p></section>}

    {!choice && !missing && <section className={styles.panel} aria-labelledby="setup-heading">
      <h2 id="setup-heading">Chọn cách học</h2>
      <div className={styles.setup}>
        <fieldset><legend>Chế độ</legend>{SB_MODES.map(mode => <label key={mode} className={styles.option} data-active={draftChoice.mode === mode || undefined}>
          <input type="radio" name="mode" checked={draftChoice.mode === mode} onChange={() => setDraftChoice({ ...draftChoice, mode })} />
          <strong>{modeLabels[mode].label}</strong><small>{modeLabels[mode].detail}</small></label>)}</fieldset>
        <fieldset><legend>Độ khó</legend>{SB_DIFFICULTIES.map(difficulty => <label key={difficulty} className={styles.option} data-active={draftChoice.difficulty === difficulty || undefined}>
          <input type="radio" name="difficulty" checked={draftChoice.difficulty === difficulty} onChange={() => setDraftChoice({ ...draftChoice, difficulty })} />
          <strong>{difficultyLabels[difficulty].label}</strong><small>{difficultyLabels[difficulty].detail}</small></label>)}</fieldset>
      </div>
      {error && <p className={styles.error} role="alert">{error}</p>}
      <div className={styles.actions}><Link className={styles.secondary} href={backToPoint}>Quay lại</Link>
        <button type="button" className={styles.primary} disabled={busy} onClick={() => void start(draftChoice)}>{busy ? "Đang mở…" : "Bắt đầu"}</button></div>
    </section>}

    {choice && view && <section className={styles.panel} aria-labelledby="item-heading" aria-busy={busy}>
      <div className={styles.toolbar}>
        <h2 id="item-heading">{finished ? "Hoàn thành bài" : `Mục ${Math.min(position + 1, queue.length)}/${queue.length}`}
          {item && !finished && <span className={styles.tier}>{tierLabels[item.tier]}</span>}</h2>
        <div className={styles.stats}>
          {accuracy !== null && <span className={styles.pill} title="Tỉ lệ mục đúng ngay lần gõ đầu">Đúng ngay lần đầu {accuracy}%</span>}
          <button type="button" className={styles.ghost} onClick={() => setChoice(null)}>{modeLabels[choice.mode].label} · {difficultyLabels[choice.difficulty].label}</button>
          <button type="button" className={styles.ghost} aria-expanded={showSettings} onClick={() => setShowSettings(value => !value)}>Cài đặt</button>
        </div>
      </div>
      <progress className={styles.progress} max={queue.length} value={Math.min(position, queue.length)} aria-label="Tiến độ bài" />

      {showSettings && <div className={styles.settings} role="group" aria-label="Cài đặt luyện tập">
        <label>Giọng <select value={settings.voice} onChange={event => updateSettings({ voice: event.target.value as SbSettings["voice"] })}>
          <option value="us">Anh-Mỹ</option><option value="gb">Anh-Anh</option></select></label>
        <label>Tốc độ <select value={settings.rate} onChange={event => updateSettings({ rate: Number(event.target.value) })}>
          <option value={0.8}>0.8×</option><option value={1}>1×</option><option value={1.2}>1.2×</option></select></label>
        <label><input type="checkbox" checked={settings.autoplay} onChange={event => updateSettings({ autoplay: event.target.checked })} /> Tự phát âm</label>
        <label><input type="checkbox" checked={settings.ipa} onChange={event => updateSettings({ ipa: event.target.checked })} /> Hiện phiên âm</label>
      </div>}

      {error && <p className={styles.error} role="alert">{error}</p>}

      {item && !finished && choice.mode !== "speak" && <form className={styles.item} onSubmit={submit}>
        {choice.mode === "meaning" || phase === "correct" || revealed
          ? <p className={styles.prompt} lang="vi">{item.prompt}</p>
          : <p className={styles.prompt}>Nghe rồi viết lại</p>}
        <div className={styles.slots} lang="en" aria-hidden="true">
          {phase !== "typing" && check
            // After a check, one slot per answer word: what the learner typed there, coloured; extra words follow in red.
            ? [...check.tokens.map((token, index) => <span key={index} className={styles.slot} data-status={token.status}
                style={{ minWidth: `${slotWidths(item.answer)[index] ?? 3}ch` }}>{token.status === "correct" ? token.text : token.typed ?? " "}</span>),
              ...check.extra.map((word, index) => <span key={`extra-${index}`} className={styles.slot} data-status="extra">{word}</span>)]
            : slotWords(typed, item.slots).map((word, index) => <span key={index} className={styles.slot}
                style={{ minWidth: `${slotWidths(item.answer)[index] ?? 3}ch` }}>{word || " "}</span>)}
          {/[.?!]$/u.test(item.answer) && <span className={styles.punctuation}>{item.answer.at(-1)}</span>}
        </div>
        <label className={styles.srOnly} htmlFor="sb-answer">Gõ câu tiếng Anh ({item.slots} từ)</label>
        <input id="sb-answer" ref={input} className={styles.input} value={typed} lang="en" autoComplete="off" autoCapitalize="off"
          spellCheck={false} maxLength={400} readOnly={phase === "correct"} placeholder={`${item.slots} từ`}
          onChange={event => { setTyped(event.target.value); if (phase === "wrong") setPhase("typing"); }} />
        {phase === "wrong" && <p className={styles.error} role="status">Chưa đúng: sửa các từ màu đỏ rồi bấm Enter.
          {check?.extra.length ? ` Thừa: ${check.extra.join(", ")}.` : ""}</p>}
        {(phase === "correct" || revealed) && <AnswerView item={item} ipa={settings.ipa} correct={phase === "correct"}
          ruleHref={view.point.grammarCourseId !== null && view.point.grammarLessonId !== null ? grammarHref(view.point.grammarCourseId, view.point.grammarLessonId) : null} />}
        <div className={styles.actions}>
          <button type="button" className={styles.secondary} onClick={() => play(item)}>Nghe <kbd>Ctrl</kbd><kbd>Space</kbd></button>
          <button type="button" className={styles.secondary} onClick={() => play(item, true)}>Nghe chậm</button>
          {phase !== "correct" && <button type="button" className={styles.secondary} disabled={revealed} onClick={() => void reveal()}>Hiện đáp án <kbd>Ctrl</kbd><kbd>Enter</kbd></button>}
          {phase !== "correct" && typed && <button type="button" className={styles.secondary} onClick={resetItem}>Làm lại</button>}
          <button className={styles.primary} disabled={busy || (phase !== "correct" && !typed.trim())}>
            {phase === "correct" ? (position + 1 < queue.length ? "Tiếp" : "Xem kết quả") : "Kiểm tra"} <kbd>Enter</kbd></button>
        </div>
      </form>}

      {item && !finished && choice.mode === "speak" && <SpeakPanel item={item} ipa={settings.ipa} onPlay={() => play(item)} onNext={next}
        last={position + 1 >= queue.length} />}

      {finished && <div className={styles.summary} role="status">
        {summary && choice.mode !== "speak" ? <>
          <p className={styles.big}><strong>{summary.firstTry}/{summary.items}</strong> mục đúng ngay lần đầu ({Math.round(summary.score)}%).</p>
          {summary.countedForMastery
            ? <p>Kết quả đã được tính vào mức thành thạo của điểm ngữ pháp này.</p>
            : choice.difficulty !== "advanced" && <p className={styles.muted}>Làm bài ở độ khó Nâng cao để kết quả được tính vào mức thành thạo.</p>}
          {summary.missed.length > 0 && <>
            <h3>Các mục cần ôn ({summary.missed.length})</h3>
            <ul className={styles.missed}>{view.items.filter(entry => summary.missed.includes(entry.id)).map(entry =>
              <li key={entry.id}><span lang="en">{entry.answer}</span><small lang="vi">{entry.prompt}</small></li>)}</ul>
          </>}
        </> : <p className={styles.big}>Bạn đã đọc hết {queue.length} câu.</p>}
        <div className={styles.actions}>
          {summary && summary.missed.length > 0 && <button type="button" className={styles.primary} onClick={() => void start(choice, summary.missed)}>Ôn lại các mục sai</button>}
          <button type="button" className={styles.secondary} onClick={() => setChoice(null)}>Học lại với cách khác</button>
          <NextLesson view={view} />
        </div>
      </div>}
    </section>}
  </main>;
}

function NextLesson({ view }: { view: SbLessonView }) {
  const lessons = view.point.lessons;
  const following = lessons[lessons.findIndex(lesson => lesson.key === view.lesson.key) + 1];
  return following
    ? <Link className={styles.secondary} href={sentenceBuilderHref(view.point.key, following.key)} onClick={() => window.scrollTo(0, 0)}>Bài tiếp: {following.title}</Link>
    : <Link className={styles.secondary} href="/grammar/go-cau">Về danh sách bài</Link>;
}
