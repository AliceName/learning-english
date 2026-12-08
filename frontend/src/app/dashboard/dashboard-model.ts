import type { Deck } from "@/lib/flashcards";
import { DAY_MS, VIETNAM_OFFSET, type LearningCalendar } from "@/lib/learning-activity";
import type { SiteIconName } from "@/components/site-icon";
import type { NextStep } from "@/lib/writing-practice";
import type { WritingData } from "./use-dashboard-data";

const weekdays = ["CN", "T2", "T3", "T4", "T5", "T6", "T7"];

export type PlanItem = {
  key: string; icon: SiteIconName; title: string; detail: string; href: string; cta: string;
  /** Estimated minutes; `done` when today's activity log already has `activity`. */
  minutes: number; done: boolean; activity?: LearningCalendar["days"][number]["activities"][number];
};
export type Day = { date: string; label: string; today: boolean; activities: LearningCalendar["days"][number]["activities"] };

export function greetingNow() {
  const hour = new Date(Date.now() + VIETNAM_OFFSET).getUTCHours();
  return hour < 11 ? "Chào buổi sáng" : hour < 18 ? "Chào buổi chiều" : "Chào buổi tối";
}

/** The last seven days (Vietnam time) ending today, with the activities recorded on each. */
export function lastSevenDays(calendar: LearningCalendar): Day[] {
  const byDate = new Map(calendar.days.map(day => [day.date, day.activities]));
  const today = Date.parse(`${calendar.today}T00:00:00Z`);
  return Array.from({ length: 7 }, (_, index) => {
    const time = today - (6 - index) * DAY_MS;
    const date = new Date(time).toISOString().slice(0, 10);
    return { date, today: index === 6, label: weekdays[new Date(time).getUTCDay()], activities: byDate.get(date) ?? [] };
  });
}

/**
 * Sentences with suggestions in the latest round, first version → latest version. Both versions are the
 * same essay, so a drop reflects the learner's revisions, unlike CEFR, which moves with each task.
 */
export function revisionChange(writing: WritingData): { value: string; unit: string; note: string } {
  const round = writing.rounds[0];
  const first = writing.firstVersion, latest = writing.latest;
  if (!round) return { value: "—", unit: "", note: "Nộp bài đầu tiên để bắt đầu" };
  if (!latest || !first) return { value: "—", unit: "", note: "Chưa tải được chi tiết bài" };
  if (latest.correctedText === null || first.correctedText === null)
    return { value: "—", unit: "", note: "Bài nộp không bật gợi ý sửa lỗi" };
  if (round.submissionCount < 2 || first.submissionId === latest.submissionId)
    return { value: String(latest.errors.length), unit: " câu cần xem", note: "Nộp bản sửa để thấy số này giảm" };
  const before = first.errors.length, after = latest.errors.length;
  return { value: `${before} → ${after}`, unit: " câu", note: after < before ? `Bớt ${before - after} câu có gợi ý sau ${round.submissionCount} bản`
    : after === before ? `Chưa giảm sau ${round.submissionCount} bản` : `Tăng ${after - before} câu ở bản mới; bài dài hơn cũng có thể có thêm gợi ý` };
}

/** Minutes per day when the learner has not set a goal in their profile. */
export const DEFAULT_DAILY_GOAL = 20;
/** About fifteen seconds per card in a review session. */
const CARDS_PER_MINUTE = 4;

export type PlanPrefs = { dailyGoalMinutes: number | null; preferredSkill: string | null };
export type DailyPlan = {
  items: PlanItem[];
  /** Minutes per day the plan aims at; `goalSet` is false when the default is used. */
  goal: number; goalSet: boolean;
  /** Sums of the items' estimates. They are planning figures, not measured study time. */
  plannedMinutes: number; doneMinutes: number;
};
type Activity = LearningCalendar["days"][number]["activities"][number];

// The profile's preferred skill (other than writing, which has its own items) becomes one practice item.
const skillItems: Record<string, Omit<PlanItem, "key" | "done">> = {
  speaking: { icon: "mic", title: "Luyện nói một bài", detail: "Kỹ năng bạn chọn ưu tiên trong hồ sơ.", href: "/speaking", cta: "Luyện nói", minutes: 10, activity: "speaking" },
  listening: { icon: "headphones", title: "Học một bài nghe", detail: "Kỹ năng bạn chọn ưu tiên trong hồ sơ. Chọn bài nghe trong khóa học.", href: "/courses", cta: "Mở khóa học", minutes: 15, activity: "listening" },
  reading: { icon: "book", title: "Học một bài đọc", detail: "Kỹ năng bạn chọn ưu tiên trong hồ sơ. Chọn bài đọc trong khóa học.", href: "/courses", cta: "Mở khóa học", minutes: 15, activity: "reading" },
  grammar: { icon: "check", title: "Gõ câu theo ngữ pháp", detail: "Kỹ năng bạn chọn ưu tiên trong hồ sơ. Gõ lại câu mẫu của một điểm ngữ pháp.", href: "/grammar/go-cau", cta: "Gõ câu", minutes: 10, activity: "grammar" },
};

