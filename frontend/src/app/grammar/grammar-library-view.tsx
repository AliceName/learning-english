"use client";

import Link from "next/link";
import { useState } from "react";
import { grammarHref } from "@/lib/grammar";
import { filterPoints, grammarFocus, LIBRARY_LEVELS, masteryCounts, masteryLabels, masteryRules, nextPoint,
  type GrammarLibrary, type GrammarMastery } from "@/lib/grammar-library";
import styles from "./grammar-library.module.css";

const order: GrammarMastery[] = ["new", "familiar", "known", "mastered"];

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
      <h1>Thư viện ngữ pháp</h1>
      <p>Mỗi điểm ngữ pháp có phần giải thích tiếng Việt, lỗi người Việt hay gặp và bài luyện có chấm điểm.
        Mức thành thạo tính từ các lượt bạn đã làm.</p>
      {courseId !== null && points.length > 0 && <ul className={styles.counts} aria-label="Tiến độ của bạn">
        {order.map(key => <li key={key} data-mastery={key}><strong>{counts[key]}</strong> {masteryLabels[key]}</li>)}
      </ul>}
      <div className={styles.headingActions}>
        {next && courseId !== null && <Link className={styles.primary} href={grammarHref(courseId, next.lessonId)}>
          {next.mastery === "familiar" ? "Học tiếp" : "Bắt đầu"}: {next.title}</Link>}
        <Link className={styles.secondary} href={focus ? `/grammar/go-cau?focus=${focus}` : "/grammar/go-cau"}>Gõ câu theo ngữ pháp</Link>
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
            <span className={styles.meta}><span className={styles.level}>{point.level}</span>{point.questionCount} câu</span>
            <strong>{point.title}</strong>
            <span className={styles.mastery} data-mastery={point.mastery}>{masteryLabels[point.mastery]}
              {point.bestScore !== null && ` · cao nhất ${Math.round(point.bestScore)} điểm`}</span>
          </Link>
        </li>)}</ul>}
      <p className={styles.note}>Cách tính: {order.map(key => `${masteryLabels[key]} — ${masteryRules[key]}`).join("; ")}.</p>
    </section>}
  </main>;
}
