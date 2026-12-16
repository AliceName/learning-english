"use client";

import { recordLearningInteraction, notifyLearningActivity } from "@/lib/learning-activity";

import { useEffect, useId, useRef, useState } from "react";
import Image from "next/image";
import Icon from "@/components/site-icon";
import { practiceAttempts, type PracticeContext, type PracticeResult, type PracticeSentence } from "@/lib/free-speaking-history";
import { comparePracticeAttempts, speakingReviewPlan, type SpeakingReviewPlan } from "@/lib/free-speaking-practice";
import { recordingIssueAdvice } from "@/lib/speaking-recording-issue";
import { PcmRecorder, type RecordingStopReason } from "@/lib/pcm-recorder";
import { feedbackMode, primaryWordAdvice, scoreExplanation } from "@/lib/pronunciation-feedback";
import type { SpeakingAssessment, SpeakingWord } from "@/lib/speaking";
import { microphoneError, wordAudioRange } from "@/lib/speaking-practice";
import PronunciationFeedback from "./pronunciation-feedback";
import styles from "./free-speaking.module.css";

const maxSeconds = 12;
const maxBytes = 2 * 1024 * 1024;
type Phase = "idle" | "creating" | "starting" | "recording" | "encoding" | "scoring";

export function playSample(text: string, reportError: (message: string) => void) {
  if (!("speechSynthesis" in window)) { reportError("Trình duyệt chưa hỗ trợ giọng mẫu."); return; }
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = "en-US";
  utterance.rate = .85;
  utterance.onstart = () => { void recordLearningInteraction("speaking"); };
  utterance.onerror = event => {
    if (event.error !== "canceled" && event.error !== "interrupted") reportError("Chưa phát được giọng mẫu. Vui lòng thử lại.");
  };
  window.speechSynthesis.speak(utterance);
}

