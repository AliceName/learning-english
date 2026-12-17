"use client";

import { useState } from "react";
import Icon from "@/components/site-icon";
import FreeSpeakingDialog, { playSample } from "@/components/speaking/free-speaking-dialog";
import type { PracticeResult, PracticeSentence } from "@/lib/free-speaking-history";
import { phoneGuidance } from "@/lib/pronunciation-feedback";
import { addSoundProgress, findSound, readSoundProgress, soundProgressKey, soundScore,
  type SoundScore } from "@/lib/pronunciation-sounds";
import { SoundBanner, SoundTabs } from "./sound-ui";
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

  const groups = [
    { label: "Từ", icon: <Icon name="headphones" />, items: sound.words },
    { label: "Cụm từ", icon: <Icon name="cards" />, items: sound.phrases },
    { label: "Câu", icon: <svg viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" strokeLinecap="round" fill="none" aria-hidden="true">
      <path d="M3 20.5 4.5 16A9 8.5 0 1 1 8 19.1L3 20.5Z M8 11.5h.1m3.9 0h.1m3.9 0h.1" />
    </svg>, items: sound.sentences },
  ];
  function listen(text: string) {
    setError("");
    playSample(text, setError);
  }

  return <main id="main-content" className={styles.page} tabIndex={-1}>
    <SoundBanner sound={sound}>
      <div className={styles.keyword}>
        <button type="button" className={styles.play} onClick={() => listen(sound.keyword)} aria-label={`Nghe từ ${sound.keyword}`}>
          <Icon name="play" fill="currentColor" />
        </button>
        <strong lang="en">{sound.keyword}</strong>
        <span lang="en">{sound.keywordIpa}</span>
        <span className={styles.meaning}>{sound.keywordVi}</span>
      </div>
    </SoundBanner>
    {error && <p className={styles.error} role="alert">{error}</p>}

    <div className={styles.guides}>
      <section className={styles.panel} aria-labelledby="pairs-heading">
        <h2 id="pairs-heading"><Icon name="book" />Cặp dễ nhầm</h2>
        <ul className={styles.pairs}>{sound.pairs.map(([a, b]) => <li key={a + b}>
          <button type="button" aria-label={`Nghe ${a}`} onClick={() => listen(a)}><span lang="en">{a}</span></button>
          <svg viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" fill="none" aria-hidden="true">
            <path d="M3 12h18m-5-5 5 5-5 5M8 7l-5 5 5 5" />
          </svg>
          <button type="button" aria-label={`Nghe ${b}`} onClick={() => listen(b)}><span lang="en">{b}</span></button>
        </li>)}</ul>
      </section>
      <section className={styles.panel} aria-labelledby="guide-heading">
        <h2 id="guide-heading"><Icon name="bulb" />Cách đọc</h2>
        <p className={styles.guidance}>{phoneGuidance(sound.cmu)}</p>
        <div className={styles.mistake}><span aria-hidden="true">i</span>
          <p><strong>Người Việt hay nhầm</strong> · {sound.mistake}</p>
        </div>
      </section>
    </div>

    <section className={styles.panel} aria-labelledby="practice-heading">
      <div className={styles.sectionHeading}>
        <Icon name="headphones" />
        <div>
          <h2 id="practice-heading">Luyện và chấm</h2>
          <p>Bấm “Luyện” để ghi âm. Điểm bên dưới chỉ tính riêng âm /{sound.ipa}/{sound.kind === "final" ? " ở cuối từ" : ""} trong bản ghi.</p>
        </div>
      </div>
      <SoundTabs label="Dạng bài luyện" practice tabs={groups.map(({ label, icon, items }) => ({
        label, icon,
        panel: <ul className={styles.items}>{items.map(text => {
          const result = scores[text];
          return <li key={text}>
            <div className={styles.exercise}>
              <span lang="en">{text}</span>
              {result && <span className={styles.score} data-tone={result.tone}>{result.score?.toFixed(2) ?? "—"} · {toneText[result.tone]}</span>}
            </div>
            <button type="button" className={styles.secondary} onClick={() => listen(text)} aria-label={`Nghe: ${text}`}><Icon name="volume" /></button>
            <button type="button" className={styles.primary} onClick={() => practise(text)} aria-label={`Luyện: ${text}`}><Icon name="mic" />Luyện</button>
          </li>;
        })}</ul>,
      }))} />
    </section>
    {dialog && <FreeSpeakingDialog initialSentence={dialog} onCreate={text => ({ ...dialog, text })} onScore={score} onClose={() => setDialog(null)} />}
  </main>;
}
