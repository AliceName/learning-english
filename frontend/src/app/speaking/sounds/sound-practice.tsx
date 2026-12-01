"use client";

import Link from "next/link";
import { useState } from "react";
import Icon from "@/components/site-icon";
import FreeSpeakingDialog, { playSample } from "@/components/speaking/free-speaking-dialog";
import type { PracticeResult, PracticeSentence } from "@/lib/free-speaking-history";
import { phoneGuidance } from "@/lib/pronunciation-feedback";
import { addSoundProgress, findSound, readSoundProgress, soundKindLabels, soundLevelLabels, soundProgressKey, soundScore,
  type SoundScore } from "@/lib/pronunciation-sounds";
import styles from "./sounds.module.css";

const toneText: Record<SoundScore["tone"], string> = {
  good: "Tốt", listen: "Nghe lại mẫu", practice: "Cần luyện thêm", unassessed: "Chưa chấm được âm này",
};

/** One sound: what it is, the pairs Vietnamese learners confuse, and scored practice that reports this sound alone. */
export default function SoundPractice({ slug, account }: { slug: string; account: string }) {
  const sound = findSound(slug)!;
  const [dialog, setDialog] = useState<PracticeSentence | null>(null);
  const [scores, setScores] = useState<Record<string, SoundScore>>({});
  const [error, setError] = useState("");

  const practise = (text: string) => setDialog({ account, id: `sound-${slug}-${text}`, text, updatedAt: Date.now(), saved: false });
  async function score(sentence: PracticeSentence, result: PracticeResult): Promise<PracticeSentence> {
    const interpretation = result.assessment.interpretation;
    const value = soundScore(result.assessment, sound, interpretation?.practiceThreshold, interpretation?.reviewThreshold);
    setScores(current => ({ ...current, [sentence.text]: value }));
    try {
      const next = addSoundProgress(readSoundProgress(account), slug, value.score);
      window.localStorage.setItem(soundProgressKey(account), JSON.stringify(next));
    } catch { /* progress is optional */ }
    return { ...sentence, result };
  }

  const groups: [string, string[]][] = [["Từ", sound.words], ["Cụm từ", sound.phrases], ["Câu", sound.sentences]];
  return <main id="main-content" className={styles.page} tabIndex={-1}>
    <header className={styles.heading}>
      <nav className={styles.breadcrumb} aria-label="Đường dẫn trang"><Link href="/speaking">Luyện nói</Link><Icon name="chevron" />
        <Link href="/speaking/sounds">Phát âm theo âm</Link><Icon name="chevron" /><span aria-current="page">/{sound.ipa}/</span></nav>
      <div className={styles.soundTitle}>
        <span className={styles.bigIpa}>/{sound.ipa}/</span>
        <div><h1>Âm /{sound.ipa}/</h1>
          <p>{soundKindLabels[sound.kind]} · {soundLevelLabels[sound.level]} với người Việt</p></div>
      </div>
      <div className={styles.keyword}>
        <button type="button" className={styles.secondary} onClick={() => playSample(sound.keyword, setError)} aria-label={`Nghe từ ${sound.keyword}`}><Icon name="volume" /></button>
        <span lang="en"><strong>{sound.keyword}</strong> {sound.keywordIpa}</span><span>{sound.keywordVi}</span>
      </div>
      {error && <p className={styles.error} role="alert">{error}</p>}
    </header>

    <section className={styles.panel} aria-labelledby="pairs-heading">
      <h2 id="pairs-heading">Cặp dễ nhầm</h2>
      <ul className={styles.pairs}>{sound.pairs.map(([a, b]) => <li key={a + b} lang="en">
        <button type="button" onClick={() => playSample(a, setError)}>{a}</button><span aria-hidden="true">≠</span>
        <button type="button" onClick={() => playSample(b, setError)}>{b}</button></li>)}</ul>
      <h2>Cách đọc</h2>
      <p>{phoneGuidance(sound.cmu)}</p>
      <p className={styles.mistake}><strong>Người Việt hay nhầm:</strong> {sound.mistake}</p>
    </section>

    <section className={styles.panel} aria-labelledby="practice-heading">
      <h2 id="practice-heading">Luyện và chấm</h2>
      <p className={styles.note}>Bấm “Luyện” để ghi âm. Điểm bên dưới chỉ tính riêng âm /{sound.ipa}/{sound.kind === "final" ? " ở cuối từ" : ""} trong bản ghi.</p>
      {groups.map(([label, items]) => <div key={label} className={styles.group}>
        <h3>{label}</h3>
        <ul className={styles.items}>{items.map(text => {
          const result = scores[text];
          return <li key={text}>
            <span lang="en">{text}</span>
            {result && <span className={styles.score} data-tone={result.tone}>{result.score?.toFixed(2) ?? "—"} · {toneText[result.tone]}</span>}
            <button type="button" className={styles.secondary} onClick={() => playSample(text, setError)} aria-label={`Nghe: ${text}`}><Icon name="volume" /></button>
            <button type="button" className={styles.primary} onClick={() => practise(text)}><Icon name="mic" />Luyện</button>
          </li>;
        })}</ul>
      </div>)}
    </section>
    {dialog && <FreeSpeakingDialog initialSentence={dialog} onCreate={text => ({ ...dialog, text })} onScore={score} onClose={() => setDialog(null)} />}
  </main>;
}