export default function FreeSpeakingDialog({ initialSentence, showResult, initialReview, storageNotice, onCreate, onScore, onClose }: {
  initialSentence?: PracticeSentence;
  showResult?: boolean;
  initialReview?: SpeakingReviewPlan;
  storageNotice?: string;
  onCreate: (text: string, context?: PracticeContext) => PracticeSentence | Promise<PracticeSentence>;
  onScore: (sentence: PracticeSentence, result: PracticeResult) => Promise<PracticeSentence>;
  onClose: () => void;
}) {
  const [sentence, setSentence] = useState(initialSentence);
  const [text, setText] = useState("");
  const [showingResult, setShowingResult] = useState(!!showResult);
  const [phase, setPhase] = useState<Phase>("idle");
  const [elapsed, setElapsed] = useState(0);
  const [level, setLevel] = useState(0);
  const [clip, setClip] = useState<Blob | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [result, setResult] = useState(initialSentence?.result);
  const [selectedAttempt, setSelectedAttempt] = useState(initialSentence ? practiceAttempts(initialSentence)[0]?.id : undefined);
  const [review, setReview] = useState(initialReview);
  const [reviewIndex, setReviewIndex] = useState(0);
  const modal = useRef<HTMLDialogElement>(null);
  const audio = useRef<HTMLAudioElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const recorder = useRef<PcmRecorder | null>(null);
  const recordingRequest = useRef<AbortController | null>(null);
  const scoreRequest = useRef<AbortController | null>(null);
  const endOfWord = useRef<number | null>(null);
  const mounted = useRef(false);
  const titleId = useId();
  const stageId = useId();
  const textId = useId();
  const hintId = useId();
  const recording = showingResult ? result?.recording : clip;
  const busy = phase !== "idle";
  const resultVisible = showingResult && !!result;
  const advice = resultVisible ? primaryWordAdvice(result.assessment) : null;
  const attempts = sentence ? practiceAttempts(sentence) : [];
  const selected = attempts.find(attempt => attempt.id === selectedAttempt);
  const comparison = selected ? comparePracticeAttempts(selected, attempts) : null;

  useEffect(() => {
    mounted.current = true;
    modal.current?.showModal();
    return () => {
      mounted.current = false;
      recordingRequest.current?.abort();
      recorder.current?.dispose();
      scoreRequest.current?.abort();
      window.speechSynthesis?.cancel();
    };
  }, []);

  useEffect(() => {
    const player = audio.current;
    if (!recording || !player) return;
    const url = URL.createObjectURL(recording);
    player.src = url;
    return () => {
      player.pause();
      player.removeAttribute("src");
      URL.revokeObjectURL(url);
      endOfWord.current = null;
    };
  }, [recording, showingResult]);

  useEffect(() => {
    if (!sentence) return;
    heading.current?.focus();
  }, [sentence, showingResult]);

  function stopPlayback() {
    window.speechSynthesis?.cancel();
    audio.current?.pause();
    endOfWord.current = null;
  }

  async function createSentence(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    const input = text.trim().replace(/\s+/g, " ");
    if (!input || !/^[A-Za-z '’.,!?;:()"\-]+$/.test(input)) {
      setError("Nhập câu tiếng Anh và viết số thành chữ.");
      return;
    }
    const wordCount = input.match(/[A-Za-z]+(?:['’][A-Za-z]+)*/g)?.length ?? 0;
    if (wordCount < 1 || wordCount > 35) {
      setError("Câu luyện nói cần có từ 1 đến 35 từ.");
      return;
    }
    setPhase("creating"); setError("");
    const saved = await onCreate(input);
    if (!mounted.current) return;
    setSentence(saved);
    setResult(saved.result);
    setSelectedAttempt(practiceAttempts(saved)[0]?.id);
    setPhase("idle");
  }

  async function finish(reason?: RecordingStopReason) {
    const active = recorder.current;
    if (!active) return;
    recorder.current = null;
    setPhase("encoding"); setLevel(0);
    try {
      const blob = await active.finish();
      if (!mounted.current) return;
      setClip(blob);
      setMessage(reason === "limit" ? "Đã đủ 12 giây. Hãy nghe lại để kiểm tra bạn đã đọc trọn câu." : "Bản ghi đã sẵn sàng để chấm.");
    } catch (error) {
      if (mounted.current) setError(error instanceof Error ? error.message : "Chưa tạo được bản ghi. Vui lòng thử lại.");
    } finally { if (mounted.current) setPhase("idle"); }
  }

  async function start() {
    if (busy || recordingRequest.current) return;
    stopPlayback();
    setPhase("starting"); setError(""); setMessage(""); setElapsed(0);
    const controller = new AbortController();
    recordingRequest.current = controller;
    try {
      const active = await PcmRecorder.start(maxSeconds, (seconds, volume) => {
        if (!controller.signal.aborted) { setElapsed(seconds); setLevel(volume); }
      }, reason => { void finish(reason); }, { signal: controller.signal });
      if (controller.signal.aborted) { active.dispose(); return; }
      recorder.current = active; setPhase("recording");
    } catch (error) {
      if (!controller.signal.aborted) { setError(microphoneError(error)); setPhase("idle"); }
    } finally {
      if (recordingRequest.current === controller) recordingRequest.current = null;
    }
  }

  function upload(file?: File) {
    if (!file || busy) return;
    if (!file.name.toLowerCase().endsWith(".wav") || file.size < 44 || file.size > maxBytes) {
      setError("Chọn tệp WAV tối đa 2 MB và dài từ 0,3 đến 12 giây.");
      return;
    }
    stopPlayback(); setError(""); setMessage("Tệp đã sẵn sàng để chấm.");
    setClip(file);
  }

  async function score(audioToScore = clip) {
    if (!sentence || !audioToScore || busy || scoreRequest.current) return;
    stopPlayback();
    setError(""); setMessage(""); setPhase("scoring");
    const controller = new AbortController();
    scoreRequest.current = controller;
    try {
      const body = new FormData();
      body.append("text", sentence.text);
      if (sentence.context) {
        body.append("sentenceText", sentence.context.sentenceText);
        body.append("startWordIndex", String(sentence.context.startWordIndex));
      }
      body.append("file", audioToScore, "recording.wav");
      const response = await fetch("/api/speaking/free/score", { method: "POST", body, signal: controller.signal });
      const data = await response.json().catch(() => null);
      if (!response.ok || !data) {
        const diagnostic = recordingIssueAdvice(data?.recordingIssue);
        throw new Error(response.status === 401 ? "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại." :
          diagnostic || data?.title || "Chưa chấm được bản ghi. Hãy thử lại.");
      }
      notifyLearningActivity();
      const next = { assessment: data as SpeakingAssessment, recording: audioToScore };
      const saved = await onScore(sentence, next);
      if (!controller.signal.aborted) {
        setSentence(saved); setResult(saved.result ?? next); setSelectedAttempt(practiceAttempts(saved)[0]?.id); setShowingResult(true); setClip(null);
      }
    } catch (error) {
      if (!controller.signal.aborted) setError(error instanceof Error ? error.message : "Chưa gửi được bản ghi. Hãy thử lại.");
    } finally {
      scoreRequest.current = null;
      if (!controller.signal.aborted) setPhase("idle");
    }
  }

  async function playWord(word: SpeakingWord) {
    if (!result || !audio.current) return;
    const range = wordAudioRange(word, result.assessment.durationSeconds);
    if (!range) return;
    const player = audio.current;
    stopPlayback();
    try {
      player.currentTime = range.start;
      endOfWord.current = range.end;
      await player.play();
    } catch {
      endOfWord.current = null;
      setError("Chưa phát được đoạn ghi âm này.");
    }
  }

  function retry() {
    stopPlayback(); setError(""); setMessage(""); setElapsed(0); setShowingResult(false);
  }

  function selectAttempt(id: string) {
    const attempt = attempts.find(item => item.id === id);
    if (!attempt || busy) return;
    stopPlayback(); setResult(attempt); setSelectedAttempt(id); setShowingResult(true); setError(""); setMessage("");
  }

  async function reviewStep(plan: SpeakingReviewPlan, index: number) {
    if (busy || !plan.steps[index]) return;
    stopPlayback(); setPhase("creating"); setError(""); setMessage("");
    try {
      const next = await onCreate(plan.steps[index].text, plan.steps[index].context);
      if (!mounted.current) return;
      setReview(plan); setReviewIndex(index); setSentence(next); setResult(next.result);
      setSelectedAttempt(practiceAttempts(next)[0]?.id); setShowingResult(false); setClip(null); setElapsed(0);
    } catch {
      if (mounted.current) setError("Chưa mở được phần luyện này. Hãy thử lại.");
    } finally { if (mounted.current) setPhase("idle"); }
  }

  function practiceWord(word: SpeakingWord) {
    if (!sentence) return;
    const plan = speakingReviewPlan(sentence.context?.sentenceText ?? sentence.text, word.index + (sentence.context?.startWordIndex ?? 0));
    if (plan) void reviewStep(plan, 0);
  }

  return <dialog ref={modal} className={`${styles.dialog} ${styles.noteDialog}${sentence ? ` ${styles.readingDialog}` : ""}${resultVisible ? ` ${styles.resultDialog}` : ""}`}
    aria-labelledby={sentence ? `${stageId} ${titleId}` : titleId} onClose={onClose}>
    <div className={styles.dialogInner}>
      <>
        <svg className={styles.noteFrame} viewBox="0 0 900 540" preserveAspectRatio="none" aria-hidden="true">
          <defs><linearGradient id={`${titleId}-paper`} x1="0" y1="0" x2="1" y2="1">
            <stop stopColor="#f8fbff" /><stop offset="1" stopColor="#edf4ff" />
          </linearGradient></defs>
          <path d="M36 6H864L894 36V462L822 534H36L6 504V36Z" fill={`url(#${titleId}-paper)`} stroke="#bddcff" strokeWidth="9" vectorEffect="non-scaling-stroke" />
          <path d="M36 6H864L894 36V462L822 534H36L6 504V36Z" fill="none" stroke="#317bff" strokeWidth="2.5" vectorEffect="non-scaling-stroke" />
          <path d="M822 534L834 478L894 462" fill="#c9e0ff" stroke="#639dff" strokeWidth="2" vectorEffect="non-scaling-stroke" />
        </svg>
        <svg className={styles.noteClip} viewBox="0 0 100 92" aria-hidden="true">
          <defs><linearGradient id={`${titleId}-clip`} x1="0" y1="0" x2="0" y2="1">
            <stop stopColor="#8bceff" /><stop offset="1" stopColor="#0763ef" />
          </linearGradient></defs>
          <path d="M13 39H87L92 79H7Z" fill={`url(#${titleId}-clip)`} stroke="#cce8ff" strokeWidth="3" />
          <path d="M17 80H83M28 78L42 28C29 7 65 2 64 20L52 80" fill="none" stroke="#d6ecff" strokeWidth="4" strokeLinecap="round" />
          <path d="M30 78L44 29C32 8 63 5 62 20L50 79" fill="none" stroke="#79a8d7" strokeWidth="1.5" />
        </svg>
        <span className={styles.noteTape} aria-hidden="true" />
        {!sentence && <Image className={styles.noteMascot} src="/illustrations/speaking-dialog-cat.webp"
          width={660} height={440} alt="" aria-hidden="true" draggable={false} />}
        <svg className={styles.notePlane} viewBox="0 0 170 96" aria-hidden="true">
          <path d="M6 68C26 88 72 86 83 65S62 37 55 53C46 74 104 88 139 40" fill="none" stroke="#4b91ff" strokeWidth="2" strokeDasharray="5 6" />
          <path d="M110 24L162 10L144 52L133 35L110 24Z" fill="#fff" stroke="#247cff" strokeWidth="2.5" strokeLinejoin="round" />
          <path d="M133 35L162 10L126 29M133 35L130 46L140 43" fill="none" stroke="#66a5ff" strokeWidth="2" strokeLinejoin="round" />
        </svg>
      </>
      <div className={styles.dialogHeader}>
        {sentence && <Image className={styles.readingMascot} src="/illustrations/speaking-reading-cat.webp"
          width={660} height={440} alt="" aria-hidden="true" draggable={false} />}
        <div>
          {sentence && <div className={styles.readingEyebrow}>
            <button type="button" aria-label="Nghe câu mẫu" title="Nghe câu mẫu" disabled={busy}
              onClick={() => { stopPlayback(); setError(""); playSample(sentence.text, setError); }}><Icon name="volume" /></button>
            <span id={stageId}>{resultVisible ? "Kết quả phát âm" : review ? review.steps[reviewIndex].label : "Đọc cả câu"}</span>
          </div>}
          <h2 id={titleId} ref={heading} tabIndex={-1} lang={sentence ? "en" : undefined}>
            {!sentence ? <>Tạo câu <span className={styles.titleHighlight}>luyện nói</span></> : <span className={styles.readSentence}>{sentence.text}</span>}
          </h2>
        </div>
        <button type="button" className={styles.close} aria-label="Đóng" onClick={() => modal.current?.close()}><Icon name="close" /></button>
      </div>
      {sentence?.context && !review && <p className={styles.contextNote}>Trích từ câu: <span lang="en">{sentence.context.sentenceText}</span></p>}
      {review && <section className={styles.reviewPlan} aria-label="Luyện từ đến câu">
        <strong>Luyện tập từ “{review.word}”</strong>
        <p lang="en">Câu gốc: {review.sentenceText}</p>
        <nav aria-label="Các bước luyện phát âm">{review.steps.map((step, i) => <button key={step.kind} type="button" disabled={busy}
          aria-current={reviewIndex === i ? "step" : undefined} onClick={() => void reviewStep(review, i)}>{i + 1}. {step.label}</button>)}</nav>
        <small>Mỗi phần được chấm riêng. Chọn bước tiếp theo khi bạn sẵn sàng; câu dài vẫn giới hạn 12 giây mỗi bản thu.</small>
      </section>}
      {!sentence ? <form className={styles.editor} onSubmit={event => void createSentence(event)}>
        <label htmlFor={textId}><Icon name="writing" /> Câu tiếng Anh bạn muốn luyện</label>
        <div className={styles.sentenceInput}>
          <textarea id={textId} lang="en" autoFocus required rows={3} maxLength={300} placeholder="I read a book yesterday."
            value={text} aria-describedby={hintId} disabled={busy} onChange={event => { setText(event.target.value); setError(""); }} />
          <span className={styles.inputStripes} aria-hidden="true" />
        </div>
        <p id={hintId} className={styles.editorHint}>
          <span className={styles.inputHelp}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
              <rect x="2" y="5" width="20" height="14" rx="2" /><path d="M6 9h1m4 0h1m4 0h1M6 12h1m4 0h1m4 0h1M7 16h10" strokeLinecap="round" />
            </svg>
            Tối đa 35 từ và 300 ký tự. Viết số thành chữ.
          </span>
          <span className={styles.characterCount}>{text.length}/300</span>
        </p>
        <button type="submit" className={styles.practiceButton} disabled={busy} aria-busy={busy}>
          <Image className={styles.practiceMascot} src="/illustrations/speaking-button-cat.webp"
            width={420} height={420} alt="" aria-hidden="true" draggable={false} />
          <span>{busy ? "Đang tạo câu…" : "Luyện nói"}</span>
        </button>
      </form> : <>
        {resultVisible && result ? <div className={styles.resultContent}>
          {attempts.length > 0 && <section className={styles.attemptHistory} aria-label="Lịch sử chấm câu này">
            <label>Lần chấm đang xem<select aria-label="Chọn lần chấm" value={selectedAttempt ?? attempts[0].id} disabled={busy}
              onChange={event => selectAttempt(event.target.value)}>{attempts.map((attempt, i) => <option key={attempt.id} value={attempt.id}>
                {i === 0 ? "Mới nhất · " : ""}{new Date(attempt.createdAt).toLocaleString("vi-VN")} · {feedbackMode(attempt.assessment) === "record_again" ? "Cần ghi âm lại" : `${attempt.assessment.overallScore.toFixed(1)}/100`}
              </option>)}</select></label>
            {comparison && <p role="status">{comparison.delta === null ? comparison.reason : <>
              So với lần chấm ngay trước: {comparison.previous.assessment.overallScore.toFixed(1)} → {result.assessment.overallScore.toFixed(1)} /100
              <strong> ({comparison.delta > 0 ? "+" : ""}{comparison.delta.toFixed(1)} điểm)</strong>. Chênh lệch chỉ mang tính tham khảo.
            </>}</p>}
            <small>Giữ tối đa 10 lần chấm cùng bản ghi trên trình duyệt này.</small>
          </section>}
          <div className={styles.resultSummary} aria-label="Tóm tắt kết quả phát âm">
            <div><small>Điểm phát âm</small><strong>{feedbackMode(result.assessment) === "record_again" ? "Cần ghi lại" :
              <>{result.assessment.overallScore.toLocaleString("vi-VN", { maximumFractionDigits: 1 })}<small>/100</small></>}</strong></div>
            <div><small>Độ phủ âm đã chấm</small><strong>{Math.round(result.assessment.coverage * 100)}%</strong></div>
            <div><small>Thời lượng</small><strong>{result.assessment.durationSeconds.toLocaleString("vi-VN", { maximumFractionDigits: 1 })}<small> giây</small></strong></div>
          </div>
          {feedbackMode(result.assessment) !== "record_again" && <p className={styles.scoreScope}>
            {scoreExplanation(result.assessment)} {advice && <strong>{advice.text}</strong>}
          </p>}
          <p className={styles.modelFeedback}>{result.assessment.feedback}</p>
          <section className={styles.playbackCard} aria-label="Bản ghi của bạn">
            <h3><Icon name="headphones" /> Nghe lại bản ghi</h3>
            <audio ref={audio} controls preload="metadata" aria-label="Nghe lại bản ghi đã chấm" onPlay={() => window.speechSynthesis?.cancel()}
            onTimeUpdate={event => {
              if (endOfWord.current !== null && event.currentTarget.currentTime >= endOfWord.current) {
                event.currentTarget.pause(); endOfWord.current = null;
              }
            }} onEnded={() => { endOfWord.current = null; }} />
            {feedbackMode(result.assessment) === "record_again" && <button type="button" className={styles.secondary} disabled={busy}
              aria-busy={phase === "scoring"} onClick={() => void score(result.recording)}>
              <Icon name="replay" /> {phase === "scoring" ? "Đang chấm lại…" : "Chấm lại bản ghi"}
            </button>}
          </section>
          <div className={styles.feedbackWrap}>
            <PronunciationFeedback key={selectedAttempt} attempt={{ attemptId: titleId, assessment: result.assessment, referenceText: sentence.text }}
              disabled={busy} canRetry rate={.85} onBeforePlay={stopPlayback} onListenRecording={word => void playWord(word)} onRetry={retry}
              onPracticeWord={review ? undefined : practiceWord} />
          </div>
          {review && reviewIndex + 1 < review.steps.length && <button type="button" className={styles.primary} disabled={busy}
            onClick={() => void reviewStep(review, reviewIndex + 1)}>Tiếp: {review.steps[reviewIndex + 1].label} →</button>}
        </div> : <div className={styles.recorder} data-recording={phase === "recording"}>
          <svg className={styles.recordingFrame} viewBox="0 0 1000 600" preserveAspectRatio="none" aria-hidden="true">
            <path d="M18 3H982L997 18V582L982 597H18L3 582V18Z" fill="#f9fcff" stroke="#7aa9f7" strokeWidth="2" vectorEffect="non-scaling-stroke" />
          </svg>
          <div className={styles.recorderHeader}><span><Icon name="mic" /> Thu âm</span><span>{Math.floor(elapsed)} / {maxSeconds} giây</span></div>
          <div className={styles.waveform} aria-hidden="true">
            {[.25, .44, .65, .36, .75, .95, .61, 1, .68, .89, .58, .76, .47, .36, .61, .29, .22].map((bar, index) =>
              <i key={index} style={{ height: `${6 + bar * (phase === "recording" ? 28 + 42 * level : 32)}px` }} />)}
          </div>
          <div className={styles.micControls}>
            <Icon name="wave" className={styles.micWave} />
            <button type="button" className={styles.recordButton} data-recording={phase === "recording"} disabled={busy && phase !== "recording"}
              aria-label={phase === "recording" ? "Dừng ghi âm" : "Bắt đầu ghi âm"} aria-describedby={hintId}
              onClick={() => phase === "recording" ? void finish() : void start()}><Icon name={phase === "recording" ? "pause" : "mic"} /></button>
            <Icon name="wave" className={styles.micWave} />
          </div>
          <p id={hintId} className={styles.recorderHint} role="status">{phase === "starting" ? "Đang mở microphone…" : phase === "recording" ? "Đang ghi âm. Bấm dừng khi đọc xong." :
            phase === "encoding" ? "Đang xử lý bản ghi…" : phase === "scoring" ? "AI đang chấm điểm phát âm…" : "Nhấn mic và đọc trọn câu."}</p>
          {clip && <audio ref={audio} controls preload="metadata" aria-label="Nghe thử bản ghi" onPlay={() => window.speechSynthesis?.cancel()} />}
          <div className={styles.recorderActions}>
            <label className={styles.upload}><span><Icon name="upload" /> Chọn file WAV</span><input type="file" accept=".wav,audio/wav" disabled={busy} onChange={event => {
              upload(event.target.files?.[0]); event.currentTarget.value = "";
            }} /></label>
            <button type="button" className={`${styles.primary} ${styles.scoreButton}`} disabled={busy || !clip} aria-busy={phase === "scoring"} onClick={() => void score()}>
              {phase === "scoring" ? "Đang chấm điểm…" : "Chấm bằng AI"}
            </button>
          </div>
          <Image className={styles.recorderBooks} src="/illustrations/speaking-reading-books.webp"
            width={300} height={300} alt="" aria-hidden="true" draggable={false} />
        </div>}
      </>}
      {message && <p className={styles.dialogMessage} role="status">{message}</p>}
      {storageNotice && <p className={styles.dialogMessage} role="status">{storageNotice}</p>}
      {error && <p className={styles.dialogError} role="alert">{error}</p>}
    </div>
  </dialog>;
}
