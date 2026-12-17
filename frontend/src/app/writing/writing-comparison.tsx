import { Fragment, useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import Icon from "@/components/site-icon";
import { type WritingHint, type WritingResult, taskWordGuidance, writingCoverageSummary, writingRequirementReview } from "@/lib/writing";
import { type WritingDiff } from "@/lib/writing-diff";
import { type WritingEdit, currentEditPosition } from "@/lib/writing-revision";
import type { SentenceShade } from "@/lib/writing-practice";
import { InfoTip } from "./info-tip";
import styles from "./writing.module.css";

export function visibleEdit(text: string) {
  return text.trim() ? text : text.replace(/\r\n|\r|\n/g, "↵").replace(/\t/g, "⇥").replace(/ /g, "␣");
}

export function DiffText({ diff }: { diff: WritingDiff }) {
  return <>{diff.parts.map((part, index) => {
    if (part.kind === "equal") return <Fragment key={index}>{part.text}</Fragment>;
    if (!diff.detailed) return <Fragment key={index}>{part.before}</Fragment>;
    return <span key={index} className={styles.inlineEdit}>
      {part.before && <del className={styles.diffRemoved}>{visibleEdit(part.before)}</del>}
      {part.before && part.after && <span aria-label="thay bằng"> → </span>}
      {part.after && <ins className={styles.diffAdded}>{visibleEdit(part.after)}</ins>}
    </span>;
  })}</>;
}

type ShowNote = (id: string, anchor: HTMLButtonElement) => void;
type ActiveNote = { id: string; anchor: HTMLButtonElement; pinned: boolean };

function SuggestionPopover({ note, children, onClose, onEnter, onLeave }: {
  note: ActiveNote; children: ReactNode; onClose: () => void; onEnter: () => void; onLeave: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const { anchor, pinned } = note;
  useLayoutEffect(() => {
    const element = box.current;
    if (!element) return;
    // Use the top layer so the card, scrolling panels and container queries cannot clip the bubble.
    element.showPopover?.();
    const position = () => {
      const rect = anchor.getBoundingClientRect();
      const width = document.documentElement.clientWidth;
      const height = window.innerHeight;
      const below = height - rect.bottom - 24;
      const above = rect.top - 104;
      const flip = below < element.scrollHeight && above > below;
      const center = rect.left + rect.width / 2;
      const left = Math.max(12, Math.min(width - element.offsetWidth - 12, center - element.offsetWidth / 2));
      element.style.maxHeight = Math.max(120, flip ? above : below) + "px";
      element.style.left = left + "px";
      element.style.top = Math.max(8, Math.min(height - element.offsetHeight - 8,
        flip ? rect.top - element.offsetHeight - 10 : rect.bottom + 10)) + "px";
      element.style.setProperty("--pointer-x", Math.min(element.offsetWidth - 20, Math.max(20, center - left)) + "px");
      element.dataset.above = String(flip);
    };
    position();
    const observer = new ResizeObserver(position);
    observer.observe(element);
    if (pinned) element.focus({ preventScroll: true });
    window.addEventListener("resize", position);
    window.addEventListener("scroll", position, true);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", position);
      window.removeEventListener("scroll", position, true);
      element.hidePopover?.();
    };
  }, [anchor, pinned]);
  useEffect(() => {
    const outside = (event: Event) => {
      const target = event.target;
      if (target instanceof Node && !box.current?.contains(target) && !anchor.contains(target)) onClose();
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
        if (pinned) anchor.focus({ preventScroll: true });
      }
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    const visible = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) onClose();
    }, { rootMargin: "-76px 0px 0px" });
    visible.observe(anchor);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
      visible.disconnect();
      document.removeEventListener("keydown", escape);
    };
  }, [anchor, pinned, onClose]);
  return <div ref={box} className={styles.popover} popover="manual" role="dialog" tabIndex={-1}
    aria-label="Gợi ý tại vị trí đã chọn" data-print-hide onPointerEnter={onEnter} onPointerLeave={onLeave}>
    <div className={styles.popoverBody}>
      <button type="button" aria-label="Đóng gợi ý" className={styles.dismiss}
        onClick={() => { onClose(); anchor.focus({ preventScroll: true }); }}><Icon name="close" /></button>
      {children}
    </div>
  </div>;
}

