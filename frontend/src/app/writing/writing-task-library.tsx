"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import Icon from "@/components/site-icon";
import { isWritingTaskCatalogue, taskWordGuidance, type WritingTask, type WritingTaskCatalogue } from "@/lib/writing";
import { taskPromptParts } from "@/lib/writing-practice";
import { InfoTip } from "./info-tip";
import styles from "./writing-library.module.css";

const levelBands = { Beginner: "A1–A2", Intermediate: "B1–B2", Advanced: "C1–C2" };
export const taskLevels = { Beginner: "Beginner · A1–A2", Intermediate: "Intermediate · B1–B2", Advanced: "Advanced · C1–C2" };
const difficulty = { Beginner: "Dễ", Intermediate: "Trung bình", Advanced: "Nâng cao" };
const genreLabels = new Map([
  ["An email", "Email"], ["A note", "Ghi chú"], ["A letter", "Thư"],
  ["A paragraph", "Đoạn văn"], ["Write paragraphs to answer the question", "Đoạn văn"],
  ["Write sentences to answer the questions", "Viết câu"], ["A report", "Báo cáo"], ["A review", "Bài đánh giá"],
  ["An essay", "Bài luận"], ["An opinion essay", "Bài luận nêu ý kiến"], ["An argumentative essay", "Bài luận lập luận"],
  ["An article", "Bài báo"], ["An article (for a newspaper or magazine)", "Bài báo"],
]);
const quickGenres = ["Email", "Ghi chú", "Đoạn văn", "Viết câu", "Bài luận"];
const emptyFilters = { level: "", genre: "", topic: "", search: "" } satisfies Filters;
const pageSize = 4;

type Filters = { level: WritingTask["level"] | ""; genre: string; topic: string; search: string };

function genreLabel(genre: string) {
  return genreLabels.get(genre) ?? genre;
}

function fold(text: string) {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().replace(/đ/g, "d");
}

function TaskCard({ task }: { task: WritingTask }) {
  const { intro, bullets, outro } = taskPromptParts(task.prompt);
  const preview = (intro || bullets[0] || outro).replace(/\*\*|_/gu, "");

  return <article className={styles.card}>
    <div className={styles.tags}><span>{taskLevels[task.level]}</span><span>{genreLabel(task.genre)}</span></div>
    <div className={styles.cardCopy} lang="en">
      <h3>{task.title}</h3>
      <p>{preview}</p>
    </div>
    <div className={styles.cardMeta}>
      <span title={taskWordGuidance(task)}><Icon name="file" />{taskWordGuidance(task, "compact")}</span>
      <span><Icon name="trend" />{difficulty[task.level]}</span>
    </div>
    <Link className={styles.cardLink} href={`/writing?taskId=${task.id}`} prefetch={false} aria-label={`Xem đề & viết bài: ${task.title}`}>
      Xem đề &amp; viết bài<Icon name="arrow" />
    </Link>
  </article>;
}

