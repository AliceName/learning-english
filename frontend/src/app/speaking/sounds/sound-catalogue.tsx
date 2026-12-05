"use client";

import Link from "next/link";
import { useSyncExternalStore } from "react";
import Icon from "@/components/site-icon";
import { pronunciationSounds, readSoundProgress, soundKindLabels, soundLevelLabels, type SoundKind } from "@/lib/pronunciation-sounds";
import styles from "./sounds.module.css";

const kinds: SoundKind[] = ["vowel", "diphthong", "consonant", "final"];
const noProgress = "{}";

/** Sounds grouped by kind, each with its difficulty for Vietnamese learners and the learner's best score so far. */
export default function SoundCatalogue({ account }: { account: string }) {
  // Progress lives in this browser; the server renders without it.
  const raw = useSyncExternalStore(() => () => {}, () => JSON.stringify(readSoundProgress(account)), () => noProgress);
  const progress = JSON.parse(raw) as ReturnType<typeof readSoundProgress>;
  const practised = pronunciationSounds.filter(sound => progress[sound.slug]).length;

  return <main id="main-content" className={styles.page} tabIndex={-1}>
    <header className={styles.heading}>
      <nav className={styles.breadcrumb} aria-label="Đường dẫn trang"><Link href="/speaking">Luyện nói</Link><Icon name="chevron" /><span aria-current="page">Phát âm theo âm</span></nav>
      <h1>Phát âm theo từng âm</h1>
      <p>{pronunciationSounds.length} âm tiếng Anh giọng Mỹ, xếp theo độ khó với người Việt. Mỗi âm có cặp từ dễ nhầm, cách đặt miệng, lỗi người Việt hay mắc và bài luyện được chấm.</p>
      <p className={styles.count}><strong>{practised}/{pronunciationSounds.length}</strong> âm đã luyện</p>
    </header>
    {kinds.map(kind => <section key={kind} className={styles.panel} aria-labelledby={`kind-${kind}`}>
      <h2 id={`kind-${kind}`}>{soundKindLabels[kind]}</h2>
      <ul className={styles.grid}>
        {pronunciationSounds.filter(sound => sound.kind === kind).map(sound => {
          const best = progress[sound.slug]?.best;
          return <li key={sound.slug}>
            <Link href={`/speaking/sounds/${sound.slug}`} className={styles.card} data-level={sound.level}>
              <span className={styles.ipa}>/{sound.ipa}/</span>
              <span lang="en">{sound.keyword}</span>
              <small>{soundLevelLabels[sound.level]}{best ? ` · tốt nhất ${best.toFixed(2)}` : ""}</small>
            </Link>
          </li>;
        })}
      </ul>
    </section>)}
  </main>;
}
