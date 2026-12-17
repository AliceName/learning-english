"use client";

import { useState, type ReactNode } from "react";
import WritingUpgrades from "./writing-upgrades";
import { isWritingReference, type WritingUpgrade, type WritingMode, type WritingGuidance, type WritingHint } from "@/lib/writing";
import styles from "./writing.module.css";

export const modeLabels = {
  practice: "Luyện viết",
  assessment: "Chấm toàn bài",
  api: "Gemini (bài cũ)",
} as const;

const descriptions = {
  practice: "Tự sửa theo từng nhóm 3 góp ý.",
  assessment: "Xem CEFR, lỗi và bản sửa đề xuất.",
};

export function WritingModes({ mode, onChange, practiceEnabled }: {
  mode: WritingMode; onChange: (value: WritingMode) => void;
  practiceEnabled: boolean;
}) {
  return <details className={styles.modePicker}>
    <summary>Cách nhận phản hồi · {modeLabels[mode]}</summary>
    <fieldset>
      <legend className={styles.srOnly}>Chọn cách nhận phản hồi</legend>
      {(["assessment", "practice"] as const).map(key => {
        const disabled = key === "practice" && !practiceEnabled;
        return <label key={key} className={styles.checkbox}>
          <input type="radio" name="writing-mode" value={key} checked={mode === key} disabled={disabled}
            onChange={() => onChange(key)} />
          <span>{modeLabels[key]}
            <small>{disabled ? "Chưa sẵn sàng trên máy chủ." : descriptions[key]}</small>
          </span>
        </label>;
      })}
    </fieldset>
  </details>;
}

export function WritingReference({ id, text }: { id: number; text: string }) {
  const [consent, setConsent] = useState(false);
  const [pending, setPending] = useState(false);
  const [failed, setFailed] = useState(false);
  const [items, setItems] = useState<WritingUpgrade[] | null>(null);

  async function requestAdvice() {
    if (!consent || pending || items) return;
    setPending(true);
    setConsent(false);
    setFailed(false);
    try {
      const response = await fetch("/api/writing/submissions/" + id + "/reference", {
        method: "POST", headers: { "Content-Type": "application/json" }, cache: "no-store",
        body: JSON.stringify({ externalConsent: true }), signal: AbortSignal.timeout(130_000),
      });
      if (!response.ok) throw new Error("Unavailable");
      const value: unknown = await response.json();
      if (!isWritingReference(value, text)) throw new Error("Invalid advice");
      setItems(value.upgrades);
    } catch { setFailed(true); }
    finally { setPending(false); }
  }

  return <details className={styles.feedback} data-print-hide onToggle={e => { if (!e.currentTarget.open) setConsent(false); }}>
    <summary>Tham khảo thêm</summary>
    <p>Gợi ý về từ vựng và cách diễn đạt từ Google Gemini chỉ hiển thị trong lần xem này. Kết quả chấm được giữ nguyên.</p>
    {items ? (items.length ? <WritingUpgrades upgrades={items} /> : <p>Không có gợi ý bổ sung.</p>) :
      <div className={styles.externalNotice}>
        <p>Hãy kiểm tra thông tin cá nhân trong bài. Mỗi lần gửi dùng hạn mức và có thể phát sinh chi phí.</p>
        <label className={styles.checkbox}><input type="checkbox" checked={consent} disabled={pending}
          onChange={e => setConsent(e.target.checked)} />
          <span>Tôi đồng ý gửi bài gốc đã lưu và mức CEFR ước lượng cho Google Gemini lần này.</span>
        </label>
        <button type="button" className={styles.secondaryButton} onClick={requestAdvice} disabled={!consent || pending}>
          {pending ? "Đang lấy gợi ý…" : "Nhận thêm gợi ý"}
        </button>
        {failed && <p role="alert">Chưa lấy được gợi ý. Bài đã lưu vẫn được giữ nguyên.</p>}
      </div>}
  </details>;
}

export function GuidancePanel({ text, guidance, disabled, onEdit, onAssess, printing, renderEssays }: {
  text: string; guidance: WritingGuidance; disabled: boolean; printing: boolean;
  renderEssays: (visible: WritingHint[], notes: Map<string, ReactNode>) => ReactNode;
  onEdit: (hint: WritingHint) => void; onAssess: () => void;
}) {
  const [group, setGroup] = useState(0);
  const [all, setAll] = useState(false);
  const groups = guidance.groups;
  const visible = all || printing ? groups.flat().sort((a,b) => a.start - b.start) : groups[group] ?? [];
  const advice = (hint: WritingHint) => <>
      <p>{hint.message}</p>
      {hint.mode === "suggest" && <details open={printing}><summary>Xem gợi ý thay từ</summary>
        <span lang="en">{hint.original} → <strong>{hint.suggestion}</strong></span></details>}
      <button className={styles.secondaryButton} type="button" disabled={disabled} data-finish onClick={() => onEdit(hint)} data-print-hide>Tự sửa trong bài</button>
  </>;
  const notes = new Map(visible.map(hint => [String(hint.start), <>
      <strong>Gợi ý luyện viết</strong>
      {hint.mode === "suggest" && <p lang="en"><mark>{hint.original}</mark></p>}
      {advice(hint)}
    </>]));
  return <>
    {renderEssays(visible, notes)}
    <section className={styles.feedback} aria-labelledby="writing-guidance">
    <div className={styles.panelHeading}>
      <h2 id="writing-guidance">Luyện viết từng bước</h2>
      <span className={styles.pill}>Đã kiểm tra {guidance.checked}/{guidance.total} câu</span>
    </div>
    {groups.length === 0 ? <p>Không có gợi ý chỉnh sửa. AI có thể bỏ sót lỗi, hãy tự kiểm tra lại bài viết.</p>
      : <p className={styles.hint}>Các góp ý dựa trên bản đã nộp. Thử tự sửa trước khi mở gợi ý và nộp lại để kiểm tra.</p>}
    {groups.length > 1 && <div className={styles.toolbar} data-print-hide>
      {!all && <>
        <button className={styles.secondaryButton} type="button" disabled={group === 0} onClick={() => setGroup(group - 1)}>Nhóm trước</button>
        <span role="status">Nhóm {group + 1}/{groups.length}</span>
        <button className={styles.secondaryButton} type="button" disabled={group === groups.length - 1} onClick={() => setGroup(group + 1)}>Nhóm tiếp</button>
      </>}
      <button className={styles.secondaryButton} type="button" onClick={() => setAll(!all)}>{all ? "Xem theo nhóm" : "Xem tất cả"}</button>
    </div>}
    {visible.map(hint => <article className={styles.practiceHint} key={hint.start} id={`writing-suggestion-${hint.start}`} tabIndex={-1}>
      <p lang="en">{hint.mode === "suggest" ? <>{text.slice(hint.start, hint.targetStart)}
        <mark>{hint.original}</mark>{text.slice(hint.targetEnd, hint.end)}</> : text.slice(hint.start, hint.end)}</p>
      {advice(hint)}
    </article>)}
    <button type="button" className={styles.secondaryButton} onClick={onAssess} disabled={disabled} data-print-hide>Chuyển sang chấm toàn bài</button>
  </section></>;
}
