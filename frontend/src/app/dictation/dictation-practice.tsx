"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import Icon from "@/components/site-icon";
import { checkDictation, DICTATION_LEVELS, dictationHint, dictationWords, isDictationProgress, isDictationSet, type DictationCheck,
  type DictationLevel, type DictationLevelProgress, type DictationMode, type DictationSentence, type DictationSet } from "@/lib/dictation";
import styles from "./dictation.module.css";

const modes: { key: DictationMode; label: string; detail: string }[] = [
  { key: "hint", label: "Có gợi ý", detail: "Thấy số từ và dấu câu" },
  { key: "free", label: "Tự do", detail: "Chỉ nghe rồi gõ" },
  { key: "listen", label: "Nghe nhiều lần", detail: "Câu chỉ hiện sau khi kiểm tra" },
];
const statusLabel = { correct: "đúng", wrong: "sai", missing: "thiếu" } as const;

const voiceOf = { "en-US": "us", "en-GB": "gb" } as const;
type SentenceWork = {
  typed?: string;
  checked?: DictationCheck;
  editing?: boolean;
  hint?: "initials" | "firstWord";
  saveFailed?: boolean;
};

function stopPlayback(player: { current: HTMLAudioElement | null }) {
  const audio = player.current;
  player.current = null;
  audio?.pause();
  if ("speechSynthesis" in window) window.speechSynthesis.cancel();
}

/** Stored audio when the sentence has it for this voice; otherwise (or if it fails to play) the browser voice. */
function playSentence(sentence: DictationSentence, slow: boolean, accent: "en-US" | "en-GB", player: { current: HTMLAudioElement | null },
  onError: (message: string) => void) {
  stopPlayback(player);
  const voice = voiceOf[accent];
  if (!sentence.voices.includes(voice)) { speak(sentence.text, slow, accent, onError); return; }
  const audio = new Audio(`/api/dictation/audio/${sentence.id}?voice=${voice}`);
  audio.playbackRate = slow ? .75 : 1;
  player.current = audio;
  let fellBack = false;
  const fallBack = () => { if (!fellBack && player.current === audio) { fellBack = true; speak(sentence.text, slow, accent, onError); } };
  audio.onerror = fallBack;
  audio.play().catch(error => { if (!(error instanceof DOMException && error.name === "AbortError")) fallBack(); });
}

function speak(text: string, slow: boolean, accent: "en-US" | "en-GB", onError: (message: string) => void) {
  if (!("speechSynthesis" in window)) { onError("Trình duyệt chưa hỗ trợ đọc câu. Hãy dùng Chrome hoặc Edge."); return; }
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = accent;
  utterance.rate = slow ? .7 : .95;
  const voice = window.speechSynthesis.getVoices().find(item => item.lang === accent);
  if (voice) utterance.voice = voice;
  utterance.onerror = event => { if (event.error !== "canceled" && event.error !== "interrupted") onError("Chưa phát được câu. Hãy thử lại."); };
  window.speechSynthesis.speak(utterance);
}

