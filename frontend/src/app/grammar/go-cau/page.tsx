import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import MemberShell from "@/components/navigation/member-shell";
import { grammarHref } from "@/lib/grammar";
import { getCurrentUser } from "@/lib/server-auth";
import { filterPoints, grammarFocus } from "@/lib/grammar-library";
import { getGrammarLibrary, getSentenceBuilderPoints } from "@/lib/server-grammar";
import { lessonDone, sentenceBuilderHref, type SbPoint } from "@/lib/sentence-builder";
import styles from "./sentence-builder.module.css";

export const metadata: Metadata = { title: "Gõ câu theo ngữ pháp | LEWA" };

function PointPath({ point }: { point: SbPoint }) {
  const doneCount = point.lessons.filter(lesson => lessonDone(lesson).difficulties.length > 0).length;
  const next = point.lessons.find(lesson => lessonDone(lesson).difficulties.length === 0) ?? point.lessons[0];
  return <section className={styles.point} id={point.key} aria-labelledby={`${point.key}-title`}>
    <header className={styles.pointHeading}>
      <span className={styles.level}>{point.level}</span>
      <h2 id={`${point.key}-title`}>{point.title}</h2>
      <span className={styles.muted}>{doneCount}/{point.lessons.length} bài</span>
      {point.grammarCourseId !== null && point.grammarLessonId !== null &&
        <Link className={styles.textLink} href={grammarHref(point.grammarCourseId, point.grammarLessonId)}>Xem quy tắc</Link>}
    </header>
    <ol className={styles.path}>
      {point.lessons.map((lesson, index) => {
        const { percent, difficulties } = lessonDone(lesson);
        return <li key={lesson.key} data-done={difficulties.length > 0 || undefined} data-next={lesson === next || undefined}>
          <Link href={sentenceBuilderHref(point.key, lesson.key)} className={styles.stop}>
            <span className={styles.node} aria-hidden="true">{lesson.review ? "★" : index + 1}</span>
            <span className={styles.stopText}>
              <strong>{lesson.title}</strong>
              <small>{lesson.summary}</small>
              <small className={styles.muted}>{lesson.sentences} câu{percent > 0 && ` · đã làm ${percent}%`}
                {difficulties.includes("advanced") && " · xong Nâng cao"}{lesson.status === "draft" && " · bản nháp"}</small>
            </span>
          </Link>
        </li>;
      })}
    </ol>
  </section>;
}

async function OverviewContent({ searchParams }: PageProps<"/grammar/go-cau">) {
  const focusParam = (await searchParams).focus;
  const focus = typeof focusParam === "string" && Object.hasOwn(grammarFocus, focusParam) ? focusParam : null;
  const login = "/login?next=" + encodeURIComponent(focus ? `/grammar/go-cau?focus=${focus}` : "/grammar/go-cau");
  const session = await getCurrentUser();
  if (session.status === "anonymous") redirect(login);
  const points = session.status === "authenticated" ? await getSentenceBuilderPoints() : null;
  if (points?.status === "anonymous") redirect(login);
  if (session.status !== "authenticated" || points?.status !== "ok") return <MemberShell user={session.status === "authenticated" ? session.user : undefined}>
    <main id="main-content" tabIndex={-1}><h1>Chưa thể mở Gõ câu theo ngữ pháp</h1><p>Kiểm tra kết nối rồi tải lại trang.</p></main>
  </MemberShell>;
  // A Writing error category (?focus=tense…) narrows the list to grammar points tagged with that category.
  let shown = points.data;
  if (focus) {
    const library = await getGrammarLibrary();
    const titles = library.status === "ok" ? new Set(filterPoints(library.data.points, null, focus).map(point => point.title)) : null;
    if (titles) shown = points.data.filter(point => titles.has(point.title));
  }
  const levels = [...new Set(shown.map(point => point.level))];
  return <MemberShell user={session.user}>
    <main id="main-content" className={styles.page} tabIndex={-1}>
      <header className={styles.heading}>
        <nav className={styles.breadcrumb} aria-label="Đường dẫn trang"><Link href="/grammar">Ngữ pháp</Link><span aria-hidden="true">›</span><span aria-current="page">Gõ câu</span></nav>
        <h1>Gõ câu theo ngữ pháp</h1>
        <p>Xem nghĩa tiếng Việt, nghe câu rồi gõ lại tiếng Anh. Mỗi bài luyện một mẫu câu của điểm ngữ pháp: gõ từ, rồi cụm, rồi cả câu.
          Gõ đúng xong, LEWA cho xem từ loại, phát âm và vai trò từng cụm.</p>
      </header>
      {focus && <p className={styles.panel} role="status">Đang hiện các bài luyện lỗi <strong>{grammarFocus[focus].label}</strong> trong bài viết của bạn.
        {" "}<Link className={styles.textLink} href="/grammar/go-cau">Xem tất cả</Link></p>}
      {shown.length === 0 ? <section className={styles.panel} role="status">
        <h2>{focus ? "Chưa có bài gõ câu cho loại lỗi này" : "Chưa có bài gõ câu"}</h2>
        <p>Nội dung được soạn và duyệt bằng <code>backend/scripts/sentence_builder.py</code>; bài nào được duyệt sẽ hiện ở đây.</p>
      </section> : levels.map(level => <section key={level} className={styles.panel} aria-label={`Trình độ ${level}`}>
        {shown.filter(point => point.level === level).map(point => <PointPath key={point.key} point={point} />)}
      </section>)}
    </main>
  </MemberShell>;
}

export default function SentenceBuilderOverview(props: PageProps<"/grammar/go-cau">) {
  return <Suspense fallback={<p role="status">Đang mở Gõ câu theo ngữ pháp…</p>}><OverviewContent {...props} /></Suspense>;
}
