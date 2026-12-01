import Link from "next/link";
import Icon from "@/components/site-icon";
import type { DailyPlan } from "./dashboard-model";
import { Panel, Skeleton } from "./dashboard-parts";
import styles from "./dashboard.module.css";

/**
 * Today's plan sized to the daily goal. Minutes are estimates for planning; the bar counts the estimates of
 * items whose activity is already recorded today, not measured study time.
 */
export function TodayPlan({ plan, loading, studiedToday }: { plan: DailyPlan; loading: boolean; studiedToday: boolean | null }) {
  const progress = Math.min(100, Math.round(100 * plan.doneMinutes / plan.goal));
  const next = plan.items.find(item => !item.done);
  return <Panel id="dashboard-today" title="Kế hoạch hôm nay" icon="check" busy={loading} className={styles.today}>
    {loading ? <Skeleton lines={3} /> : <>
      <div className={styles.planGoal}>
        <p>
          <strong>≈ {plan.plannedMinutes} phút</strong> cho {plan.items.length} việc
          · mục tiêu {plan.goal} phút/ngày{!plan.goalSet && " (mặc định)"}
          {" "}<Link href="/account#profile" prefetch={false}>{plan.goalSet ? "Đổi mục tiêu" : "Đặt mục tiêu"}</Link>
        </p>
        <div className={styles.planBar} role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress}
          aria-label={`Đã xong khoảng ${plan.doneMinutes} trên ${plan.goal} phút theo kế hoạch`}><span style={{ width: `${progress}%` }} /></div>
        <small>Đã xong ≈ {plan.doneMinutes}/{plan.goal} phút theo ước lượng của kế hoạch, không phải thời gian đo được.</small>
      </div>
      {plan.items.length === 0 || !next
        ? <div className={styles.allDone}>
          <p><strong>{plan.items.length ? "Bạn đã làm xong kế hoạch hôm nay." : "Hôm nay chưa có việc đến hạn."}</strong> Có thể luyện thêm một kỹ năng bất kỳ.</p>
          <Link className={styles.secondary} href="/writing" prefetch={false}>Mở thư viện đề viết</Link>
        </div> : null}
      {plan.items.length > 0 && <ol className={styles.plan}>
        {plan.items.map(item => <li key={item.key} data-done={item.done || undefined} data-next={item === next || undefined}>
          <span className={styles.planIcon}><Icon name={item.done ? "check" : item.icon} /></span>
          <div><h3>{item.title}{item.done && <span className={styles.srOnly}> (đã xong hôm nay)</span>}</h3>
            <p>{item.done ? "Đã có hoạt động này hôm nay." : item.detail}</p></div>
          <span className={styles.planMinutes}><Icon name="clock" />~{item.minutes} phút</span>
          <Link className={item === next ? styles.primary : styles.secondary} href={item.href} prefetch={false}>
            {item.done ? "Làm thêm" : item.cta}<Icon name="arrow" /></Link>
        </li>)}
      </ol>}
      {studiedToday === false && <p className={styles.nudge}>Làm một việc bất kỳ ở trên để giữ chuỗi ngày học.</p>}
    </>}
  </Panel>;
}
