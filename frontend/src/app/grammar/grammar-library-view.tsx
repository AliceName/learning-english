"use client";

import Image from "next/image";
import Link from "next/link";
import { useState } from "react";
import Icon, { type SiteIconName } from "@/components/site-icon";
import { grammarHref } from "@/lib/grammar";
import { filterPoints, grammarFocus, LIBRARY_LEVELS, masteryCounts, masteryLabels, masteryRules, nextPoint,
  type GrammarLibrary, type GrammarMastery } from "@/lib/grammar-library";
import styles from "./grammar-library.module.css";

const order: GrammarMastery[] = ["new", "familiar", "known", "mastered"];
const masteryIcons: Record<GrammarMastery, SiteIconName> = {
  new: "book", familiar: "replay", known: "target", mastered: "shield",
};

/** Grammar points by CEFR level with the learner's mastery; each card opens the existing grammar lesson. */
export default function GrammarLibraryView({ library, focus }: { library: GrammarLibrary; focus: string | null }) {
  const [level, setLevel] = useState<string | null>(null);
  const { courseId, points } = library;
  const levels = LIBRARY_LEVELS.filter(value => points.some(point => point.level === value));
  const focused = filterPoints(points, null, focus);
  const shown = filterPoints(focused, level, null);
  const counts = masteryCounts(points);
  const next = nextPoint(focused);

  return <main id="main-content" className={styles.page} tabIndex={-1}>
    <header className={styles.heading}>
      <svg className={styles.waves} viewBox="0 0 880 190" preserveAspectRatio="none" aria-hidden="true">
        <path fill="#fff" opacity=".32" d="M0 175Q126 128 245 153C520 222 481 30 672 62Q793 92 880 29V190H0Z" />
        <path fill="#acd1ff" opacity=".36" d="M0 180C215 155 237 211 397 142S648 213 763 155Q830 122 880 145V190H0Z" />
        <path fill="#85baff" opacity=".3" d="M80 190C300 184 404 110 523 156S720 198 810 155Q855 135 880 136V190Z" />
      </svg>
      <span className={styles.heroIcon}><Icon name="book" /></span>
      <div className={styles.intro}>
        <h1>Thư viện ngữ pháp</h1>
        <p>Mỗi điểm ngữ pháp có phần giải thích tiếng Việt, lỗi người Việt hay gặp và bài luyện có chấm điểm.{" "}
          <span>Mức thành thạo tính từ các lượt bạn đã làm.</span></p>
      </div>
      <Image className={styles.art} src="/illustrations/grammar-library.webp" alt="" width={960} height={565} loading="eager" unoptimized />
      {courseId !== null && points.length > 0 && <ul className={styles.counts} aria-label="Tiến độ của bạn">
        {order.map(key => <li key={key} data-mastery={key}>
          <Icon name={masteryIcons[key]} /><span><strong>{counts[key]}</strong> {masteryLabels[key]}</span>
        </li>)}
      </ul>}
      <div className={styles.headingActions}>
        {next && courseId !== null && <Link className={styles.primary} href={grammarHref(courseId, next.lessonId)}>
          <Icon name="play" fill="currentColor" />
          <span>{next.mastery === "familiar" ? "Học tiếp" : "Bắt đầu"}: {next.title}</span>
        </Link>}
        <Link className={styles.secondary} href={focus ? `/grammar/go-cau?focus=${focus}` : "/grammar/go-cau"}>
          <Icon name="translate" />Gõ câu theo ngữ pháp
        </Link>
      </div>
    </header>

    {courseId === null || points.length === 0 ? <section className={styles.panel} role="status">
      <h2>Thư viện chưa có nội dung</h2>
      <p>Quản trị viên cần nhập thư viện bằng <code>backend/scripts/import_grammar_library.py --apply</code>.</p>
    </section> : <section className={styles.panel} aria-labelledby="points-heading">
      <h2 id="points-heading" className={styles.srOnly}>Danh sách điểm ngữ pháp</h2>
      {focus && <p className={styles.focus} role="status">Đang hiện các điểm liên quan đến lỗi <strong>{grammarFocus[focus].label}</strong> trong bài viết của bạn.
        <Link href="/grammar">Xem tất cả</Link></p>}
      <div className={styles.filters} role="group" aria-label="Lọc theo trình độ">
        <button type="button" aria-pressed={level === null} onClick={() => setLevel(null)}>Tất cả <span>{focused.length}</span></button>
        {levels.map(value => <button type="button" key={value} aria-pressed={level === value} onClick={() => setLevel(value)}>
          {value} <span>{filterPoints(focused, value, null).length}</span></button>)}
      </div>
      {shown.length === 0 ? <p className={styles.muted}>Không có điểm ngữ pháp nào ở bộ lọc này.</p>
        : <ul className={styles.grid}>{shown.map(point => <li key={point.lessonId}>
          <Link className={styles.card} href={grammarHref(courseId, point.lessonId)}>
            <span className={styles.document}><Icon name="file" /></span>
            <span className={styles.meta}><span className={styles.level}>{point.level}</span>{point.questionCount} câu</span>
            <strong>{point.title}</strong>
            <span className={styles.cardFooter}>
              <span className={styles.mastery} data-mastery={point.mastery}>{masteryLabels[point.mastery]}
                {point.bestScore !== null && ` · cao nhất ${Math.round(point.bestScore)} điểm`}</span>
              <span className={styles.play}><Icon name="play" fill="currentColor" /></span>
            </span>
          </Link>
        </li>)}</ul>}
      <p className={styles.note}>Cách tính: {order.map(key => `${masteryLabels[key]} — ${masteryRules[key]}`).join("; ")}.</p>
    </section>}
  </main>;
}
