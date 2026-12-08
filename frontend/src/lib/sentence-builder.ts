/** "Gõ câu theo ngữ pháp": types, validators and labels shared by the overview and the practice page. */
export const SB_DIFFICULTIES = ["basic", "intermediate", "advanced"] as const;
export type SbDifficulty = (typeof SB_DIFFICULTIES)[number];
export const SB_MODES = ["meaning", "listen", "speak"] as const;
export type SbMode = (typeof SB_MODES)[number];

export const difficultyLabels: Record<SbDifficulty, { label: string; detail: string }> = {
  basic: { label: "Cơ bản", detail: "Từ vựng → cụm từ → câu hoàn chỉnh" },
  intermediate: { label: "Trung cấp", detail: "Từ vựng → câu hoàn chỉnh" },
  advanced: { label: "Nâng cao", detail: "Chỉ câu hoàn chỉnh · tính vào mức thành thạo" },
};
export const modeLabels: Record<SbMode, { label: string; detail: string }> = {
  meaning: { label: "Có nghĩa", detail: "Xem nghĩa tiếng Việt, nghe rồi gõ" },
  listen: { label: "Nghe rồi viết", detail: "Ẩn nghĩa, chỉ nghe rồi gõ" },
  speak: { label: "Nghe rồi nói", detail: "Ẩn nghĩa, nghe rồi đọc lại; chấm từng âm" },
};
export const posLabels: Record<string, string> = {
  noun: "Danh từ", pronoun: "Đại từ", verb: "Động từ", auxiliary: "Trợ động từ", modal: "Động từ khuyết thiếu",
  adjective: "Tính từ", adverb: "Trạng từ", preposition: "Giới từ", determiner: "Hạn định từ", conjunction: "Liên từ",
  numeral: "Số từ", interjection: "Thán từ", particle: "Tiểu từ", other: "Khác",
};
export const roleLabels: Record<string, string> = {
  subject: "Chủ ngữ", verb: "Cụm động từ", object: "Tân ngữ", complement: "Bổ ngữ", adverbial: "Trạng ngữ",
  connector: "Từ nối", question: "Từ để hỏi",
};
export const tierLabels = { word: "Từ vựng", chunk: "Cụm từ", sentence: "Câu" } as const;

export type SbProgress = { done: number; total: number };
export type SbLessonSummary = { key: string; title: string; summary: string; review: boolean; status: string; sentences: number;
  progress: Record<SbDifficulty, SbProgress> };
export type SbPoint = { key: string; title: string; level: string; grammarLessonId: number | null; grammarCourseId: number | null;
  lessons: SbLessonSummary[] };
export type SbToken = { text: string; pos: string; ipa: string | null };
export type SbItem = { id: string; tier: "word" | "chunk" | "sentence"; prompt: string; answer: string; slots: number; audioId: string;
  voices: ("us" | "gb")[]; tokens: SbToken[]; chunks: { text: string; vi: string; role: string }[]; note: string | null; done: boolean };
export type SbLessonView = { point: SbPoint; lesson: SbLessonSummary; difficulty: SbDifficulty; items: SbItem[]; resumeIndex: number };
export type SbGrade = { correct: number; total: number; perfect: boolean; answer: string };
export type SbSummary = { items: number; completed: number; firstTry: number; score: number; missed: string[]; countedForMastery: boolean };

const isObject = (value: unknown): value is Record<string, unknown> => !!value && typeof value === "object" && !Array.isArray(value);
const isCount = (value: unknown) => Number.isInteger(value) && (value as number) >= 0;
const isProgress = (value: unknown) => isObject(value) && SB_DIFFICULTIES.every(key => isObject(value[key]) && isCount(value[key].done) && isCount(value[key].total));

export function isSbLessonSummary(value: unknown): value is SbLessonSummary {
  return isObject(value) && typeof value.key === "string" && typeof value.title === "string" && typeof value.summary === "string"
    && typeof value.review === "boolean" && isCount(value.sentences) && isProgress(value.progress);
}

export function isSbPoint(value: unknown): value is SbPoint {
  return isObject(value) && typeof value.key === "string" && typeof value.title === "string" && typeof value.level === "string"
    && (value.grammarLessonId === null || Number.isInteger(value.grammarLessonId))
    && (value.grammarCourseId === null || Number.isInteger(value.grammarCourseId))
    && Array.isArray(value.lessons) && value.lessons.every(isSbLessonSummary);
}

export const isSbPoints = (value: unknown): value is SbPoint[] => Array.isArray(value) && value.length <= 100 && value.every(isSbPoint);