export default function WritingTaskLibrary({ targetLevel, notice }: { targetLevel: string | null; notice: string }) {
  const preferredLevel = targetLevel === "B1" || targetLevel === "B2" ? "Intermediate"
    : targetLevel === "C1" || targetLevel === "C2" ? "Advanced" : "Beginner";
  const [filters, setFilters] = useState<Filters>({ ...emptyFilters, level: preferredLevel });
  const [visibleCount, setVisibleCount] = useState(pageSize);
  const [catalogue, setCatalogue] = useState<WritingTaskCatalogue | null>(null);
  const [error, setError] = useState(false);
  const [retry, setRetry] = useState(0);
  const { level, genre, topic, search } = filters;

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/writing/tasks", { cache: "no-store", signal: AbortSignal.any([controller.signal, AbortSignal.timeout(12_000)]) })
      .then(async response => {
        const value: unknown = await response.json();
        if (!response.ok || !isWritingTaskCatalogue(value)) throw new Error();
        if (!controller.signal.aborted) setCatalogue(value);
      })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [retry]);

  function updateFilters(next: Partial<Filters>) {
    setFilters(current => ({ ...current, ...next }));
    setVisibleCount(pageSize);
  }

  const items = catalogue?.items ?? [];
  const genres = [...new Set(items.map(task => genreLabel(task.genre)))].sort((a, b) => a.localeCompare(b, "vi"));
  const topics = [...new Set(items.map(task => task.topic))].sort((a, b) => a.localeCompare(b, "en"));
  const query = fold(search.trim());
  const filtered = items.filter(task => (!level || task.level === level) && (!genre || genreLabel(task.genre) === genre)
    && (!topic || task.topic === topic) && fold(`${task.title} ${task.topic}`).includes(query));
  const band = level && (level === preferredLevel && targetLevel && levelBands[level].split("–").includes(targetLevel)
    ? targetLevel : levelBands[level]);

  return <div className={styles.library}>
    <nav className={styles.breadcrumb} aria-label="Đường dẫn">
      <Link href="/" className={styles.crumbLink} aria-label="Trang chủ"><Icon name="home" /></Link>
      <Icon name="chevron" /><Link href="/courses" className={styles.crumbLink}>Khóa học</Link>
      <Icon name="chevron" /><span aria-current="page">Luyện viết</span>
    </nav>
    <header className={styles.hero}>
      <div className={styles.heroContent}>
        <span className={styles.heroIcon}><Icon name="writing" /></span>
        <div>
          {band && <span className={styles.heroLevel}>Writing · {band}</span>}
          <h1>Thư viện đề luyện viết</h1>
          <p>Chọn đề theo trình độ, dạng bài hoặc chủ đề.</p>
        </div>
      </div>
      <div className={styles.heroArt} aria-hidden="true" />
    </header>
    {notice && <p role="alert" className={styles.message}>{notice}</p>}

    <section aria-labelledby="task-library-heading">
      <div className={styles.filterPanel}>
        <div className={styles.filterHeader}>
          <h2 id="task-library-heading">Đề luyện viết<InfoTip kind="help" label="Chọn đề thế nào?">
            <span>Chưa rõ trình độ? Bắt đầu từ nhóm Beginner và chọn đề bạn hiểu. Nhóm đề chỉ gợi ý độ khó.</span>
            <span>Đề lấy từ Write &amp; Improve, dùng cục bộ cho nghiên cứu. Danh sách ý cần viết do máy diễn giải, chưa được chuyên gia kiểm định.</span>
          </InfoTip></h2>
          {genres.length > 0 && <div className={styles.genreFilters} role="group" aria-label="Lọc nhanh theo dạng bài">
            {["", ...quickGenres.filter(value => genres.includes(value))].map(value =>
              <button key={value} type="button" className={styles.genreChip} aria-pressed={genre === value} onClick={() => updateFilters({ genre: value })}>
                {value || "Tất cả"}
              </button>)}
          </div>}
          <Link className={styles.customLink} href="/writing?custom=1" prefetch={false}><Icon name="plus" />Viết theo đề riêng</Link>
        </div>

        <div className={styles.filters}>
          <label>Trình độ<span className={styles.selectField}>
            <select value={level} onChange={event => updateFilters({ level: event.target.value as Filters["level"] })}>
              <option value="">Tất cả trình độ</option>
              {Object.entries(taskLevels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select><Icon name="chevron" />
          </span></label>
          <label>Dạng bài<span className={styles.selectField}>
            <select value={genre} onChange={event => updateFilters({ genre: event.target.value })}>
              <option value="">Tất cả dạng bài</option>
              {genres.map(value => <option key={value}>{value}</option>)}
            </select><Icon name="chevron" />
          </span></label>
          <label>Chủ đề<span className={styles.selectField}>
            <select value={topic} onChange={event => updateFilters({ topic: event.target.value })}>
              <option value="">Tất cả chủ đề</option>
              {topics.map(value => <option key={value}>{value}</option>)}
            </select><Icon name="chevron" />
          </span></label>
          <label className={styles.searchField}><span className={styles.srOnly}>Tìm đề</span><Icon name="search" />
            <input type="search" value={search} onChange={event => updateFilters({ search: event.target.value })} placeholder="Tìm đề…" />
          </label>
        </div>
      </div>
      {error && <div role="alert" className={styles.message}>
        <p>Chưa tải được thư viện đề. Nháp và bài đã lưu vẫn được giữ.</p>
        <button type="button" className={styles.moreButton} onClick={() => { setError(false); setRetry(value => value + 1); }}>Thử tải lại</button>
      </div>}
      {!catalogue && !error && <p className={styles.message} role="status">Đang tải thư viện đề…</p>}
      {catalogue && <>
        {filtered.length === 0 ? <div className={styles.message}>
          <p role="status">Không có đề phù hợp.</p>
          <button type="button" className={styles.moreButton} onClick={() => updateFilters(emptyFilters)}>Xóa bộ lọc</button>
        </div> : <div className={styles.cards}>{filtered.slice(0, visibleCount).map(task => <TaskCard key={task.id} task={task} />)}</div>}
        <div className={styles.resultsFooter}>
          <p role="status">{filtered.length > 0 ? `Hiển thị ${Math.min(visibleCount, filtered.length)}/${filtered.length} đề` : `Thư viện có ${items.length} đề`}</p>
          {visibleCount < filtered.length && <button type="button" className={styles.moreButton} onClick={() => setVisibleCount(value => value + pageSize)}>Xem thêm đề<Icon name="chevron" /></button>}
        </div>
      </>}
    </section>
  </div>;
}
