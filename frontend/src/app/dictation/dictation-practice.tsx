"use client";

import Image from "next/image";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import Icon from "@/components/site-icon";
import { checkDictation, DICTATION_LEVELS, dictationHint, dictationWords, isDictationProgress, isDictationSet, type DictationCheck,
  type DictationLevel, type DictationLevelProgress, type DictationMode, type DictationSentence, type DictationSet } from "@/lib/dictation";
import { TranslationScenery } from "@/components/translation-practice/translation-artwork";
import layout from "@/components/translation-practice/translation-practice.module.css";
import { RoundSummary, SentenceResults } from "./dictation-results";
import styles from "./dictation.module.css";

const modes: { key: DictationMode; label: string; detail: string }[] = [
  { key: "hint", label: "Có gợi ý", detail: "Thấy số từ và dấu câu" },
  { key: "free", label: "Tự do", detail: "Chỉ nghe rồi gõ" },
  { key: "listen", label: "Nghe nhiều lần", detail: "Câu chỉ hiện sau khi kiểm tra" },
];
const answerLimit = 400;
const sourceUrl = "https://github.com/yukiar/CEFR-SP";

function DictationHeader() {
  return <header className={styles.heading}>
    <nav className={layout.breadcrumb} aria-label="Đường dẫn trang">
      <Link href="/dashboard" aria-label="Trang chủ"><Icon name="home" /></Link>
      <Icon name="chevron" /><span aria-current="page">Chép chính tả</span>
    </nav>
    <div className={styles.title}>
      <span className={styles.titleIcon}><Icon name="headphones" /></span>
      <h1>Chép chính tả<Icon name="sparkles" /></h1>
    </div>
    <p>Nghe một câu tiếng Anh rồi gõ lại. LEWA chấm từng từ: đúng, sai hay thiếu.{" "}
      <span>Luyện nghe, chính tả và nhớ mẫu câu cùng lúc.</span></p>
    <Image className={styles.mascot} src="/illustrations/translation-cat.svg" width={348} height={190} alt="" loading="eager" />
  </header>;
}

