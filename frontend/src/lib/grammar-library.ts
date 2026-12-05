// The LEWA grammar library: one published system course, mastery derived from grammar attempts.
// Backend: GET api/v1/grammar-library (GrammarLibraryService). Content: backend/course-data/grammar-library-*.json.

export type GrammarMastery = "new" | "familiar" | "known" | "mastered";
export type GrammarLibraryPoint = {
  lessonId: number; title: string; level: string | null; topic: string; tags: string[];
  questionCount: number; mastery: GrammarMastery; attempts: number; bestScore: number | null; lastAttemptAt: string | null;
};
export type GrammarLibrary = { courseId: number | null; points: GrammarLibraryPoint[] };

export const masteryLabels: Record<GrammarMastery, string> = {
  new: "Chưa học", familiar: "Làm quen", known: "Đã nắm", mastered: "Thuần thục",
};
export const masteryRules: Record<GrammarMastery, string> = {
  new: "chưa làm bài nào", familiar: "đã làm ít nhất một lượt", known: "điểm cao nhất từ 80",
  mastered: "từ 90 điểm ở hai ngày khác nhau",
};

/** Writing "Nên làm tiếp" groups that a grammar point can teach, keyed like stepGroups in writing-practice.ts. */
export const grammarFocus: Record<string, { label: string; categories: string[] }> = {
  sva: { label: "Hòa hợp chủ ngữ – động từ", categories: ["VERB:SVA"] },
  tense: { label: "Thì của động từ", categories: ["VERB:TENSE", "VERB:INFL"] },
  form: { label: "Dạng động từ", categories: ["VERB:FORM"] },
  number: { label: "Danh từ số ít / số nhiều", categories: ["NOUN:NUM", "NOUN:INFL"] },
  article: { label: "Mạo từ", categories: ["ARTICLE", "DET"] },
  prep: { label: "Giới từ", categories: ["PREP", "PART"] },
};

/** Library questions are tagged with ERRANT error codes; learners see these names instead of the codes. */
const tagNames: Record<string, string> = {
  "VERB:SVA": "Hòa hợp chủ ngữ – động từ", "VERB:TENSE": "Thì động từ", "VERB:FORM": "Dạng động từ",
  "VERB:INFL": "Động từ bất quy tắc", VERB: "Động từ", "NOUN:NUM": "Số ít / số nhiều", "NOUN:INFL": "Số nhiều bất quy tắc",
  ARTICLE: "Mạo từ", DET: "Từ hạn định", PREP: "Giới từ", PART: "Tiểu từ", "ADJ:FORM": "So sánh tính từ", ADJ: "Tính từ",
  PRON: "Đại từ", CONJ: "Liên từ", WO: "Trật tự từ",
};

/** "VERB:SVA, VERB:TENSE" → "Hòa hợp chủ ngữ – động từ · Thì động từ"; a free-text tag is shown as written. */
export function tagLabel(tag: string) {
  const parts = tag.split(",").map(part => part.trim()).filter(Boolean);
  if (!parts.length || !parts.every(part => Object.hasOwn(tagNames, part))) return tag;
  return [...new Set(parts.map(part => tagNames[part]))].join(" · ");
}

export const LIBRARY_LEVELS =["A1", "A2", "B1", "B2", "C1", "C2"] as const;

export function isGrammarLibrary(value: unknown): value is GrammarLibrary {
  if (!value || typeof value !== "object") return false;
  const data = value as Partial<GrammarLibrary>;
  return (data.courseId === null || Number.isInteger(data.courseId)) && Array.isArray(data.points) && data.points.every(point =>
    point && Number.isInteger(point.lessonId) && typeof point.title === "string" && Array.isArray(point.tags) &&
    Object.hasOwn(masteryLabels, point.mastery) && Number.isInteger(point.attempts));
}

/** Points of one level (or all) that teach the given Writing error group, library order kept. */
export function filterPoints(points: readonly GrammarLibraryPoint[], level: string | null, focus: string | null) {
  const categories = focus ? grammarFocus[focus]?.categories ?? [] : null;
  return points.filter(point => (!level || point.level === level) &&
    (!categories || point.tags.some(tag => categories.includes(tag))));
}

export function masteryCounts(points: readonly GrammarLibraryPoint[]) {
  const counts: Record<GrammarMastery, number> = { new: 0, familiar: 0, known: 0, mastered: 0 };
  for (const point of points) counts[point.mastery]++;
  return counts;
}

/** What to study next: the first point not yet known, preferring one already started. */
export function nextPoint(points: readonly GrammarLibraryPoint[]) {
  return points.find(point => point.mastery === "familiar") ?? points.find(point => point.mastery === "new") ?? null;
}
