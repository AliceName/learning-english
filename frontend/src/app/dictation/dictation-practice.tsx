"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import Icon from "@/components/site-icon";
import { recordLearningInteraction } from "@/lib/learning-activity";
import { addDictationProgress, checkDictation, DICTATION_LEVELS, dictationHint, dictationProgressKey, isDictationSet,
  readDictationProgress, type DictationCheck, type DictationLevel, type DictationMode, type DictationProgress,
  type DictationSet } from "@/lib/dictation";
import styles from "./dictation.module.css";

const modes: { key: DictationMode; label: string; detail: string }[] = [
  { key: "hint", label: "Có gợi ý", detail: "Thấy số từ và dấu câu" },
  { key: "free", label: "Tự do", detail: "Chỉ nghe rồi gõ" },
  { key: "listen", label: "Nghe nhiều lần", detail: "Câu chỉ hiện sau khi kiểm tra" },
];
const statusLabel = { correct: "đúng", wrong: "sai", missing: "thiếu" } as const;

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
  const [typed, setTyped] = useState("");
  const [result, setResult] = useState<DictationCheck | null>(null);
  const [score, setScore] = useState({ done: 0, perfect: 0 });
  const [progress, setProgress] = useState<DictationProgress>({});
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const input = useRef<HTMLTextAreaElement>(null);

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
      .finally(() => { if (!controller.signal.aborted) { setLoading(false); setProgress(readDictationProgress(account)); } });
    return () => controller.abort();
  }, [level, round, account]);

  const startRound = useCallback((next: DictationLevel) => {
    setLoading(true); setError(""); setResult(null); setTyped(""); setIndex(0); setScore({ done: 0, perfect: 0 });
    setLevel(next); setRound(value => value + 1);
  }, []);

  const sentence = set?.sentences[index];
  const finished = set !== null && index >= set.sentences.length;
  const play = (slow = false) => sentence && speak(sentence.text, slow, accent, setError);

  function check(event: FormEvent) {
    event.preventDefault();
    if (!sentence || result) return;
    const checked = checkDictation(sentence.text, typed);
    setResult(checked);
    setScore(current => ({ done: current.done + 1, perfect: current.perfect + (checked.perfect ? 1 : 0) }));
    const next = addDictationProgress(progress, level, checked.perfect);
    setProgress(next);
    try { window.localStorage.setItem(dictationProgressKey(account), JSON.stringify(next)); } catch { /* progress is optional */ }
    void recordLearningInteraction("listening");
  }

  function nextSentence() {
    setIndex(current => current + 1); setResult(null); setTyped("");
    requestAnimationFrame(() => input.current?.focus());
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
            {progress[item] && <small>{progress[item]!.sentences} câu</small>}</label>)}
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
        <h2 id="dictation-heading">{finished ? "Hoàn thành lượt luyện" : set ? `Câu ${index + 1}/${set.sentences.length}` : "Đang tải…"}</h2>
        {set && <span className={styles.pill}>Đúng hoàn toàn {score.perfect}/{score.done}</span>}
      </div>
      {error && <p className={styles.error} role="alert">{error}</p>}
      {loading && <p role="status">Đang tải câu…</p>}

      {sentence && !finished && <form onSubmit={check} className={styles.exercise}>
        <div className={styles.listen}>
          <button type="button" className={styles.primary} onClick={() => play()}><Icon name="volume" />Nghe câu</button>
          <button type="button" className={styles.secondary} onClick={() => play(true)}>Nghe chậm</button>
        </div>
        {mode === "hint" && !result && <p className={styles.hint} aria-label="Gợi ý số từ">{dictationHint(sentence.text)}</p>}
        <label className={styles.answer}>Gõ lại câu bạn nghe được
          <textarea ref={input} rows={2} value={typed} maxLength={400} disabled={result !== null} lang="en" spellCheck={false}
            autoComplete="off" onChange={event => setTyped(event.target.value)}
            onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} />
        </label>
        {!result ? <button className={styles.primary} disabled={!typed.trim()}>Kiểm tra</button> : <>
          <div className={styles.result} role="status">
            <p><strong>{result.perfect ? "Chính xác!" : `Đúng ${result.correct}/${result.total} từ`}</strong></p>
            <p className={styles.tokens} lang="en">{result.tokens.map((token, position) => <span key={position} data-status={token.status}
              title={token.status === "wrong" ? `Bạn gõ: ${token.typed}` : statusLabel[token.status]}>
              {token.status === "wrong" && <del>{token.typed}</del>}{token.text}<span className={styles.srOnly}> ({statusLabel[token.status]})</span></span>)}</p>
            {result.extra.length > 0 && <p>Thừa: <span lang="en">{result.extra.join(", ")}</span></p>}
            <p className={styles.sentence} lang="en">{sentence.text}</p>
          </div>
          <div className={styles.listen}>
            <button type="button" className={styles.secondary} onClick={() => play()}>Nghe lại</button>
            <button type="button" className={styles.primary} onClick={nextSentence} autoFocus>{index + 1 < (set?.sentences.length ?? 0) ? "Câu tiếp" : "Xem kết quả"}</button>
          </div>
        </>}
      </form>}

      {finished && <div className={styles.summary}>
        <p><strong>{score.perfect}/{score.done}</strong> câu đúng hoàn toàn ở cấp {level}.</p>
        <button type="button" className={styles.primary} onClick={() => startRound(level)}>Luyện 10 câu mới</button>
      </div>}
      {set && <p className={styles.source}>Nguồn câu: {set.source}. Giọng đọc là giọng máy của trình duyệt.</p>}
    </section>
  </main>;
}