/**
 * Today's plan, sized to the learner's daily goal and built only from recorded data: cards due, the latest
 * essay's next steps, whether they wrote this week, the preferred skill and what was already done today.
 * An item counts as done when today's activity log has its kind; minutes are estimates, never measured time.
 */
export function todayPlan(decks: Deck[] | null, writing: WritingData | null, steps: NextStep[], prefs: PlanPrefs,
  today: readonly Activity[] = [], now = Date.now()): DailyPlan {
  const goal = prefs.dailyGoalMinutes && prefs.dailyGoalMinutes > 0 ? prefs.dailyGoalMinutes : DEFAULT_DAILY_GOAL;
  const studied = new Set(today);
  const candidates: PlanItem[] = [];
  const due = decks?.reduce((sum, deck) => sum + deck.dueCount, 0) ?? 0;
  if (due > 0) {
    // Never plan more cards than about a third of the day's goal; the rest stay due for later days.
    const cards = Math.min(due, Math.max(CARDS_PER_MINUTE * 3, Math.round(goal / 3) * CARDS_PER_MINUTE));
    candidates.push({ key: "cards", icon: "cards", href: "/flashcards", cta: "Ôn ngay", activity: "flashcards", done: false,
      minutes: Math.max(2, Math.ceil(cards / CARDS_PER_MINUTE)),
      title: cards < due ? `Ôn ${cards} trong ${due} thẻ đến lịch` : `Ôn ${due} thẻ đến lịch`,
      detail: "Ôn đúng hạn giúp nhớ lâu hơn học dồn." });
  } else if (studied.has("flashcards")) {
    candidates.push({ key: "cards", icon: "cards", href: "/flashcards", cta: "Mở Flashcards", activity: "flashcards", done: true, minutes: 5,
      title: "Ôn thẻ đến lịch", detail: "Đã ôn hết thẻ đến lịch hôm nay." });
  }
  const round = writing?.rounds[0];
  const wroteToday = studied.has("writing");
  if (round && steps.length > 0) candidates.push({ key: "revise", icon: "writing", href: `/writing?submissionId=${round.latestSubmissionId}`,
    cta: "Sửa tiếp", activity: "writing", done: wroteToday, minutes: 10,
    title: `Sửa tiếp bài “${writing?.latest?.task?.title ?? round.topic ?? `Lượt #${round.practiceRootId}`}”`,
    detail: `Bắt đầu với: ${steps[0].title.toLowerCase()}.` });
  const wroteThisWeek = round ? now - Date.parse(round.createdAt) < 7 * DAY_MS : false;
  const write: PlanItem = { key: "write", icon: "writing", href: "/writing", cta: "Chọn đề",
    activity: "writing", done: wroteToday && !(round && steps.length > 0), minutes: 20,
    title: round ? "Viết một bài mới" : "Viết bài đầu tiên",
    detail: round ? wroteThisWeek ? "Chọn một đề mới trong thư viện để luyện thêm." : "Tuần này bạn chưa có lượt luyện viết nào."
      : "Chọn một đề trong thư viện và nhận gợi ý sửa lỗi." };
  // A new essay comes early when none was written this week; otherwise it only fills the rest of the goal.
  if (!wroteThisWeek) candidates.push(write);
  const skill = prefs.preferredSkill ? skillItems[prefs.preferredSkill] : undefined;
  if (skill) candidates.push({ ...skill, key: `skill-${prefs.preferredSkill}`, done: studied.has(skill.activity!) });
  if (decks && !decks.some(deck => deck.canEdit && !deck.isAdminDeck)) candidates.push({ key: "deck", icon: "plus", href: "/flashcards",
    cta: "Tạo bộ thẻ", done: false, minutes: 2, title: "Tạo bộ thẻ đầu tiên", detail: "Lưu từ mới từ bài viết vào bộ thẻ để ôn lại." });
  // Fillers so the plan reaches the goal even when nothing is due.
  if (wroteThisWeek) candidates.push(write);
  if (prefs.preferredSkill !== "speaking") candidates.push({ ...skillItems.speaking, key: "practice-speaking",
    detail: "Luyện thêm cho đủ mục tiêu hôm nay.", done: studied.has("speaking") });

  // Take items in priority order until the goal is covered (at least one, at most four).
  const items: PlanItem[] = [];
  let planned = 0;
  for (const item of candidates) {
    if (items.length === 4 || (items.length > 0 && planned >= goal)) break;
    items.push(item); planned += item.minutes;
  }
  return { items, goal, goalSet: goal === prefs.dailyGoalMinutes, plannedMinutes: planned,
    doneMinutes: items.filter(item => item.done).reduce((sum, item) => sum + item.minutes, 0) };
}
