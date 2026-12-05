"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { PcmRecorder } from "@/lib/pcm-recorder";
import { sentenceFeedback } from "@/lib/pronunciation-feedback";
import { posLabels, roleLabels, type SbItem } from "@/lib/sentence-builder";
import type { SpeakingAssessment } from "@/lib/speaking";
import { microphoneError } from "@/lib/speaking-practice";
import { pronunciationToneClasses, PronunciationLegend } from "@/components/speaking/pronunciation-feedback";
import styles from "../../sentence-builder.module.css";

/** The answer after a correct check (or when revealed): words by part of speech with IPA, then chunk roles and the note. */
export function AnswerView({ item, ipa, correct, ruleHref }: { item: SbItem; ipa: boolean; correct: boolean; ruleHref: string | null }) {
  return <div className={styles.answer} data-correct={correct || undefined} role="status">
    <p className={styles.answerTitle}>{correct ? "Chính xác!" : "Đáp án"}</p>
    <ul className={styles.tokens} lang="en" aria-label="Các từ trong đáp án">
      {item.tokens.map((token, index) => <li key={index} data-pos={token.pos}>
        {ipa && <small className={styles.ipa}>{token.ipa ? `/${token.ipa}/` : " "}</small>}
        <span className={styles.word}>{token.text}</span>
        <small className={styles.posLabel}>{posLabels[token.pos] ?? token.pos}</small>
      </li>)}
    </ul>
    {item.tier !== "sentence" && <p lang="vi">{item.prompt}</p>}
    {item.tier === "sentence" && <>
      <ul className={styles.chunks} aria-label="Các cụm trong câu">
        {item.chunks.map((chunk, index) => <li key={index} data-role={chunk.role}>
          <span className={styles.role}>{roleLabels[chunk.role] ?? chunk.role}</span>
          <strong lang="en">{chunk.text}</strong><span lang="vi">{chunk.vi}</span>
        </li>)}
      </ul>
      <p lang="vi" className={styles.translation}>{item.prompt}</p>
      {item.note && <p className={styles.note}>{item.note}{ruleHref && <> <Link href={ruleHref} target="_blank">Xem lại quy tắc</Link></>}</p>}
    </>}
  </div>;
}

/** "Nghe rồi nói": record the item, score it with the Speaking model (per sound), then move on. */
export function SpeakPanel({ item, ipa, last, onPlay, onNext }: { item: SbItem; ipa: boolean; last: boolean; onPlay: () => void; onNext: () => void }) {
  const [phase, setPhase] = useState<"idle" | "recording" | "scoring">("idle");
  const [assessment, setAssessment] = useState<SpeakingAssessment | null>(null);
  const [error, setError] = useState("");
  const [seconds, setSeconds] = useState(0);
  const recorder = useRef<PcmRecorder | null>(null);
  const request = useRef<AbortController | null>(null);

  useEffect(() => () => { recorder.current?.dispose(); request.current?.abort(); }, []);

  async function score(blob: Blob) {
    setPhase("scoring");
    const controller = new AbortController();
    request.current = controller;
    try {
      const body = new FormData();
      body.append("text", item.answer);
      body.append("file", blob, "recording.wav");
      const response = await fetch("/api/speaking/free/score", { method: "POST", body, signal: controller.signal });
      const data: unknown = await response.json().catch(() => null);
      if (!response.ok || !data) throw new Error((data as { title?: string } | null)?.title ?? "Chưa chấm được bản ghi. Hãy thử lại.");
      if (!controller.signal.aborted) setAssessment(data as SpeakingAssessment);
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "Chưa chấm được bản ghi.");
    } finally { if (!controller.signal.aborted) setPhase("idle"); }
  }

  async function finish() {
    const active = recorder.current;
    if (!active) return;
    recorder.current = null;
    try { await score(await active.finish()); } catch { setError("Chưa tạo được bản ghi. Hãy thử lại."); setPhase("idle"); }
  }

  async function record() {
    if (phase !== "idle") return;
    setError(""); setAssessment(null); setSeconds(0);
    try {
      recorder.current = await PcmRecorder.start(12, value => setSeconds(value), () => { void finish(); }, { stopOnSilence: true });
      setPhase("recording");
    } catch (failure) { setError(microphoneError(failure)); }
  }

  return <div className={styles.item}>
    <p className={styles.prompt}>Nghe rồi nói lại{assessment ? "" : " cả câu"}</p>
    {assessment ? <>
      <p className={styles.spoken} lang="en">{sentenceFeedback(item.answer, assessment).map((part, index) => part.feedback
        ? <span key={index} className={pronunciationToneClasses[part.feedback.tone]} title={`${part.feedback.label}. ${part.feedback.description}`}>{part.text}</span>
        : <span key={index}>{part.text}</span>)}</p>
      <PronunciationLegend />
      <AnswerView item={item} ipa={ipa} correct={false} ruleHref={null} />
    </> : <p className={styles.muted}>Bấm Nghe, rồi bấm Ghi âm và đọc to. Ghi âm tự dừng khi bạn ngừng nói (tối đa 12 giây).</p>}
    {error && <p className={styles.error} role="alert">{error}</p>}
    <div className={styles.actions}>
      <button type="button" className={styles.secondary} onClick={onPlay}>Nghe</button>
      {phase === "recording"
        ? <button type="button" className={styles.primary} onClick={() => void finish()}>Dừng ({seconds.toFixed(0)} giây)</button>
        : <button type="button" className={styles.primary} disabled={phase === "scoring"} onClick={() => void record()}>
          {phase === "scoring" ? "Đang chấm…" : assessment ? "Ghi âm lại" : "Ghi âm"}</button>}
      <button type="button" className={styles.secondary} disabled={phase !== "idle"} onClick={onNext}>{last ? "Kết thúc" : assessment ? "Câu tiếp" : "Bỏ qua"}</button>
    </div>
  </div>;
}
