import { courseCompletion, type CourseDetail, type CourseItem } from "@/lib/course-catalog";
import styles from "./courses.module.css";

const percentage = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 });

export default function CourseProgress({ course, lessons }: { course: CourseItem; lessons?: CourseDetail["lessons"] }) {
  const { enrollment, lessonCount, title } = course;
  // Older responses can have lesson flags without a completed-lesson count.
  const fallback = lessons && enrollment?.completedLessons == null ? courseCompletion(lessons) : null;
  if (!enrollment && !fallback?.completedLessons) return null;
  const completed = enrollment?.completedLessons ?? (fallback?.completedLessons || null);
  const percent = Math.max(0, Math.min(100, fallback?.completedLessons ? fallback.percent : enrollment?.progressPercent ?? 0));
  const label = completed == null ? "Tiến độ của bạn" : `Đã học ${completed}/${lessonCount} bài`;
  const display = `${percentage.format(percent)}%`;
  return <div className={styles.progress} data-complete={percent === 100 || undefined}>
    <div><span>{label}</span><strong>{display}</strong></div>
    <progress value={percent} max={100} aria-label={`Tiến độ ${title}`} aria-valuetext={`${label}, ${display}`} />
  </div>;
}