const isToken = (value: unknown) => isObject(value) && typeof value.text === "string" && typeof value.pos === "string"
  && (value.ipa === null || typeof value.ipa === "string");

export function isSbItem(value: unknown): value is SbItem {
  return isObject(value) && /^[a-f0-9]{64}$/u.test(String(value.id)) && /^[a-f0-9]{64}$/u.test(String(value.audioId))
    && ["word", "chunk", "sentence"].includes(String(value.tier)) && typeof value.prompt === "string" && typeof value.answer === "string"
    && isCount(value.slots) && Array.isArray(value.voices) && value.voices.every(voice => voice === "us" || voice === "gb")
    && Array.isArray(value.tokens) && value.tokens.every(isToken) && Array.isArray(value.chunks)
    && value.chunks.every(chunk => isObject(chunk) && typeof chunk.text === "string" && typeof chunk.vi === "string" && typeof chunk.role === "string")
    && (value.note === null || typeof value.note === "string") && typeof value.done === "boolean";
}

export function isSbLessonView(value: unknown): value is SbLessonView {
  return isObject(value) && isSbPoint(value.point) && isSbLessonSummary(value.lesson)
    && SB_DIFFICULTIES.includes(value.difficulty as SbDifficulty) && Array.isArray(value.items) && value.items.length <= 600
    && value.items.every(isSbItem) && isCount(value.resumeIndex);
}

export const isSbGrade = (value: unknown): value is SbGrade => isObject(value) && isCount(value.correct) && isCount(value.total)
  && typeof value.perfect === "boolean" && typeof value.answer === "string";

export const isSbSummary = (value: unknown): value is SbSummary => isObject(value) && isCount(value.items) && isCount(value.completed)
  && isCount(value.firstTry) && typeof value.score === "number" && Array.isArray(value.missed)
  && value.missed.every(id => typeof id === "string") && typeof value.countedForMastery === "boolean";

/** Overall progress of a lesson: the best share of items done at any difficulty. */
export function lessonDone(lesson: SbLessonSummary): { percent: number; difficulties: SbDifficulty[] } {
  const difficulties = SB_DIFFICULTIES.filter(key => lesson.progress[key].total > 0 && lesson.progress[key].done === lesson.progress[key].total);
  const percent = Math.max(0, ...SB_DIFFICULTIES.map(key => lesson.progress[key].total ? lesson.progress[key].done / lesson.progress[key].total : 0));
  return { percent: Math.round(percent * 100), difficulties };
}

/** Typed words shown in the answer slots: one per answer word, extra words appended. */
export function slotWords(typed: string, slots: number): string[] {
  const words = typed.trim() ? typed.trim().split(/\s+/u) : [];
  return Array.from({ length: Math.max(slots, words.length) }, (_, index) => words[index] ?? "");
}

/** Underline width (in ch) of each slot, from the answer's own words. */
export function slotWidths(answer: string): number[] {
  return answer.split(/\s+/u).filter(Boolean).map(word => Math.max(2, word.replace(/[^\p{L}\p{N}'-]/gu, "").length + 1));
}

export type SbSettings = { voice: "us" | "gb"; rate: number; autoplay: boolean; ipa: boolean };
export const defaultSbSettings: SbSettings = { voice: "us", rate: 1, autoplay: true, ipa: true };
export const sbSettingsKey = (account: string) => `lewa:sentence-builder:settings:${account}`;
export const sbChoiceKey = (account: string) => `lewa:sentence-builder:choice:${account}`;

export function readJson<T>(key: string, fallback: T, valid: (value: unknown) => value is T): T {
  try {
    const value: unknown = JSON.parse(window.localStorage.getItem(key) ?? "null");
    return valid(value) ? value : fallback;
  } catch { return fallback; }
}

export const isSbSettings = (value: unknown): value is SbSettings => isObject(value) && (value.voice === "us" || value.voice === "gb")
  && [0.8, 1, 1.2].includes(value.rate as number) && typeof value.autoplay === "boolean" && typeof value.ipa === "boolean";

export const isSbChoice = (value: unknown): value is { mode: SbMode; difficulty: SbDifficulty } => isObject(value)
  && SB_MODES.includes(value.mode as SbMode) && SB_DIFFICULTIES.includes(value.difficulty as SbDifficulty);

export const sentenceBuilderHref = (point: string, lesson?: string) =>
  lesson ? `/grammar/go-cau/${encodeURIComponent(point)}/${encodeURIComponent(lesson)}` : `/grammar/go-cau#${encodeURIComponent(point)}`;
