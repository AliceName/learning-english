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
import CourseWritingResultView from "./writing-result";
import { useLessonSession } from "./lesson-session";
import workspaceStyles from "./lesson-workspace.module.css";
import styles from "./writing-practice.module.css";

export default function CourseWritingPractice({ lesson }: { lesson: WritingLesson }) {
  const { signal, invalid } = useLessonSession();
  const [text, setText] = useState(lesson.latestResult?.originalText ?? "");
  const [result, setResult] = useState<CourseWritingResult | null>(lesson.latestResult);
  const [corrections, setCorrections] = useState(lesson.latestResult?.correctedText != null);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const sending = useRef(false);
  const activeAnalysis = useRef<AbortController | null>(null);
  const resultPanel = useRef<HTMLElement>(null);
  const editor = useRef<HTMLTextAreaElement>(null);
  const reviewDraft = useRef(text);
  const reviewCorrections = useRef(corrections);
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

  useEffect(() => {
    if (editing) editor.current?.focus();
  }, [editing]);

  useEffect(() => () => activeAnalysis.current?.abort(), []);

  function cancelAnalysis() {
    activeAnalysis.current?.abort();
    setNotice("Đã dừng lượt chấm. Nội dung bài viết vẫn được giữ để bạn sửa hoặc nộp lại.");
  }

  async function submit(event?: FormEvent<HTMLFormElement>, content = text) {
    event?.preventDefault();
    const sessionSignal = signal.current?.signal;
    const contentWords = courseWordCount(content);
    if (contentWords < minWords || contentWords > maxWords || sending.current || sessionSignal?.aborted) {
      if (contentWords < minWords || contentWords > maxWords) {
        setError(`Bản nháp có ${contentWords} từ. Hãy chọn “Sửa bài” và điều chỉnh về ${wordRange}.`);
      }
      return;
    }
    sending.current = true;
    const controller = new AbortController();
    activeAnalysis.current = controller;
    const requestSignal = sessionSignal ? AbortSignal.any([sessionSignal, controller.signal]) : controller.signal;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const value = await aiRequest<CourseWritingResult>(textLessonPath(lesson.courseId, lesson.lessonId, "writing") + "/submissions", {
        ...aiJson("POST", { contentVersion: lesson.contentVersion, originalText: content, corrections }),
        signal: requestSignal,
      });
      if (!requestSignal?.aborted) {
        notifyLearningActivity();
        setResult(value);
        setEditing(false);
      }
    } catch (failure) {
      if (!requestSignal?.aborted) setError(failure instanceof Error ? failure.message : "Chưa nộp được bài viết. Hãy thử lại.");
    } finally {
      if (activeAnalysis.current === controller) activeAnalysis.current = null;
      sending.current = false;
      setBusy(false);
    }
  }

  if (invalid) return <main id="main-content" tabIndex={-1} className={workspaceStyles.page}>
    <p role="alert">Phiên đăng nhập đã thay đổi. Hãy đăng nhập lại để tiếp tục.</p>
    <Link href="/login">Đăng nhập</Link>
  </main>;

  return <main id="main-content" tabIndex={-1} className={workspaceStyles.page}>
    {notice && <p className={styles.processingNotice} role="status">{notice}</p>}
    {(!result || editing) && <>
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
          <textarea ref={editor} id={`${id}-answer`} aria-describedby={`${id}-length`} required rows={10} maxLength={12000}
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
      {busy && <p role="status" className={styles.processingNotice}>AI đang chấm bài. Bài dài có thể mất vài phút; bạn có thể dừng chấm và giữ lại bản nháp.</p>}
      <footer className={`${workspaceStyles.footer} ${styles.footer}`}>
        <p id={`${id}-length`} className={styles.lengthHint} data-ready={meetsLength} data-over-limit={words > maxWords} role="status">
          <Icon name={meetsLength ? "check" : "file"} />{lengthHint}
        </p>
        {result && <button type="button" className={workspaceStyles.secondary} disabled={busy} onClick={() => {
          setText(reviewDraft.current); setCorrections(reviewCorrections.current); setError(""); setEditing(false);
        }}>Hủy chỉnh sửa</button>}
        {busy && <button type="button" className={workspaceStyles.secondary} onClick={cancelAnalysis}>Dừng chấm</button>}
        <button type="submit" disabled={busy || !meetsLength} className={workspaceStyles.primary}>
          <Icon name="check" />{busy ? "Đang phân tích bài viết…" : "Nộp bài & phân tích CEFR"}
        </button>
      </footer>
    </form>
    </>}

    {result && <section ref={resultPanel} tabIndex={-1} hidden={editing} className={styles.resultView} aria-label="Kết quả bài viết">
      <CourseWritingResultView key={result.submissionId} lesson={lesson} result={result} busy={busy} error={error} onCancel={cancelAnalysis}
        onEdit={draft => { reviewDraft.current = draft; reviewCorrections.current = corrections; setText(draft); setError(""); setEditing(true); }}
        onResubmit={draft => { setText(draft); void submit(undefined, draft); }} />
    </section>}
  </main>;
}
