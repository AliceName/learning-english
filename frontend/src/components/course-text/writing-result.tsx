"use client";

import Link from "next/link";
import { Fragment, useId, useRef, useState } from "react";
import Icon from "@/components/site-icon";
import type { CourseWritingResult, WritingLesson } from "@/lib/course-text";
import { applyWritingEdits, currentEditPosition, writingEdits } from "@/lib/writing-revision";
import { writingReviewItems } from "@/lib/writing-review";
import { oxfordCommaStyle } from "./writing-result-style";
import styles from "./writing-result.module.css";

export default function CourseWritingResultView({ lesson, result, busy, error, onEdit, onResubmit, onCancel }: {
  lesson: WritingLesson;
  result: CourseWritingResult;
  busy: boolean;
  error: string;
  onEdit: (draft: string) => void;
  onResubmit: (draft: string) => void;
  onCancel: () => void;
}) {
  const id = useId();
  const { edits, unmapped } = writingEdits(result);
  const items = writingReviewItems(result.errors, edits).map(item => ({
    ...item, style: item.edit ? oxfordCommaStyle(result.originalText, item.edit) : null,
  }));
  const groups = [
    { key: "corrections", title: "Gợi ý sửa lỗi", items: items.filter(item => !item.style) },
    { key: "style", title: "Phong cách viết", items: items.filter(item => item.style) },
  ].filter(group => group.key === "corrections" || group.items.length > 0);
  const styleIds = new Set(items.filter(item => item.style).map(item => item.id));
  const [decisions, setDecisions] = useState<Partial<Record<string, "accepted" | "skipped">>>({});
  const [openId, setOpenId] = useState<string | null>(items[0]?.id ?? null);
  const cards = useRef<Record<string, HTMLButtonElement | null>>({});
  const accepted = edits.filter(edit => decisions[edit.id] === "accepted").map(edit => edit.id);
  const draft = applyWritingEdits(result.originalText, edits, accepted);
  const title = lesson.topic || lesson.title;
  const positions = edits.map(edit => ({ edit, ...currentEditPosition(edit, edits, accepted) }));

  function choose(itemId: string) {
    setOpenId(itemId);
    cards.current[itemId]?.focus({ preventScroll: true });
    cards.current[itemId]?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function download() {
    const content = [
      `Bài viết: ${title}`, `Ước lượng CEFR của bài đã nộp: ${result.cefrLevel || "Chưa có kết quả"}`,
      ...(accepted.length ? ["Bản dưới đây đã áp dụng gợi ý và chưa được AI chấm lại."] : []),
      "", draft,
      ...groups.flatMap(group => ["", group.title.toUpperCase() + (group.key === "style" ? " (TÙY CHỌN)" : ""),
        ...group.items.map(item => `${item.style?.title || item.edit?.before || result.errors[item.suggestionIndex].original} → ${item.edit?.after ?? result.errors[item.suggestionIndex].suggestion}`)]),
      "", "LƯU Ý", ...result.warnings,
    ].join("\n");
    const url = URL.createObjectURL(new Blob(["\uFEFF", content], { type: "text/plain;charset=utf-8" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `writing-${lesson.lessonId}-${result.submissionId}.txt`;
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return <div className={styles.view} aria-busy={busy}>
    <nav className={styles.breadcrumb} aria-label="Đường dẫn">
      <Link href="/courses" aria-label="Khóa học"><Icon name="home" /></Link><Icon name="chevron" />
      <Link href={`/courses/${lesson.courseId}`}>{lesson.courseTitle}</Link><Icon name="chevron" />
      <span aria-current="page">Bài viết</span>
    </nav>
    <div className={styles.layout}>
      <section className={styles.main} aria-labelledby={`${id}-title`}>
        <header className={styles.heading}>
          <span className={styles.headingIcon}><Icon name="writing" /></span>
          <div><h1 id={`${id}-title`}>Bài viết: {title}</h1>
            <p>Nhận kết quả đánh giá CEFR và gợi ý chỉnh sửa từ AI</p></div>
        </header>

        <div className={styles.saved} role="status">
          <span className={styles.savedIcon}><Icon name="check" /></span>
          <div><h2>Kết quả bài viết</h2><p>{accepted.length
            ? `Đã áp dụng ${accepted.length} gợi ý vào bản nháp. Nộp lại để AI đánh giá bản mới.`
            : "Đã lưu bài. Bạn có thể sửa và nộp lại."}</p></div>
        </div>
        {result.warnings.length > 0 && <ul className={styles.warnings} aria-label="Lưu ý về kết quả AI">
          {result.warnings.map((warning, index) => <li key={index}>{warning}</li>)}
        </ul>}

        <section className={styles.essaySection} aria-labelledby={`${id}-essay`}>
          <h2 id={`${id}-essay`}><Icon name="file" />Bài viết của bạn</h2>
          <div className={styles.essay} lang="en">
            {positions.map(({ edit, start, end }, index) => {
              const preceding = draft.slice(positions[index - 1]?.end ?? 0, start);
              const status = decisions[edit.id] ?? "pending";
              return <Fragment key={edit.id}>{preceding}<button type="button"
                className={styles.highlight} data-state={status} data-active={openId === edit.id}
                data-kind={styleIds.has(edit.id) ? "style" : "correction"}
                disabled={busy} onClick={() => choose(edit.id)}
                aria-label={styleIds.has(edit.id) ? "Xem phong cách viết: Dấu phẩy Oxford" : `Xem gợi ý: ${edit.before || "thêm từ / dấu câu"}`}>
                {draft.slice(start, end) || <span className={styles.insertion}>+</span>}
              </button></Fragment>;
            })}
            {draft.slice(positions.at(-1)?.end ?? 0)}
          </div>
          {unmapped > 0 && <p className={styles.hint}>Một số gợi ý chưa xác định được vị trí an toàn. Bạn có thể xem gợi ý và sửa bài thủ công.</p>}
        </section>

        {error && <p role="alert" className={styles.error}>{error}</p>}
        <footer className={styles.actions}>
          <button type="button" className={styles.outline} disabled={busy} onClick={() => onEdit(draft)}><Icon name="writing" />Sửa bài</button>
          <button type="button" className={styles.secondary} disabled={busy} onClick={() => onResubmit(draft)}>
            <Icon name="replay" />{busy ? "Đang chấm bài…" : "Nộp lại"}
          </button>
          {busy && <button type="button" className={styles.secondary} onClick={onCancel}>Dừng chấm</button>}
          <button type="button" className={`${styles.primary} ${styles.download}`} disabled={busy} onClick={download}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 3v12m-5-5 5 5 5-5M4 15v6h16v-6" /></svg>
            Tải kết quả
          </button>
        </footer>
        {busy && <p className={styles.hint} role="status">AI đang chấm lại bài. Bài dài có thể mất vài phút; bản nháp vẫn được giữ nếu bạn dừng chấm.</p>}
      </section>

      <aside className={styles.side} aria-label="Đánh giá và gợi ý của AI">
        <section className={styles.cefr} aria-labelledby={`${id}-cefr`}>
          <h2 id={`${id}-cefr`}><span className={styles.award}><Icon name="check" /></span>Đánh giá trình độ CEFR</h2>
          <div className={styles.cefrEstimate}>
            <span><Icon name="book" />Mức độ ước lượng</span>
            <strong>{result.cefrLevel || "—"}</strong>
          </div>
          {accepted.length > 0 && <p className={styles.cefrNote}>CEFR thuộc bài đã nộp, chưa cập nhật theo bản nháp.</p>}
        </section>

        {groups.map(group => <section key={group.key} className={styles.suggestions} aria-labelledby={`${id}-${group.key}`}>
          <h2 id={`${id}-${group.key}`}><Icon name={group.key === "style" ? "writing" : "sparkles"} />{group.title}</h2>
          {group.key === "style" && <p className={styles.styleNote}>Tùy chọn · Không tính là lỗi ngữ pháp</p>}
          <div className={styles.suggestionList}>
            {group.items.length === 0 && <p className={styles.empty}>{result.correctedText == null
              ? "Bạn chưa chọn gợi ý sửa ngữ pháp khi nộp bài. Chọn “Sửa bài” để bật tính năng này."
              : "AI chưa có gợi ý sửa lỗi trong nhóm này. Hãy đọc lại bài; không có gợi ý không có nghĩa là bài không còn lỗi."}</p>}
            {group.items.map(item => {
              const expanded = openId === item.id;
              const status = decisions[item.id] ?? "pending";
              const before = item.edit?.before ?? result.errors[item.suggestionIndex].original;
              const after = item.edit?.after ?? result.errors[item.suggestionIndex].suggestion;
              const explanations = item.explanations.length ? item.explanations
                : edits.filter(edit => edit.suggestionIndex === item.suggestionIndex).length === 1
                  ? result.errors[item.suggestionIndex].explanations ?? [] : [];
              return <article key={item.id} className={styles.suggestion} data-open={expanded} data-state={status} data-kind={item.style ? "style" : "correction"}>
                <h3><button type="button" ref={node => { cards.current[item.id] = node; }}
                  className={styles.suggestionToggle} aria-expanded={expanded} aria-controls={`${id}-detail-${item.id}`}
                  onClick={() => setOpenId(expanded ? null : item.id)}>
                  <span className={styles.issueIcon} aria-hidden="true">{status === "accepted" ? <Icon name="check" /> : status === "skipped" ? "−" : item.style ? <Icon name="writing" /> : "!"}</span>
                  <span lang={item.style ? "vi" : "en"}>{item.style?.title || before.trim() || "Thêm từ / dấu câu"}</span>
                  <Icon name="chevron" className={styles.chevron} />
                </button></h3>
                {expanded && <div id={`${id}-detail-${item.id}`} className={styles.suggestionBody}>
                  <p><strong>Gợi ý sửa:</strong> <mark lang="en">{after.trim() || "Bỏ phần được đánh dấu"}</mark></p>
                  <div className={styles.explanation}><strong>Giải thích:</strong> {item.style ? item.style.explanation : explanations.length
                    ? explanations.map(explanation => explanation.message).join(" ")
                    : "Đây là gợi ý của AI. Hãy kiểm tra ngữ cảnh và ý nghĩa trước khi áp dụng."}</div>
                  <div className={styles.suggestionActions}>
                    {status === "pending" ? <>
                      <button type="button" className={styles.primary} disabled={busy || !item.edit}
                        onClick={() => setDecisions(old => ({ ...old, [item.id]: "accepted" }))}><Icon name="check" />Áp dụng sửa</button>
                      <button type="button" className={styles.secondary} disabled={busy}
                        onClick={() => setDecisions(old => ({ ...old, [item.id]: "skipped" }))}><Icon name="close" />Bỏ qua</button>
                    </> : <>
                      <span className={styles.decision}>{status === "accepted" ? "Đã áp dụng" : "Đã bỏ qua"}</span>
                      <button type="button" className={styles.secondary} disabled={busy} onClick={() => setDecisions(old => {
                        const next = { ...old }; delete next[item.id]; return next;
                      })}><Icon name="replay" />Hoàn tác</button>
                    </>}
                  </div>
                  {!item.edit && <p className={styles.hint}>Chọn “Sửa bài” để chỉnh sửa gợi ý này thủ công.</p>}
                </div>}
              </article>;
            })}
          </div>
        </section>)}
      </aside>
    </div>
  </div>;
}