function PracticeOriginal({ text, hints, activeId, onSelect }: { activeId?: string; text: string; hints: WritingHint[]; onSelect: ShowNote }) {
  const ordered = [...hints].sort((a, b) => a.start - b.start);
  const parts = ordered.map((hint, index) => {
    const before = text.slice(ordered[index - 1]?.end ?? 0, hint.start);
    const from = hint.targetStart ?? hint.start, to = hint.targetEnd ?? hint.end;
    return <Fragment key={hint.start}>{before}<span className={styles.shadePending}>
      {text.slice(hint.start, from)}<button type="button" data-review-id={String(hint.start)} data-highlight={activeId === String(hint.start)}
        aria-label={`Gợi ý luyện viết ${index + 1}: ${text.slice(from, to)}`} aria-haspopup="dialog"
        className={`${styles.annotation} ${hint.mode === "suggest" ? styles.markPending : ""}`}
        onClick={event => onSelect(String(hint.start), event.currentTarget)}>{text.slice(from, to)}</button>{text.slice(to, hint.end)}
    </span></Fragment>;
  });
  return <>{parts}{text.slice(ordered.at(-1)?.end ?? 0)}</>;
}

function DraftChanges({ diff, text }: { diff: WritingDiff; text: string }) {
  if (!diff.detailed) return <>{text}</>;
  return <>{diff.parts.map((part, i) => part.kind === "equal" ? <Fragment key={i}>{part.text}</Fragment>
    : part.after ? <ins key={i} className={styles.diffAdded}>{part.after}</ins> : null)}</>;
}

function LinkedEdits({ text, edits, accepted, visibleIds, draft = false, activeId, onSelect }: {
  activeId?: string;
  text: string; edits: WritingEdit[]; accepted: string[]; visibleIds: ReadonlySet<string>; draft?: boolean; onSelect: ShowNote;
}) {
  const visible = edits.filter(edit => visibleIds.has(edit.id) && (!draft || accepted.includes(edit.id)));
  const parts = [];
  let cursor = 0;
  for (const edit of visible) {
    const { start, end } = draft ? currentEditPosition(edit, edits, accepted) : edit;
    const before = text.slice(cursor, start);
    const fragment = text.slice(start, end);
    cursor = end;
    parts.push(<Fragment key={edit.id}>{before}<button type="button"
      className={`${styles.annotation} ${draft ? styles.diffAdded : styles.diffRemoved}`}
      aria-label={`Xem gợi ý ${edit.suggestionIndex + 1}: ${fragment.trim() || visibleEdit(fragment) || (draft ? "đã xóa" : "chỗ có thể cần thêm từ")}`}
      data-review-id={edit.id} data-highlight={activeId === edit.id}
      aria-haspopup="dialog" onClick={event => onSelect(edit.id, event.currentTarget)}>{fragment || (draft ? "−" : "＋")}</button></Fragment>);
  }
  return <>{parts}{text.slice(cursor)}</>;
}

const shadeClass = { pending: "shadePending", fixed: "shadeFixed", skipped: "shadeSkipped" } as const;
const shadeTitle = { pending: "Câu này có gợi ý cần xem", fixed: "Bạn đã sửa câu này; nộp lại để AI kiểm tra", skipped: "Bạn đã bỏ qua gợi ý ở câu này" };
const markClass = { pending: "markPending", accepted: "markFixed", selfFixed: "markFixed", skipped: "markSkipped" } as const;

/**
 * Original essay with Write & Improve-style sentence shading. Each suggested sentence shows its
 * state (needs review / fixed, waiting for re-check / skipped) and a "?" button that explains why;
 * highlights of previous suggestions require a verified replacement.
 */
