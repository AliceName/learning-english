import Link from "next/link";
import type { ReactNode } from "react";
import Icon from "@/components/site-icon";
import type { TextLessonBase } from "@/lib/course-text";
import styles from "./lesson-workspace.module.css";

export default function LessonHeader({ lesson, skill, description, details, latestResult }: {
  lesson: TextLessonBase;
  skill: "Reading" | "Writing";
  description?: string;
  details: ReactNode;
  latestResult?: string;
}) {
  const courseHref = `/courses/${lesson.courseId}`;
  return <>
    <nav className={styles.breadcrumb} aria-label="Đường dẫn">
      <Link href="/courses">Khóa học</Link><Icon name="chevron" />
      <Link href={courseHref}>{lesson.courseTitle}</Link><Icon name="chevron" />
      <span aria-current="page">{skill}</span>
    </nav>
    <header className={styles.header}>
      <div className={styles.heading}>
        <span className={styles.skillIcon}><Icon name={skill === "Reading" ? "book" : "writing"} /></span>
        <div>
          <span className={styles.eyebrow}>{skill} Practice</span>
          <h1>{lesson.title}</h1>
          {description && <p>{description}</p>}
        </div>
      </div>
      <Link href={courseHref} className={styles.back}>← Về khóa học</Link>
    </header>
    <div className={styles.overview}>
      <div><span className={styles.level}>{lesson.difficultyLevel || skill}</span>{details}</div>
      {latestResult && <span className={styles.lastResult}><Icon name="trend" />Gần nhất: <b>{latestResult}</b></span>}
    </div>
  </>;
}
