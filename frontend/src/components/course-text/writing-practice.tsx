"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import LessonRichText from "@/components/admin/lesson-rich-text";
import Icon from "@/components/site-icon";
import { writingTaskTypes } from "@/lib/admin-courses";
import { aiJson, aiRequest } from "@/lib/ai-courses";
import { courseWordCount, textLessonPath, type CourseWritingResult, type WritingLesson } from "@/lib/course-text";
import { notifyLearningActivity, recordLearningInteraction } from "@/lib/learning-activity";
import LessonHeader from "./lesson-header";
import { useLessonSession } from "./lesson-session";
import workspaceStyles from "./lesson-workspace.module.css";
import styles from "./writing-practice.module.css";

export default function CourseWritingPractice({ lesson }: { lesson: WritingLesson }) {
  const { signal, invalid } = useLessonSession();
  const [text, setText] = useState(lesson.latestResult?.originalText ?? "");
  const [result, setResult] = useState<CourseWritingResult | null>(lesson.latestResult);
  const [corrections, setCorrections] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const sending = useRef(false);
  const resultPanel = useRef<HTMLElement>(null);
  const id = useId();
  const words = courseWordCount(text);
  const { minWords, maxWords } = lesson;
  const wordRange = minWords === maxWords ? `${minWords} từ` : `${minWords}–${maxWords} từ`;
  const meetsLength = words >= minWords && words <= maxWords;
  const taskLabel = writingTaskTypes[lesson.taskType as keyof typeof writingTaskTypes];
  const sampleAnswer = lesson.sampleAnswer?.trim() || result?.sampleAnswer?.trim();
  let lengthHint = "Bài viết đạt yêu cầu về số từ.";
  if (words === 0) lengthHint = `Độ dài yêu cầu: ${wordRange}.`;
  else if (words < minWords) lengthHint = `Cần thêm ít nhất ${minWords - words} từ.`;
  else if (words > maxWords) lengthHint = `Vượt giới hạn ${words - maxWords} từ.`;

  useEffect(() => {
    if (result && result.submissionId !== lesson.latestResult?.submissionId) resultPanel.current?.focus();
  }, [result, lesson.latestResult?.submissionId]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const requestSignal = signal.current?.signal;
    if (!meetsLength || sending.current || requestSignal?.aborted) return;
    sending.current = true;
    setBusy(true);
    setError("");
    try {
      const value = await aiRequest<CourseWritingResult>(textLessonPath(lesson.courseId, lesson.lessonId, "writing") + "/submissions", {
        ...aiJson("POST", { contentVersion: lesson.contentVersion, originalText: text, corrections }),
        signal: requestSignal,
      });
      if (!requestSignal?.aborted) {
        notifyLearningActivity();
        setResult(value);
      }
    } catch (failure) {
      if (!requestSignal?.aborted) setError(failure instanceof Error ? failure.message : "Chưa nộp được bài viết. Hãy thử lại.");
    } finally {
      sending.current = false;
      setBusy(false);
    }
  }

  if (invalid) return <main id="main-content" tabIndex={-1} className={workspaceStyles.page}>
    <p role="alert">Phiên đăng nhập đã thay đổi. Hãy đăng nhập lại để tiếp tục.</p>
    <Link href="/login">Đăng nhập</Link>
  </main>;

  return <main id="main-content" tabIndex={-1} className={workspaceStyles.page}>
    <LessonHeader lesson={lesson} skill="Writing" latestResult={result?.cefrLevel ? `CEFR ${result.cefrLevel}` : undefined}
      details={<>
        {taskLabel && <span><Icon name="clipboard" />{taskLabel}</span>}
        <span><Icon name="file" />{wordRange}</span>
      </>} />

    <form className={workspaceStyles.workspace} onSubmit={submit} aria-labelledby={`${id}-workspace`} aria-busy={busy}>
      <div className={workspaceStyles.toolbar}>
        <span id={`${id}-workspace`} className={workspaceStyles.workspaceTitle}><Icon name="writing" />Không gian luyện viết</span>
      </div>
      <div className={styles.split}>
        <section className={styles.prompt} aria-labelledby={`${id}-prompt`}>
          {lesson.topic && <span className={workspaceStyles.eyebrow}>Đề bài</span>}
          <h2 id={`${id}-prompt`}>{lesson.topic || "Đề bài"}</h2>
          <div lang="en" className={styles.promptText}><LessonRichText text={lesson.prompt} /></div>
          {lesson.instructions && <div className={styles.instructions}>
            <h3><Icon name="bulb" />Hướng dẫn làm bài</h3>
            <LessonRichText text={lesson.instructions} />
          </div>}
          {lesson.rubric.length > 0 && <details className={styles.rubric}>
            <summary><Icon name="clipboard" />Tiêu chí tự soát bài<Icon name="chevron" className={styles.chevron} /></summary>
            <div className={styles.rubricBody}>
              <p>Dùng các tiêu chí này để tự soát bài. Kết quả AI gồm ước lượng CEFR và gợi ý sửa lỗi nếu bạn chọn.</p>
              <ul>{lesson.rubric.map((item, index) => <li key={index}>
                <div><strong>{item.name}</strong><span>{item.weight}%</span></div>
                <p>{item.description}</p>
              </li>)}</ul>
            </div>
          </details>}
          {sampleAnswer && <details className={styles.sample}>
            <summary><Icon name="book" />Bài viết mẫu<Icon name="chevron" className={styles.chevron} /></summary>
            <div className={styles.sampleText} lang="en"><LessonRichText text={sampleAnswer} /></div>
          </details>}
        </section>

        <fieldset className={styles.editor} disabled={busy} aria-labelledby={`${id}-label`}>
          <div className={styles.editorHeader}>
            <h2><label htmlFor={`${id}-answer`} id={`${id}-label`}>Bài viết của bạn</label></h2>
            <span className={styles.wordCount} data-over-limit={words > maxWords}><strong>{words}</strong> từ</span>
          </div>
          <textarea id={`${id}-answer`} aria-describedby={`${id}-length`} required rows={10} maxLength={12000}
            lang="en" placeholder="Write your answer here…" value={text} onChange={event => {
              const value = event.target.value;
              setText(value);
              if (value.trim()) void recordLearningInteraction("writing");
            }} />
          <label className={styles.corrections}>
            <input type="checkbox" checked={corrections} onChange={event => setCorrections(event.target.checked)} />
            Kèm gợi ý sửa lỗi ngữ pháp
          </label>
        </fieldset>
      </div>
      {error && <p role="alert" className={`${workspaceStyles.error} ${styles.submitError}`}>{error}</p>}
      <footer className={`${workspaceStyles.footer} ${styles.footer}`}>
        <p id={`${id}-length`} className={styles.lengthHint} data-ready={meetsLength} data-over-limit={words > maxWords} role="status">
          <Icon name={meetsLength ? "check" : "file"} />{lengthHint}
        </p>
        <button type="submit" disabled={busy || !meetsLength} className={workspaceStyles.primary}>
          <Icon name="check" />{busy ? "Đang phân tích bài viết…" : "Nộp bài & phân tích CEFR"}
        </button>
      </footer>
    </form>

    {result && <section ref={resultPanel} tabIndex={-1} className={`${workspaceStyles.workspace} ${styles.result}`} aria-labelledby={`${id}-result`}>
      <div className={styles.resultHeader}>
        <span className={styles.resultIcon}><Icon name="check" /></span>
        <div><h2 id={`${id}-result`}>Kết quả bài viết</h2><p>Đã lưu bài. Bạn có thể sửa và nộp lại.</p></div>
        <div className={styles.resultLevel}><span>Ước lượng CEFR</span><strong>{result.cefrLevel || "Chưa có kết quả"}</strong></div>
      </div>
      {(result.warnings.length > 0 || result.correctedText || result.errors.length > 0) && <div className={styles.resultBody}>
        {result.warnings.length > 0 && <ul className={styles.warnings}>{result.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
        {result.correctedText && <div><h3>Bản gợi ý chỉnh sửa</h3><p className={styles.correctedText} lang="en">{result.correctedText}</p></div>}
        {result.errors.length > 0 && <div>
          <h3>Gợi ý sửa lỗi</h3>
          <ul className={styles.errorList}>{result.errors.map((item, index) => <li key={index} lang="en">{item.original} → <strong>{item.suggestion}</strong></li>)}</ul>
        </div>}
      </div>}
    </section>}
  </main>;
}