function ShadedOriginal({ text, shades, revised, edits, visibleIds, statusById, activeId, onSelect, onSentence }: {
  activeId?: string;
  text: string; shades: readonly SentenceShade[]; revised: readonly { start: number; end: number }[]; edits: WritingEdit[];
  visibleIds: ReadonlySet<string>; statusById: ReadonlyMap<string, keyof typeof markClass>; onSelect: ShowNote;
  onSentence: (suggestionIndex: number) => void;
}) {
  const marks = (from: number, to: number) => {
    const inside = edits.filter(edit => visibleIds.has(edit.id) && edit.start >= from && edit.end <= to);
    const parts = [];
    let cursor = from;
    for (const edit of inside) {
      const fragment = text.slice(edit.start, edit.end);
      const status = statusById.get(edit.id) ?? "pending";
      parts.push(<Fragment key={edit.id}>{text.slice(cursor, edit.start)}<button type="button"
        className={`${styles.annotation} ${styles[markClass[status]]}`}
        aria-label={`Xem gợi ý ${edit.suggestionIndex + 1}: ${fragment.trim() || visibleEdit(fragment) || "chỗ có thể cần thêm từ"}`}
        data-review-id={edit.id} data-highlight={activeId === edit.id} aria-haspopup="dialog" onClick={event => onSelect(edit.id, event.currentTarget)}>{fragment || "＋"}</button></Fragment>);
      cursor = edit.end;
    }
    return <>{parts}{text.slice(cursor, to)}</>;
  };
  const regions = [...shades.map(shade => ({ ...shade, revised: false })),
    ...revised.map(span => ({ ...span, revised: true, suggestionIndex: -1, state: "fixed" as const }))].sort((x, y) => x.start - y.start);
  const parts = [];
  let cursor = 0;
  for (const region of regions) {
    if (region.start < cursor) continue;
    parts.push(<Fragment key={region.start}>{marks(cursor, region.start)}{region.revised
      ? <span className={styles.shadeRevised} title="Khớp gợi ý của bản trước">{text.slice(region.start, region.end)}</span>
      : <span className={styles[shadeClass[region.state]]} title={shadeTitle[region.state]}>
        <button type="button" className={styles.sentenceInfo} aria-label={`Vì sao câu ${region.suggestionIndex + 1} cần xem`}
          onClick={() => onSentence(region.suggestionIndex)}>{region.suggestionIndex + 1}</button>{marks(region.start, region.end)}</span>}</Fragment>);
    cursor = region.end;
  }
  return <>{parts}{marks(cursor, text.length)}</>;
}