function SentenceSource({ set }: { set: DictationSet }) {
  const attribution = set.source.replace(sourceUrl, "").trim();
  return <footer className={styles.source}>
    <Icon name="book" />
    <p>Nguồn câu: <a href={sourceUrl} target="_blank" rel="noopener noreferrer">{attribution}</a>{" "}
      {set.sentences.some(item => item.voices.length > 0)
        ? "Giọng đọc tạo sẵn bằng mô hình Kokoro-82M (giọng máy); câu chưa có thì trình duyệt tự đọc."
        : "Giọng đọc là giọng máy của trình duyệt."}</p>
  </footer>;
}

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
  const [retry, setRetry] = useState(0);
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
  }, [level, round, retry]);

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
  }, [account, retry]);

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
  const entered = inlineHint ? dictationWords(typed).length : 0;
  const blanks = sentence && inlineHint ? dictationHint(sentence.text, entered) : "";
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

  return <main id="main-content" className={layout.page} tabIndex={-1}>
    <TranslationScenery />
    <div className={styles.content}>
      <DictationHeader />
      <section className={`${styles.card} ${styles.controls}`} aria-label="Thiết lập">
        <fieldset>
          <legend>Cấp độ</legend>
          {DICTATION_LEVELS.map(item => {
            const stats = levelProgress(item);
            return <label key={item} className={styles.chip}>
              <input type="radio" name="level" value={item} checked={item === level} onChange={() => startRound(item)} />
              {item}
              {stats && stats.practised > 0 && <small title={`Đã luyện ${stats.practised}/${stats.available} câu, đúng hoàn toàn ${stats.perfect} câu`}>
                {stats.practised}/{stats.available}
              </small>}
            </label>;
          })}
        </fieldset>
        <fieldset>
          <legend>Cách luyện</legend>
          {modes.map(item => <label key={item.key} className={styles.chip} title={item.detail}>
            <input type="radio" name="mode" value={item.key} checked={item.key === mode} onChange={() => setMode(item.key)} />{item.label}
          </label>)}
        </fieldset>
        <fieldset>
          <legend>Giọng đọc</legend>
          {(["en-US", "en-GB"] as const).map(item => <label key={item} className={styles.chip}>
            <input type="radio" name="accent" value={item} checked={item === accent} onChange={() => setAccent(item)} />
            {item === "en-US" ? "Anh–Mỹ" : "Anh–Anh"}
          </label>)}
        </fieldset>
      </section>

      <div className={sentence ? styles.columns : undefined}>
        <section className={styles.card} aria-labelledby="dictation-heading" aria-busy={loading}>
          <div className={styles.toolbar}>
            <h2 className={styles.ribbon} id="dictation-heading" tabIndex={-1} ref={heading}>
              {finished ? "Hoàn thành lượt luyện" : set ? `Câu ${index + 1}/${set.sentences.length}` : loading ? "Đang tải…" : "Lượt luyện"}
            </h2>
            {set && !finished && <span className={styles.pill}>Đúng hoàn toàn {perfect}/{set.sentences.length}</span>}
          </div>
          {error && <p className={styles.error} role="alert">{error}</p>}
          {!loading && !set && <button type="button" className={styles.secondary} onClick={() => {
            setError(""); setLoading(true); setRetry(value => value + 1);
          }}>Thử lại</button>}
          {loading && <p role="status">Đang tải câu…</p>}

          {sentence && <form onSubmit={check} className={styles.exercise}>
            <div className={styles.listen}>
              <button type="button" className={styles.play} onClick={() => play()}>
                <span><Icon name="play" /></span>{result ? "Nghe lại" : "Nghe câu"}
              </button>
              <button type="button" className={styles.slow} onClick={() => play(true)}>
                <Icon name="clock" />Nghe chậm
              </button>
            </div>
            <div className={styles.answer}>
              <div className={styles.answerLabel}>
                <label htmlFor="dictation-answer"><Icon name="writing" />Gõ lại câu bạn nghe được</label>
                <span>{typed.length} / {answerLimit} ký tự</span>
              </div>
              <div className={styles.input} data-inline-hint={inlineHint || undefined}>
                {inlineHint && <span className={styles.inlineHint} aria-hidden="true">
                  <span>{typed}</span>{blanks && typed && !/\s$/u.test(typed) ? " " : ""}{blanks}
                </span>}
                <textarea id="dictation-answer" aria-describedby={inlineHint ? "dictation-word-count" : undefined}
                  ref={input} rows={3} value={typed} maxLength={answerLimit} readOnly={!!result} lang="en" spellCheck={false}
                  placeholder={inlineHint ? undefined : mode === "listen" ? "Nghe lại nếu cần rồi gõ câu tiếng Anh…" : "Nhập câu tiếng Anh vào đây…"}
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
              {inlineHint && <span id="dictation-word-count" className={styles.wordCount}>
                {entered ? `Đã nhập ${entered}/${words.length} từ` : `Câu có ${words.length} từ.`}
              </span>}
              {!result && work?.hint && <p className={styles.clue} role="status">
                {work.hint === "initials" ? "Chữ đầu mỗi từ: " : "Từ đầu: "}
                <span lang="en">{work.hint === "initials" ? words.map(word => `${Array.from(word)[0]}…`).join(" ") : words[0]}</span>
              </p>}
            </div>
            <div className={styles.actions}>
              {!result && work?.hint !== "firstWord" && <button type="button" className={styles.secondary}
                onClick={() => {
                  const hint = work?.hint === "initials" ? "firstWord" : "initials";
                  updateAnswer(answer => ({ ...answer, hint }));
                  if (hint === "firstWord") requestAnimationFrame(() => input.current?.focus());
                }}>
                <Icon name="bulb" />{work?.hint === "initials" ? "Hiện từ đầu" : "Gợi ý"}
              </button>}
              {index > 0 && <button type="button" className={styles.secondary} onClick={() => goToSentence(index - 1)}>
                <Icon name="arrow" className={styles.back} />Câu trước
              </button>}
              {result && <button type="button" className={styles.secondary} onClick={editAnswer}><Icon name="edit" />Sửa câu trả lời</button>}
              {!result && <button type="submit" className={styles.primary} disabled={!typed.trim()}><Icon name="check" />Kiểm tra</button>}
              {(result || index < furthestIndex) && <button type="button" className={styles.primary} onClick={() => goToSentence(index + 1)}>
                {index + 1 < (set?.sentences.length ?? 0) ? "Câu tiếp theo" : "Xem kết quả"}<Icon name="arrow" />
              </button>}
            </div>
          </form>}

          {finished && <RoundSummary level={level} perfect={perfect} total={checkedAnswers.length} progress={levelProgress(level)}
            onPrevious={() => goToSentence(index - 1)} onRestart={() => startRound(level)} />}
        </section>
        {sentence && <SentenceResults result={result} sentence={sentence.text} saveFailed={work?.saveFailed} feedback={feedback} />}
      </div>
      {set && <SentenceSource set={set} />}
    </div>
  </main>;
}
