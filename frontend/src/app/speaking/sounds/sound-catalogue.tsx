"use client";

import Link from "next/link";
import { useState, useSyncExternalStore, type ReactNode } from "react";
import Icon from "@/components/site-icon";
import { playSample } from "@/components/speaking/free-speaking-dialog";
import { pronunciationSounds, readSoundProgress, soundKindLabels, soundLevelLabels, type SoundKind } from "@/lib/pronunciation-sounds";
import { SoundBanner, SoundTabs } from "./sound-ui";
import styles from "./sounds.module.css";

const groups: { kind: SoundKind; icon: ReactNode; description: string }[] = [
  { kind: "vowel", icon: <Icon name="wave" />, description: "Tập giữ nguyên vị trí môi và lưỡi khi phát âm." },
  { kind: "diphthong", icon: <Icon name="wave" className={styles.doubleWave} />, description: "Luyện chuyển từ nguyên âm này sang nguyên âm khác trong cùng một âm tiết." },
  { kind: "consonant", icon: <Icon name="wave" />, description: "Chú ý vị trí môi, răng và lưỡi khi tạo âm." },
  { kind: "final", icon: <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round" aria-hidden="true">
    <path d="M5 21V3h15l-4 5 4 5H5" />
  </svg>, description: "Luyện đọc rõ âm cuối để phân biệt các từ gần giống nhau." },
];
const noProgress = "{}";

export default function SoundCatalogue({ account }: { account: string }) {
  const [error, setError] = useState("");
  // Progress lives in this browser; the server renders without it.
  const raw = useSyncExternalStore(() => () => {}, () => JSON.stringify(readSoundProgress(account)), () => noProgress);
  const progress = JSON.parse(raw) as ReturnType<typeof readSoundProgress>;
  const practised = pronunciationSounds.filter(sound => progress[sound.slug]).length;
  const total = pronunciationSounds.length;
  const percent = total ? Math.round(practised / total * 100) : 0;

  return <main id="main-content" className={styles.page} tabIndex={-1}>
    <SoundBanner>
      <div className={styles.progress}>
        <p><strong>{practised}/{total}</strong> âm đã luyện</p>
        <progress aria-label="Tiến độ luyện phát âm" value={practised} max={total} />
        <strong>{percent}%</strong>
      </div>
    </SoundBanner>
    {error && <p className={styles.error} role="alert">{error}</p>}
    <SoundTabs label="Nhóm âm" tabs={groups.map(({ kind, icon, description }) => ({
      label: soundKindLabels[kind], icon,
      panel: <section className={styles.panel} aria-labelledby={`kind-${kind}`}>
        <div className={styles.sectionHeading}>
          <span className={styles.headset}><Icon name="headphones" /></span>
          <div><h2 id={`kind-${kind}`}>{soundKindLabels[kind]}</h2><p>{description}</p></div>
        </div>
        <ul className={styles.grid}>
          {pronunciationSounds.filter(sound => sound.kind === kind).map(sound => {
            const best = progress[sound.slug]?.best;
            return <li key={sound.slug} className={styles.card}>
              <Link href={`/speaking/sounds/${sound.slug}`} className={styles.cardLink}>
                <span className={styles.ipa} data-long={sound.ipa.length > 4}>/{sound.ipa}/</span>
                <span lang="en">{sound.keyword}</span>
                <span className={styles.level} data-level={sound.level}>{soundLevelLabels[sound.level]}</span>
                {typeof best === "number" && <small>Tốt nhất {best.toFixed(2)}</small>}
              </Link>
              <button type="button" className={styles.play} aria-label={`Nghe từ ${sound.keyword}`}
                onClick={() => { setError(""); playSample(sound.keyword, setError); }}>
                <Icon name="play" fill="currentColor" />
              </button>
            </li>;
          })}
        </ul>
      </section>,
    }))} />
  </main>;
}