export default function WritingComparison({ result, draft, draftPositionsKnown, edits, accepted, visibleIds, shades = [], revised = [],
  statusById = new Map(), onSentence = () => {}, showAnnotations, onSelect, onEdit, editDisabled, continued,
  draftChanges, hints, notes, onHighlight }: {
  result: WritingResult; draft: string; draftPositionsKnown: boolean; continued?: boolean;
  edits: WritingEdit[]; accepted: string[]; visibleIds: ReadonlySet<string>; shades?: readonly SentenceShade[];
  revised?: readonly { start: number; end: number }[]; statusById?: ReadonlyMap<string, "pending" | "accepted" | "selfFixed" | "skipped">;
  onSentence?: (suggestionIndex: number) => void;
  draftChanges?: WritingDiff; hints?: WritingHint[]; notes?: ReadonlyMap<string, ReactNode>;
  onHighlight?: (id: string | null) => void;
  showAnnotations: boolean; onSelect: (id: string) => void; onEdit: () => void; editDisabled: boolean;
}) {
  const [note, setNote] = useState<ActiveNote | null>(null);
  const delay = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const cancelClose = () => clearTimeout(delay.current);
  useEffect(() => () => clearTimeout(delay.current), []);
  const close = useCallback(() => {
    clearTimeout(delay.current);
    setNote(null);
    onHighlight?.(null);
  }, [onHighlight]);
  const leave = () => {
    cancelClose();
    if (!note?.pinned) delay.current = setTimeout(close, 220);
  };
  const select = (id: string, anchor: HTMLButtonElement, pinned = true) => {
    cancelClose();
    if (!notes?.has(id)) { onSelect(id); return; }
    setNote({ id, anchor, pinned });
    onHighlight?.(id);
  };
  return <>
    <section aria-label="Đối chiếu bài viết" className={styles.essays}>
      {showAnnotations && !draftPositionsKnown && accepted.some(id => visibleIds.has(id))
        && <p className={styles.hint}>Sau khi bạn sửa tay, hãy mở gợi ý trên bản gốc. Màu xanh lá trong bản nháp đánh dấu các thay đổi.</p>}
      <div className={styles.studioCompare}
        onPointerOver={e => {
          if (e.pointerType !== "mouse" || note?.pinned) return;
          const anchor = (e.target as HTMLElement).closest<HTMLButtonElement>("button[data-review-id]");
          if (anchor?.dataset.reviewId) select(anchor.dataset.reviewId, anchor, false);
        }}
        onPointerOut={e => { if ((e.target as HTMLElement).matches("button[data-review-id]")) leave(); }}>
        <article className={styles.essayCard}>
          <header>
            <span className={styles.icon}><Icon name="clipboard" /></span>
            <h2>Bản gốc của bạn{showAnnotations && (shades.length > 0 || revised.length > 0) && <InfoTip kind="help" label="Chú giải màu và gạch chân">
          <span><b>Vàng</b>: câu cần xem — bấm <b>số thứ tự</b> để biết vì sao.</span>
          <span><b>Gạch chéo xanh</b>: đã sửa, nộp lại để AI kiểm tra.</span>
          <span><b>Viền chấm</b>: đã bỏ qua.</span>
          {revised.length > 0 && <span><b>Nền xanh lá</b> đánh dấu câu khớp gợi ý của bản trước.</span>}
          <span><b>Từ gạch chân</b>: bấm để mở gợi ý.</span>
          <span><b>Nền trắng</b> là phần không có đánh dấu. Câu có thể chưa được kiểm tra.</span></InfoTip>}</h2>
            <span className={styles.pill}>{result.originalText.trim().split(/\s+/u).filter(Boolean).length} từ</span>
          </header>
          <p lang="en">{showAnnotations && hints ? <PracticeOriginal text={result.originalText} hints={hints} activeId={note?.id} onSelect={select} />
            : showAnnotations ? <ShadedOriginal text={result.originalText} shades={shades} revised={revised} edits={edits} visibleIds={visibleIds} statusById={statusById} activeId={note?.id} onSelect={select} onSentence={onSentence} /> : result.originalText}</p>
        </article>
        <article className={styles.essayCard}>
          <header>
            <span className={`${styles.icon} ${styles.primaryIcon}`}><Icon name="writing" /></span>
            <h2>Bản nháp chỉnh sửa</h2>
            <span className={styles.pill}>{draft === result.originalText ? "Trùng bản gốc" : "Đã chỉnh sửa"}</span>
          </header>
          {draft || (showAnnotations && draftPositionsKnown && accepted.some(id => visibleIds.has(id)))
            ? <p lang="en">{showAnnotations && draftPositionsKnown
              ? <LinkedEdits text={draft} edits={edits} accepted={accepted} visibleIds={visibleIds} draft activeId={note?.id} onSelect={select} />
              : showAnnotations && draftChanges ? <DraftChanges diff={draftChanges} text={draft} /> : draft}</p> : <p>Bản nháp đang trống.</p>}
          {showAnnotations && draftChanges && !draftChanges.detailed && <small>Bản nháp có nhiều thay đổi nên chỉ hiển thị văn bản.</small>}
          <footer><button type="button" className={styles.secondaryButton} onClick={onEdit} disabled={editDisabled}><Icon name="writing" /> {continued ? "Chỉnh sửa bản nháp" : "Tiếp tục từ phiên bản này"}</button></footer>
        </article>
      </div>
      {showAnnotations && note && notes?.has(note.id) && <SuggestionPopover note={note}
        onClose={close} onEnter={cancelClose} onLeave={leave}>
        <div onClick={event => { if ((event.target as HTMLElement).closest("[data-finish]")) close(); }}>
          {notes.get(note.id)}
        </div>
        <button type="button" className={styles.moreNote} onClick={() => { close(); onSelect(note.id); }}>Xem chi tiết <Icon name="arrow" /></button>
      </SuggestionPopover>}
    </section>
  </>;
}

const tabs = [
  { id: "essay", name: "Bài viết & chỉnh sửa", icon: "writing" },
  { id: "words", name: "Từ vựng", icon: "book" },
  { id: "history", name: "Lịch sử", icon: "clock" },
] as const;
export type WritingTab = typeof tabs[number]["id"];

