import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import MemberShell from "@/components/navigation/member-shell";
import Icon from "@/components/site-icon";
import { grammarHref } from "@/lib/grammar";
import { getCurrentUser } from "@/lib/server-auth";
import { filterPoints, grammarFocus } from "@/lib/grammar-library";
import { getGrammarLibrary, getSentenceBuilderPoints } from "@/lib/server-grammar";
import { lessonDone, sentenceBuilderHref, type SbPoint } from "@/lib/sentence-builder";
import styles from "./sentence-builder.module.css";

export const metadata: Metadata = { title: "Gõ câu theo ngữ pháp | LEWA" };

function OverviewBanner() {
  return <header className={styles.hero}>
    <svg className={styles.waves} viewBox="0 0 900 180" preserveAspectRatio="none" aria-hidden="true">
      <path fill="#c1deff" opacity=".58" d="M0 180C290 74 360 161 532 104S742 114 900 48V180Z" />
      <path fill="#91c2ff" opacity=".4" d="M135 180C313 80 484 149 658 99S826 86 900 102V180Z" />
    </svg>
    <nav className={styles.breadcrumb} aria-label="Đường dẫn trang">
      <Link href="/grammar">Ngữ pháp</Link><Icon name="chevron" /><span aria-current="page">Gõ câu</span>
    </nav>
    <span className={styles.keyboard} aria-hidden="true">
      <svg viewBox="0 0 48 34" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round">
        <rect x="2" y="3" width="44" height="28" rx="6" fill="white" />
        <path strokeWidth="4.6" d="M10 12h.3m9 0h.3m9 0h.3m9 0h.3M10 22h.3m8 0h11.4m8.2 0h.3" />
      </svg>
    </span>
    <div className={styles.intro}>
      <h1>Gõ câu theo ngữ pháp</h1>
      <p>Xem nghĩa tiếng Việt, nghe câu rồi gõ lại tiếng Anh. Mỗi bài luyện một mẫu câu của điểm ngữ pháp: gõ từ, rồi cụm, rồi cả câu.
        Gõ đúng xong, LEWA cho xem từ loại, phát âm và vai trò từng cụm.</p>
    </div>
    <Image className={styles.art} src="/illustrations/grammar-typing.webp" alt="" width={960} height={480} loading="eager" unoptimized />
  </header>;
}

function PointPath({ point }: { point: SbPoint }) {
  const doneCount = point.lessons.filter(lesson => lessonDone(lesson).difficulties.length > 0).length;
  const next = point.lessons.find(lesson => lessonDone(lesson).difficulties.length === 0) ?? point.lessons[0];
  return <section className={styles.point} id={point.key} aria-labelledby={`${point.key}-title`}>
    <header className={styles.pointHeading}>
      <span className={styles.level}>{point.level}</span>
      <h2 id={`${point.key}-title`}>{point.title}</h2>
      <span className={styles.pointProgress}>
        <span>{doneCount}/{point.lessons.length} bài</span>
        {point.grammarCourseId !== null && point.grammarLessonId !== null &&
          <Link className={styles.textLink} href={grammarHref(point.grammarCourseId, point.grammarLessonId)}>Xem quy tắc<Icon name="chevron" /></Link>}
      </span>
    </header>
    <ol className={styles.path}>
      {point.lessons.map((lesson, index) => {
        const { percent, difficulties } = lessonDone(lesson);
        return <li key={lesson.key} data-done={difficulties.length > 0 || undefined} data-next={lesson === next || undefined}>
          <Link href={sentenceBuilderHref(point.key, lesson.key)} className={styles.stop}>
            <span className={styles.node} aria-hidden="true">{lesson.review ? <Icon name="star" fill="currentColor" /> : index + 1}</span>
            <span className={styles.stopText}>
              <strong>{lesson.title}</strong>
              <small>{lesson.summary}</small>
            </span>
            <span className={styles.stopFooter}>
              <small className={styles.count}>{lesson.sentences} câu{percent > 0 && ` · đã làm ${percent}%`}
                {difficulties.includes("advanced") && " · xong Nâng cao"}{lesson.status === "draft" && " · bản nháp"}</small>
              <span className={styles.play}><Icon name="play" fill="currentColor" /></span>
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
  return <MemberShell user={session.user} contentClassName={styles.workspaceContent}>
    <main id="main-content" className={`${styles.page} ${styles.overview}`} tabIndex={-1}>
      <OverviewBanner />
      {focus && <p className={styles.panel} role="status">Đang hiện các bài luyện lỗi <strong>{grammarFocus[focus].label}</strong> trong bài viết của bạn.
        {" "}<Link className={styles.textLink} href="/grammar/go-cau">Xem tất cả</Link></p>}
      {shown.length === 0 ? <section className={styles.panel} role="status">
        <h2>{focus ? "Chưa có bài gõ câu cho loại lỗi này" : "Chưa có bài gõ câu"}</h2>
        <p>Nội dung được soạn và duyệt bằng <code>backend/scripts/sentence_builder.py</code>; bài nào được duyệt sẽ hiện ở đây.</p>
      </section> : levels.map(level => <section key={level} className={styles.group} aria-label={`Trình độ ${level}`}>
        {shown.filter(point => point.level === level).map(point => <PointPath key={point.key} point={point} />)}
      </section>)}
    </main>
  </MemberShell>;
}

export default function SentenceBuilderOverview(props: PageProps<"/grammar/go-cau">) {
  return <Suspense fallback={<p role="status">Đang mở Gõ câu theo ngữ pháp…</p>}><OverviewContent {...props} /></Suspense>;
}