export default function DictationPractice({ account, initialLevel }: { account: string; initialLevel: string }) {
  const [level, setLevel] = useState<DictationLevel>(initialLevel as DictationLevel);
  const [mode, setMode] = useState<DictationMode>("hint");
  const [accent, setAccent] = useState<"en-US" | "en-GB">("en-US");
  const [set, setSet] = useState<DictationSet | null>(null);
  const [index, setIndex] = useState(0);
  const [furthestIndex, setFurthestIndex] = useState(0);
  const [answers, setAnswers] = useState<Partial<Record<number, SentenceWork>>>({});
  const [progress, setProgress] = useState<DictationLevelProgress[]>([]);
  const saveQueue = useRef(Promise.resolve());
  const player = useRef<HTMLAudioElement | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const input = useRef<HTMLTextAreaElement>(null);
  const feedback = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);

  const [round, setRound] = useState(0);
  // State only changes after the request settles; resets happen in the handlers that start a new round.
  useEffect(() => {
    const controller = new AbortController();
    fetch(`/api/dictation/sentences?level=${level}`, { cache: "no-store", signal: controller.signal })
      .then(async response => {
        const value: unknown = await response.json();
        if (!response.ok || !isDictationSet(value) || value.sentences.length === 0) throw new Error();
        setSet(value); setError("");
      })
      .catch(() => { if (!controller.signal.aborted) { setSet(null); setError("Chưa tải được câu. Hãy thử lại."); } })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [level, round]);

  useEffect(() => {
    const controller = new AbortController();
    const pending = saveQueue.current;
    fetch("/api/dictation/progress", { cache: "no-store", signal: controller.signal })
      .then(async response => {
        const value: unknown = await response.json();
        if (!controller.signal.aborted && pending === saveQueue.current && response.ok && isDictationProgress(value)) setProgress(value);
      })
      .catch(() => { /* progress chips are optional */ });
    return () => controller.abort();
  }, [account]);

  useEffect(() => () => stopPlayback(player), []);

  const startRound = useCallback((next: DictationLevel) => {
    stopPlayback(player);
    setLoading(true); setError(""); setSet(null); setAnswers({}); setIndex(0); setFurthestIndex(0);
    setLevel(next); setRound(value => value + 1);
  }, []);

  const sentence = set?.sentences[index];
  const finished = set !== null && index >= set.sentences.length;
  const work = answers[index];
  const typed = work?.typed ?? "";
  const result = work?.editing ? undefined : work?.checked;
  const checkedAnswers = Object.values(answers).flatMap(answer => answer?.checked ? [answer.checked] : []);
  const perfect = checkedAnswers.filter(answer => answer.perfect).length;
  const words = sentence ? dictationWords(sentence.text) : [];
  const inlineHint = mode === "hint" && !result;
  const blanks = sentence && inlineHint ? dictationHint(sentence.text, dictationWords(typed).length) : "";
  const play = (slow = false) => sentence && playSentence(sentence, slow, accent, player, setError);
  const levelProgress = (item: DictationLevel) => progress.find(entry => entry.level === item);

  function updateAnswer(update: (answer: SentenceWork) => SentenceWork) {
    setAnswers(current => {
      const answer = current[index] ?? {};
      const updated = update(answer);
      return updated === answer ? current : { ...current, [index]: updated };
    });
  }

  function check(event: FormEvent) {
    event.preventDefault();
    if (!sentence || result || !typed.trim()) return;
    const checked = checkDictation(sentence.text, typed);
    updateAnswer(answer => ({ ...answer, checked, editing: false, saveFailed: false }));
    requestAnimationFrame(() => feedback.current?.focus());

    // Keep progress responses in submission order when the learner moves on before a save finishes.
    saveQueue.current = saveQueue.current.then(async () => {
      try {
        const response = await fetch("/api/dictation/attempts", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ sentenceId: sentence.id, correctWords: checked.correct, totalWords: checked.total }) });
        const value: unknown = await response.json();
        if (!response.ok || !isDictationProgress(value)) throw new Error("Progress save failed");
        setProgress(value);
      } catch {
        updateAnswer(answer => answer.checked === checked ? { ...answer, saveFailed: true } : answer);
      }
    });
  }

  function editAnswer() {
    updateAnswer(answer => ({ ...answer, editing: true }));
    requestAnimationFrame(() => input.current?.focus());
  }

  function goToSentence(next: number) {
    stopPlayback(player);
    setError("");
    setIndex(next);
    setFurthestIndex(current => Math.max(current, next));
    requestAnimationFrame(() => (feedback.current ?? input.current ?? heading.current)?.focus());
  }

  return <main id="main-content" className={styles.page} tabIndex={-1}>
    <header className={styles.heading}>
      <nav className={styles.breadcrumb} aria-label="Đường dẫn trang"><Link href="/dashboard">Tổng quan</Link><Icon name="chevron" /><span aria-current="page">Chép chính tả</span></nav>
      <h1>Chép chính tả</h1>
      <p>Nghe một câu tiếng Anh rồi gõ lại. LEWA chấm từng từ: đúng, sai hay thiếu. Luyện nghe, chính tả và nhớ mẫu câu cùng lúc.</p>
    </header>

    <section className={styles.panel} aria-label="Thiết lập">
      <div className={styles.controls}>
        <fieldset><legend>Cấp độ câu</legend>
          {DICTATION_LEVELS.map(item => <label key={item} className={styles.chip} data-active={item === level || undefined}>
            <input type="radio" name="level" value={item} checked={item === level} onChange={() => startRound(item)} />{item}
            {levelProgress(item) && levelProgress(item)!.practised > 0 && <small title={`Đã luyện ${levelProgress(item)!.practised}/${levelProgress(item)!.available} câu, đúng hoàn toàn ${levelProgress(item)!.perfect} câu`}>
              {levelProgress(item)!.practised}/{levelProgress(item)!.available}</small>}</label>)}
        </fieldset>
        <fieldset><legend>Cách luyện</legend>
          {modes.map(item => <label key={item.key} className={styles.chip} data-active={item.key === mode || undefined} title={item.detail}>
            <input type="radio" name="mode" value={item.key} checked={item.key === mode} onChange={() => setMode(item.key)} />{item.label}</label>)}
        </fieldset>
        <fieldset><legend>Giọng đọc</legend>
          {(["en-US", "en-GB"] as const).map(item => <label key={item} className={styles.chip} data-active={item === accent || undefined}>
            <input type="radio" name="accent" value={item} checked={item === accent} onChange={() => setAccent(item)} />{item === "en-US" ? "Anh-Mỹ" : "Anh-Anh"}</label>)}
        </fieldset>
      </div>
    </section>

    <section className={styles.panel} aria-labelledby="dictation-heading" aria-busy={loading}>
      <div className={styles.toolbar}>
        <h2 id="dictation-heading" tabIndex={-1} ref={heading}>{finished ? "Hoàn thành lượt luyện" : set ? `Câu ${index + 1}/${set.sentences.length}` : "Đang tải…"}</h2>
        {set && <span className={styles.pill}>Đúng hoàn toàn {perfect}/{checkedAnswers.length}</span>}
      </div>
      {error && <p className={styles.error} role="alert">{error}</p>}
      {loading && <p role="status">Đang tải câu…</p>}

      {sentence && !finished && <form onSubmit={check} className={styles.exercise}>
        <div className={styles.listen}>
          <button type="button" className={styles.primary} onClick={() => play()}><Icon name="volume" />Nghe câu</button>
          <button type="button" className={styles.secondary} onClick={() => play(true)}>Nghe chậm</button>
          {!result && work?.hint !== "firstWord" && <button type="button" className={styles.secondary}
            onClick={() => {
              const hint = work?.hint === "initials" ? "firstWord" : "initials";
              updateAnswer(answer => ({ ...answer, hint }));
              if (hint === "firstWord") requestAnimationFrame(() => input.current?.focus());
            }}>
            {work?.hint === "initials" ? "Hiện từ đầu" : "Gợi ý"}
          </button>}
        </div>
        {!result && work?.hint && <p className={styles.clue} role="status">
          {work.hint === "initials" ? "Chữ đầu mỗi từ: " : "Từ đầu: "}
          <span lang="en">{work.hint === "initials" ? words.map(word => `${Array.from(word)[0]}…`).join(" ") : words[0]}</span>
        </p>}
        <div className={styles.answer}>
          <label htmlFor="dictation-answer">Gõ lại câu bạn nghe được</label>
          {inlineHint && <span id="dictation-word-count" className={styles.srOnly}>Câu có {words.length} từ.</span>}
          <div className={styles.input} data-inline-hint={inlineHint || undefined}>
            {inlineHint && <span className={styles.inlineHint} aria-hidden="true">
              <span>{typed}</span>{blanks && typed && !/\s$/u.test(typed) ? " " : ""}{blanks}
            </span>}
            <textarea id="dictation-answer" aria-describedby={inlineHint ? "dictation-word-count" : undefined}
              ref={input} rows={2} value={typed} maxLength={400} readOnly={!!result} lang="en" spellCheck={false}
              autoComplete="off" onChange={event => {
                const value = event.target.value;
                updateAnswer(answer => ({ ...answer, typed: value }));
              }}
              onKeyDown={event => {
                if (!result && event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  event.currentTarget.form?.requestSubmit();
                }
              }} />
          </div>
        </div>
        {result && <div className={styles.result} role="status" tabIndex={-1} ref={feedback}>
            <p><strong>{result.perfect ? "Chính xác!" : `Đúng ${result.correct}/${result.total} từ`}</strong></p>
            <p className={styles.tokens} lang="en">{result.tokens.map((token, position) => <span key={position} data-status={token.status}
              title={token.status === "wrong" ? `Bạn gõ: ${token.typed}` : statusLabel[token.status]}>
              {token.status === "wrong" && <del>{token.typed}</del>}{token.text}<span className={styles.srOnly}> ({statusLabel[token.status]})</span></span>)}</p>
            {result.extra.length > 0 && <p>Thừa: <span lang="en">{result.extra.join(", ")}</span></p>}
            {work?.saveFailed && <p className={styles.error}>Chưa lưu được kết quả câu này vào tiến độ.</p>}
            <p className={styles.sentence} lang="en">{sentence.text}</p>
          </div>}
        <div className={styles.listen}>
          {index > 0 && <button type="button" className={styles.secondary} onClick={() => goToSentence(index - 1)}>Câu trước</button>}
          {result && <button type="button" className={styles.secondary} onClick={editAnswer}>Sửa câu trả lời</button>}
          {!result && <button type="submit" className={styles.primary} disabled={!typed.trim()}>Kiểm tra</button>}
          {(result || index < furthestIndex) && <button type="button" className={styles.primary} onClick={() => goToSentence(index + 1)}>
            {index + 1 < (set?.sentences.length ?? 0) ? "Câu tiếp" : "Xem kết quả"}
          </button>}
        </div>
      </form>}

      {finished && <div className={styles.summary}>
        <p><strong>{perfect}/{checkedAnswers.length}</strong> câu đúng hoàn toàn ở cấp {level}.</p>
        <div className={styles.listen}>
          <button type="button" className={styles.secondary} onClick={() => goToSentence(index - 1)}>Câu trước</button>
          <button type="button" className={styles.primary} onClick={() => startRound(level)}>Luyện 10 câu mới</button>
        </div>
      </div>}
      {finished && levelProgress(level) && <p>Cấp {level}: đã luyện {levelProgress(level)!.practised}/{levelProgress(level)!.available} câu, đúng hoàn toàn {levelProgress(level)!.perfect} câu. Lượt sau ưu tiên câu bạn chưa gặp hoặc chưa đúng hết.</p>}
      {set && <p className={styles.source}>Nguồn câu: {set.source}. {set.sentences.some(item => item.voices.length > 0)
        ? "Giọng đọc tạo sẵn bằng mô hình Kokoro-82M (giọng máy); câu chưa có thì trình duyệt tự đọc."
        : "Giọng đọc là giọng máy của trình duyệt."}</p>}
    </section>
  </main>;
}