export function WritingTabs({ active, onChange }: { active: WritingTab; onChange: (id: WritingTab) => void }) {
  return <div className={styles.tabBar} role="tablist" aria-label="Kết quả luyện viết" data-print-hide>
    {tabs.map(({ id, name, icon }, index) => <button key={id} type="button" role="tab"
      id={`writing-tab-${id}`} aria-controls={`writing-panel-${id}`} aria-selected={active === id} tabIndex={active === id ? 0 : -1}
      onClick={() => onChange(id)} onKeyDown={e => {
        const direction = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
        if (!direction && e.key !== "Home" && e.key !== "End") return;
        e.preventDefault();
        const next = tabs[e.key === "Home" ? 0 : e.key === "End" ? tabs.length - 1 : (index + direction + tabs.length) % tabs.length].id;
        onChange(next);
        document.getElementById(`writing-tab-${next}`)?.focus();
      }}><Icon name={icon} />{name}</button>)}
  </div>;
}

export function WritingOverview({ result }: { result: WritingResult }) {
  const coverage = result.gecCoverage && writingCoverageSummary(result.gecCoverage);
  const count = result.guidance ? result.guidance.groups.flat().length : result.correctedText !== null ? result.errors.length : null;
  const processed = result.guidance ? `${result.guidance.checked}/${result.guidance.total}`
    : coverage && result.gecCoverage ? `${coverage.completed}/${result.gecCoverage.totalBodySentences}` : null;
  const words = result.originalText.trim().split(/\s+/u).filter(Boolean).length;
  const task = result.task;
  const lengthLabel = !task ? "Bài đã nộp"
    : task.wordMode === "range" ? (words < task.minWords ? "Dưới" : words > task.maxWords ? "Vượt" : "Trong") + ` khoảng yêu cầu (${task.minWords}–${task.maxWords})`
    : task.wordMode === "minimum" ? `${words >= task.minWords ? "Đủ" : "Chưa đủ"} tối thiểu ${task.minWords} từ`
    : taskWordGuidance(task);
  const noChecks = processed && (result.guidance?.checked ?? coverage?.completed) === 0;
  return <section className={styles.overview} aria-label="Tổng quan bài đã nộp">
    <article className={styles.cefrCard}>
      <Icon name="trend" />
      <div>
        <h3>CEFR ước lượng<InfoTip label="CEFR ước lượng là gì?">
          <span>Ước lượng trình độ ngôn ngữ của bài viết, không phải của bạn.</span>
          <span>Không xét bám đề, không phải điểm IELTS. Đang thử nghiệm: A1 và C2 chưa nhận diện chắc chắn.</span>
          <span>Đề ngắn, đơn giản thường khó đạt mức cao.</span></InfoTip></h3>
        <strong>{result.cefrLevel || "Chưa có"}</strong>
        <p>Mức ngôn ngữ của bài viết{result.targetRecorded && result.targetCefr ? ` · mục tiêu khi nộp ${result.targetCefr}` : ""}</p>
      </div>
    </article>
    <article>
      <Icon name="edit" />
      <div><h3>Gợi ý chỉnh sửa<InfoTip label="Cách đếm gợi ý">{result.guidance ? "Gợi ý để bạn tự sửa theo nhóm." : "Số câu có gợi ý trong thân bài. Một câu có thể có nhiều lỗi."}</InfoTip></h3>
        <strong>{count ?? "Tắt"}</strong>
        <p>{count === null ? "Không kiểm tra ngữ pháp" : processed ? `${processed} câu đã xử lý` : "Chưa rõ phạm vi kiểm tra"}</p></div>
    </article>
    <article>
      <Icon name="file" />
      <div><h3>Số từ</h3><strong>{words}</strong><p>{lengthLabel}</p></div>
    </article>
    <article className={styles.reviewStatus}>
      <h3><Icon name="sparkles" /> Nhận xét bài viết</h3>
      <div data-checked={count !== null && !noChecks}>
        <Icon name={count !== null && !noChecks ? "check" : "clipboard"} />
        <div><strong>{count === null ? "Chưa phân tích ngữ pháp" : noChecks ? "Chưa kiểm tra được câu nào"
          : count === 0 ? "Không có gợi ý chỉnh sửa." : `Đã phát hiện ${count} gợi ý chỉnh sửa`}</strong>
          <p>{count === null ? "Bài này chỉ ước lượng CEFR." : !count || noChecks ? "AI có thể bỏ sót lỗi, hãy tự kiểm tra lại bài viết."
            : result.guidance ? "Xem từng nhóm và thử tự sửa." : "Chọn gợi ý để xem chi tiết và tự sửa."}</p></div>
      </div>
    </article>
  </section>;
}

