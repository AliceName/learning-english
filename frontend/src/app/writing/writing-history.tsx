"use client";
import { useEffect, useRef, useState } from "react";
import { isWritingHistory, isWritingPractices, isWritingSummary, type WritingHistory, type WritingPractices, type WritingSummary } from "@/lib/writing-capabilities";
import { CefrProgressChart } from "./writing-practice-panels";
import Icon from "@/components/site-icon";
import { InfoTip } from "./info-tip";
import styles from "./writing.module.css";

function savedTime(value: string) {
  const date = new Date(value);
  return value.startsWith("0001-") || Number.isNaN(date.getTime()) ? "Chưa có thời gian lưu" : date.toLocaleString("vi-VN");
}

export default function WritingHistoryPanel({ authenticated, submissionId, practiceRootId, taskId = null, taskTitle = null, onCompare, onNavigate }: {
  authenticated: boolean; submissionId: number | null; practiceRootId?: number; onCompare: (id: number) => void; onNavigate: () => void;
  /** On a task page, list only this task's rounds by default. */
  taskId?: string | null; taskTitle?: string | null;
}) {
  const [onlyThisTask, setOnlyThisTask] = useState(true);
  const [confirmDelete, setConfirmDelete] = useState<number | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [notice, setNotice] = useState("");
  const [practices, setPractices] = useState<WritingPractices>({ items: [], nextBeforeId: null });
  const [history, setHistory] = useState<WritingHistory>({ items: [], nextBeforeId: null });
  const [selectedRoot, setSelectedRoot] = useState<number | null | undefined>();
  const root = selectedRoot === undefined ? practiceRootId : selectedRoot;
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [summary, setSummary] = useState<WritingSummary | null>(null);
  const generation = useRef(0);
  const paging = useRef<AbortController | null>(null);
  const filtered = Boolean(taskId) && onlyThisTask;
  const url = root ? "/api/writing/submissions?limit=10&practiceRootId=" + root
    : "/api/writing/practices?limit=10" + (filtered ? "&taskId=" + taskId : "");
  useEffect(() => {
    if (!authenticated) return;
    const version = ++generation.current;
    paging.current?.abort();
    const controller = new AbortController();
    fetch(url, { cache: "no-store", signal: controller.signal }).then(async response => {
      const value: unknown = await response.json();
      if (!response.ok || !(root ? isWritingHistory(value) : isWritingPractices(value))) throw new Error();
      if (controller.signal.aborted || version !== generation.current) return;
      if (root) setHistory(value as WritingHistory); else setPractices(value as WritingPractices);
      setError(""); setLoading(false);
    }).catch(() => { if (!controller.signal.aborted) setError("Chưa tải được lịch sử. Bài đang soạn vẫn được giữ."); });
    return () => { controller.abort(); paging.current?.abort(); generation.current = version + 1; };
  }, [authenticated, submissionId, refresh, root, url]);
  useEffect(() => {
    if (!authenticated) return;
    const controller = new AbortController();
    fetch("/api/writing/summary", { cache: "no-store", signal: controller.signal }).then(async response => {
      const value: unknown = await response.json();
      if (response.ok && isWritingSummary(value)) setSummary(value);
    }).catch(() => { /* The list below still works without the totals. */ });
    return () => controller.abort();
  }, [authenticated, submissionId, refresh, notice]);
  const cursor = root ? history.nextBeforeId : practices.nextBeforeId;
  async function more() {
    if (!cursor || loading) return;
    const version = generation.current, controller = new AbortController();
    paging.current?.abort(); paging.current = controller; setLoading(true); setError("");
    try {
      const response = await fetch(url + "&beforeId=" + cursor, { cache: "no-store", signal: controller.signal });
      const value: unknown = await response.json();
      if (controller.signal.aborted || version !== generation.current) return;
      if (!response.ok || !(root ? isWritingHistory(value) : isWritingPractices(value))) throw new Error();
      if (root) { const page = value as WritingHistory; setHistory(old => ({ items: [...old.items, ...page.items.filter(i => !old.items.some(o => o.submissionId === i.submissionId))], nextBeforeId: page.nextBeforeId })); }
      else { const page = value as WritingPractices; setPractices(old => ({ items: [...old.items, ...page.items.filter(i => !old.items.some(o => o.practiceRootId === i.practiceRootId))], nextBeforeId: page.nextBeforeId })); }
    } catch { if (!controller.signal.aborted && version === generation.current) setError("Chưa tải được các bài tiếp theo. Hãy thử lại."); }
    finally { if (!controller.signal.aborted && version === generation.current) setLoading(false); }
  }
  async function removePractice(rootId: number) {
    setDeleting(true); setError(""); setNotice("");
    try {
      const response = await fetch(`/api/writing/practices/${rootId}`, { method: "DELETE", cache: "no-store" });
      const value = await response.json().catch(() => null) as { deletedSubmissions?: number; title?: string; detail?: string } | null;
      if (!response.ok) throw new Error(value?.detail || value?.title || "Chưa xóa được lượt luyện.");
      setPractices(old => ({ ...old, items: old.items.filter(item => item.practiceRootId !== rootId) }));
      setNotice(`Đã xóa lượt #${rootId} (${value?.deletedSubmissions ?? 0} bài).`);
      setConfirmDelete(null);
    } catch (problem) { setError(problem instanceof Error ? problem.message : "Chưa xóa được lượt luyện."); }
    finally { setDeleting(false); }
  }
  if (!authenticated) return null;
  // Reopen from the server even if an earlier URL is still cached in the client router.
  return <section className={styles.history} aria-labelledby="writing-history-heading">
    <div className={styles.historyTools}>
    <h2 id="writing-history-heading"><Icon name="clock" /> {root ? "Các phiên bản của lượt #" + root : filtered ? "Lượt luyện của đề này" : "Lượt luyện đã lưu"}<InfoTip kind="help" label="Cách viết tiếp từ bài cũ">Mở một phiên bản rồi chọn “Tiếp tục từ phiên bản này” để soạn bản nháp từ bài đã lưu.</InfoTip></h2>
    {!root && taskId && <p className={styles.hint}>{filtered ? `Chỉ hiện các lượt của đề “${taskTitle ?? "này"}”.` : "Đang hiện lượt luyện của mọi đề."}{" "}
      <button type="button" onClick={() => { setOnlyThisTask(value => !value); setError(""); setNotice(""); }}>{filtered ? "Xem tất cả lượt luyện" : "Chỉ đề này"}</button></p>}
    {!root && summary && summary.rounds > 0 && <PracticeTotals summary={summary} />}
    {notice && <p className={styles.hint} role="status">{notice}</p>}
    {root && <button type="button" onClick={() => { setSelectedRoot(null); setError(""); }}>Tất cả lượt luyện</button>}
    {error && <p className={styles.error} role="alert">{error} <button type="button" onClick={() => setRefresh(n => n + 1)}>Tải lại</button></p>}
    {root && <CefrProgressChart items={history.items} />}
    </div>
    <div className={styles.timeline}>
    <h3><Icon name={root ? "writing" : "book"} /> {root ? "Lịch sử phiên bản" : "Lịch sử luyện viết"}</h3>
    <ul>{root ? history.items.map((i, index) => <li key={i.submissionId} aria-current={i.submissionId === submissionId ? "true" : undefined}>
      <div><strong>{i.versionNumber ? `Phiên bản ${i.versionNumber}` : `Bài #${i.submissionId}`}</strong>
        {index === 0 && <span className={styles.pill}>Mới nhất</span>}
        {i.submissionId === submissionId && <span className={styles.pill}>Đang xem</span>}
        <p>{i.topic || "Đề riêng"} · Ước lượng {i.cefrLevel || "chưa có"} · Mục tiêu {i.targetRecorded ? i.targetCefr ?? "chưa đặt" : "chưa được ghi"}</p>
        <small>{savedTime(i.createdAt)}{i.parentSubmissionId
          ? ` · Từ ${i.parentVersionNumber ? `phiên bản ${i.parentVersionNumber}` : `bài #${i.parentSubmissionId}`}` : ""}</small>
        <p lang="en" className={styles.historyPreview}>{i.preview}</p></div>
      <div className={styles.editActions}><a href={"/writing?submissionId=" + i.submissionId} onClick={onNavigate}><Icon name="eye" /> {i.versionNumber ? `Mở phiên bản ${i.versionNumber}` : `Mở bài #${i.submissionId}`}</a>
        {submissionId !== null && submissionId !== i.submissionId && <button type="button" onClick={() => onCompare(i.submissionId)}>Đối chiếu</button>}</div>
    </li>) : practices.items.map(i => <li key={i.practiceRootId}><div><strong>Lượt #{i.practiceRootId} · {i.submissionCount} lần nộp</strong><p>{i.topic || "Đề riêng"}</p><small>Mới nhất: {i.cefrLevel} · {savedTime(i.createdAt)}</small></div>
      <div className={styles.editActions}><a href={"/writing?submissionId=" + i.latestSubmissionId} onClick={onNavigate}>Tiếp tục lượt #{i.practiceRootId}</a><button type="button" onClick={() => { setHistory({ items: [], nextBeforeId: null }); setSelectedRoot(i.practiceRootId); setError(""); }}>Xem các phiên bản</button>
        {i.practiceRootId !== practiceRootId && <button type="button" className={styles.dangerButton} disabled={deleting}
          aria-expanded={confirmDelete === i.practiceRootId} onClick={() => setConfirmDelete(i.practiceRootId)}>Xóa lượt #{i.practiceRootId}</button>}</div>
      {confirmDelete === i.practiceRootId && <div className={styles.confirmDelete} role="alertdialog" aria-label={`Xác nhận xóa lượt #${i.practiceRootId}`}>
        <p>Xóa vĩnh viễn lượt #{i.practiceRootId} và cả {i.submissionCount} bài đã nộp trong lượt? Không thể hoàn tác. Thẻ từ vựng đã lưu vẫn được giữ.</p>
        <div className={styles.editActions}><button type="button" className={styles.dangerButton} disabled={deleting} onClick={() => void removePractice(i.practiceRootId)}>{deleting ? "Đang xóa…" : "Xóa vĩnh viễn"}</button>
          <button type="button" disabled={deleting} onClick={() => setConfirmDelete(null)}>Hủy</button></div>
      </div>}</li>)}</ul>
    {!error && (root ? history.items.length : practices.items.length) === 0 && <p className={styles.hint}>Chưa có bài trong danh sách này.</p>}
    {cursor && <button type="button" disabled={loading} onClick={more}>{loading ? "Đang tải…" : "Xem thêm"}</button>}
    </div>
  </section>;
}

/** Practice done, not a score: rounds, submissions, rounds revised at least once, library tasks tried. */
function PracticeTotals({ summary }: { summary: WritingSummary }) {
  const items = [
    { label: "Lượt luyện", value: summary.rounds },
    { label: "Bài đã nộp", value: summary.submissions },
    { label: "Lượt có sửa lại", value: summary.revisedRounds, note: `${Math.round(100 * summary.revisedRounds / summary.rounds)}% số lượt` },
    { label: "Đề đã luyện", value: summary.tasks, note: "trong thư viện" },
  ];
  return <div className={styles.practiceTotals}>
    <dl>{items.map(item => <div key={item.label}><dt>{item.label}</dt><dd>{item.value}</dd>{item.note && <small>{item.note}</small>}</div>)}</dl>
    {summary.lastSubmittedAt && <p className={styles.hint}>Lần nộp gần nhất: {savedTime(summary.lastSubmittedAt)}
      <InfoTip label="Các số này tính thế nào?">Đếm mọi bài bạn đã nộp, kể cả lượt không có trong danh sách đang lọc. “Lượt có sửa lại” là lượt có từ hai phiên bản trở lên: viết lại sau khi xem góp ý là cách tiến bộ rõ nhất.</InfoTip></p>}
  </div>;
}
