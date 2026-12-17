import Image from "next/image";
import Link from "next/link";
import { useId, useState, type ReactNode } from "react";
import Icon from "@/components/site-icon";
import { soundKindLabels, soundLevelLabels, type PronunciationSound } from "@/lib/pronunciation-sounds";
import styles from "./sounds.module.css";

export function SoundBanner({ sound, children }: { sound?: PronunciationSound; children: ReactNode }) {
  const current = sound ? `Âm /${sound.ipa}/` : "Phát âm theo âm";
  return <header className={styles.banner} data-detail={!!sound}>
    <svg className={styles.waves} viewBox="0 0 880 190" preserveAspectRatio="none" aria-hidden="true">
      <path fill="#ffffff" opacity=".34" d="M0 174Q105 133 199 152C410 194 384 16 507 51S665 78 716 44Q798 0 880 48V190H0Z" />
      <path fill="#acd1ff" opacity=".34" d="M0 190C180 190 215 93 325 132S434 188 587 136S740 85 880 121V190Z" />
      <path fill="#85baff" opacity=".23" d="M115 190C260 190 343 102 431 137S546 186 673 151S777 104 880 121V190Z" />
    </svg>
    <nav className={styles.breadcrumb} aria-label="Đường dẫn trang">
      <Link href="/speaking">Luyện nói</Link><Icon name="chevron" />
      {sound && <><Link href="/speaking/sounds">Phát âm theo âm</Link><Icon name="chevron" /></>}
      <span aria-current="page">{current}</span>
    </nav>
    <div className={styles.intro}>
      <span className={styles.heroIcon} aria-hidden="true" data-long={!!sound && sound.ipa.length > 4}>
        {sound ? `/${sound.ipa}/` : <Icon name="wave" />}
      </span>
      <h1>{current}</h1>
      <p>{sound ? `${soundKindLabels[sound.kind]} · ${soundLevelLabels[sound.level]} với người Việt`
        : <>Luyện từng âm tiếng Anh giọng Mỹ qua từ, cụm từ và câu.<span className={styles.description}>Nghe mẫu, đọc theo và xem kết quả cho từng âm.</span></>}</p>
      <Image className={styles.art} src={sound ? "/illustrations/sounds-graduation.webp" : "/illustrations/sounds-headphones.webp"}
        width={960} height={480} alt="" loading="eager" unoptimized />
      {children}
    </div>
  </header>;
}

type SoundTab = { label: string; icon: ReactNode; panel: ReactNode };

export function SoundTabs({ label, tabs, practice = false }: { label: string; tabs: SoundTab[]; practice?: boolean }) {
  const id = useId();
  const [active, setActive] = useState(0);
  return <>
    <div role="tablist" aria-label={label} className={styles.tabs} data-practice={practice}>
      {tabs.map(({ label, icon }, index) => <button type="button" key={label} role="tab"
        id={`${id}-tab-${index}`} aria-controls={`${id}-panel-${index}`} tabIndex={active === index ? 0 : -1}
        aria-selected={active === index} onClick={() => setActive(index)}
        onKeyDown={event => {
          const delta = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
          if (!delta && event.key !== "Home" && event.key !== "End") return;
          event.preventDefault();
          const next = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 : (index + delta + tabs.length) % tabs.length;
          setActive(next);
          document.getElementById(`${id}-tab-${next}`)?.focus();
        }}>
        {icon}<span>{label}</span>
      </button>)}
    </div>
    {tabs.map(({ label, panel }, index) => <div role="tabpanel" key={label} id={`${id}-panel-${index}`}
      aria-labelledby={`${id}-tab-${index}`} hidden={active !== index}>{panel}</div>)}
  </>;
}