const taskCoverageLabels = { met: "Đã đáp ứng", partial: "Đáp ứng một phần", missing: "Còn thiếu" };

export function WritingSummary({ result, canRequestFeedback = false }: { result: WritingResult; canRequestFeedback?: boolean }) {
  const coverage = result.gecCoverage && writingCoverageSummary(result.gecCoverage);
  const requirements = result.task?.requirements ?? [];
  const review = writingRequirementReview(result);
  const relevance = result.relevance;
  return <section className={styles.summarySection} aria-labelledby="writing-summary-heading">
    <div className={styles.sectionHeading}>
      <span className={styles.icon}><Icon name="clipboard" /></span>
      <h2 id="writing-summary-heading">{requirements.length ? "Yêu cầu của đề" : "Đánh giá bài đã nộp"}</h2>
    </div>
    <div className={styles.studioSummary}>
      {!!coverage?.rejected && <p>Bộ lọc đã loại đề xuất ở {coverage.rejected} câu. Hãy tự rà lại.</p>}
      {relevance ? <article className={relevance.offTopic ? styles.offTopicCard : undefined}>
        <h3>Bám đề<InfoTip label="Thang đo chủ đề có ý nghĩa gì?">
          <span>AI so sánh chủ đề của bài và đề trên thang 0–5. Hãy kiểm tra riêng từng ý được yêu cầu.</span>
        </InfoTip></h3>
        <strong>{relevance.offTopic ? "Có thể lạc đề" : "Chưa thấy dấu hiệu lạc đề"}</strong>
        <ol className={styles.gauge} aria-label={`Mức tương đồng chủ đề ${relevance.score} trên 5`}>
          {[0, 1, 2, 3, 4, 5].map(n => <li key={n} aria-current={n === relevance.score ? "step" : undefined}
            className={n === relevance.score ? styles.gaugeActive : n < relevance.score ? styles.gaugeFilled : undefined}>{n}</li>)}
        </ol>
      </article> : <article>
        <h3>Bám đề</h3>
        <strong>Chưa đánh giá</strong>
        <p>{result.task ? "Chưa có kết quả đối chiếu chủ đề." : "Đề tự đặt chưa được chấm bám đề."}</p>
      </article>}
      {requirements.length > 0 && <article>
        <h3>Yêu cầu của đề</h3>
        <strong>{review ? `${review.met}/${requirements.length} ý đã đáp ứng` : "Chưa có nhận xét từng ý"}</strong>
        <p>{review ? `${review.partial} ý đáp ứng một phần · ${review.missing} ý còn thiếu` : "Hãy tự đối chiếu từng yêu cầu bên dưới."}</p>
        {!review && canRequestFeedback && <a href="#writing-feedback-heading">Đến phần nhận xét</a>}
      </article>}
      {coverage && coverage.unprocessed > 0 && <article>
        <h3>Câu chưa được kiểm tra</h3>
        <strong>{coverage.unprocessed} câu</strong>
        <p>Câu quá dài, xử lý chưa xong hoặc vượt giới hạn số câu mỗi lượt. Hãy tự rà lại.</p>
      </article>}
    </div>
    {relevance?.offTopic && <p className={styles.offTopicNotice} role="status">Hãy đối chiếu chủ đề và người nhận trong đề với bài của bạn trước khi sửa ngữ pháp.</p>}
    {requirements.length > 0 && <section id="writing-requirements" className={styles.relevanceDetails} aria-labelledby="writing-requirements-heading">
      <h3 id="writing-requirements-heading">{review ? "Theo từng yêu cầu của đề" : "Tự kiểm tra từng yêu cầu"}</h3>
      {review && <p className={styles.hint}>AI có thể bỏ sót hoặc hiểu nhầm. Hãy kiểm tra câu trích có trả lời đầy đủ yêu cầu không.</p>}
      <ul className={styles.pointList}>
        {requirements.map((requirement, i) => {
          const item = review?.items[i];
          return <li key={i} className={item ? item.status === "met" ? styles.pointFound : styles.pointMissing : undefined}>
            <span>{requirement}</span>
            {item && <strong>{taskCoverageLabels[item.status]}</strong>}
            {item?.evidence && <small><q lang="en">{item.evidence}</q></small>}
          </li>;
        })}
      </ul>
    </section>}
  </section>;
}
