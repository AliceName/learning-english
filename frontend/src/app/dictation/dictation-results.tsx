import type { Ref } from "react";
import Icon from "@/components/site-icon";
import { ResultIllustration } from "@/components/translation-practice/translation-artwork";
import type { DictationCheck, DictationLevel, DictationLevelProgress } from "@/lib/dictation";
import styles from "./dictation.module.css";

const statusLabel = { correct: "Đúng", wrong: "Sai", missing: "Thiếu" } as const;

export function SentenceResults({ result, sentence, saveFailed, feedback }: {
  result?: DictationCheck;
  sentence: string;
  saveFailed?: boolean;
  feedback: Ref<HTMLDivElement>;
}) {
  return <section className={`${styles.card} ${styles.results}`} aria-labelledby="dictation-results">
    <h2 id="dictation-results" className={styles.ribbon}><Icon name="trend" />Kết quả &amp; gợi ý</h2>
    {!result ? <div className={styles.empty}>
      <ResultIllustration />
      <p>Kết quả và gợi ý chi tiết sẽ hiển thị sau khi bạn kiểm tra đáp án.</p>
    </div> : <div className={styles.feedback} role="status" tabIndex={-1} ref={feedback}>
      <p className={styles.score}>
        {result.perfect && <span><Icon name="check" />Chính xác!</span>}
        <strong>Đúng {result.correct}/{result.total} từ</strong>
      </p>
      <div className={styles.legend}>
        {Object.entries(statusLabel).map(([key, label]) => <span key={key} data-status={key}>{label}</span>)}
      </div>
      <p className={styles.tokens} lang="en">
        {result.tokens.map((token, position) => <span key={position} data-status={token.status}
          title={token.status === "wrong" ? `Bạn gõ: ${token.typed}` : statusLabel[token.status]}>
          {token.status === "wrong" && <del>{token.typed}</del>}{token.text}
          <span lang="vi" className={styles.srOnly}> ({statusLabel[token.status]})</span>
        </span>)}
      </p>
      {result.extra.length > 0 && <p className={styles.extra}>Từ thừa: <span lang="en">{result.extra.join(", ")}</span></p>}
      <div className={styles.sentence}>
        <h3>Câu chính xác</h3>
        <p lang="en">{sentence}</p>
      </div>
      {saveFailed && <p className={styles.error}>Chưa lưu được kết quả câu này vào tiến độ.</p>}
    </div>}
  </section>;
}

export function RoundSummary({ level, perfect, total, progress, onPrevious, onRestart }: {
  level: DictationLevel;
  perfect: number;
  total: number;
  progress?: DictationLevelProgress;
  onPrevious: () => void;
  onRestart: () => void;
}) {
  return <div className={styles.summary}>
    <div className={styles.stats}>
      <div>
        <h3>Kết quả lượt luyện · {level}</h3>
        <p><strong>{perfect}/{total}</strong> câu đúng hoàn toàn</p>
      </div>
      {progress && <div>
        <h3>Tiến độ tích lũy · {level}</h3>
        <p><strong>{progress.practised}/{progress.available}</strong> câu đã luyện</p>
        <progress aria-label={`Số câu đã luyện cấp ${level}`} value={progress.practised} max={progress.available} />
        <p>Đúng hoàn toàn {progress.perfect} câu</p>
      </div>}
    </div>
    <p><Icon name="bulb" />Lượt sau ưu tiên câu bạn chưa gặp hoặc chưa đúng hết.</p>
    <div className={styles.actions}>
      <button type="button" className={styles.secondary} onClick={onPrevious}><Icon name="arrow" className={styles.back} />Câu trước</button>
      <button type="button" className={styles.primary} onClick={onRestart}><Icon name="replay" />Luyện 10 câu mới</button>
    </div>
  </div>;
}
