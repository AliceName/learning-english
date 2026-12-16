// Learner-facing feedback policy for the writing practice loop (P0, no model change).
// Ideas follow Write & Improve's published approach: a few items per round, indirect
// feedback first, and an explicit "no more suggestions" state. See
// reports/thiet-ke-lewa-writing-cho-nguoi-hoc-2026-11-20.md.

import { sameWritingTask, writingRequirementReview, type WritingResult } from "./writing";

export const WRITING_PRACTICE_POLICY = "writing-practice-p0-v2";

const cefrOrder = ["A1", "A2", "B1", "B2", "C1", "C2"] as const;

/** At most this many undecided suggestions are shown at once. Beginners see fewer. */
export function revealLimit(level: string | null | undefined): number {
  return level === "Beginner" ? 3 : 5;
}

type ReviewEntry = { id: string; status: "pending" | "accepted" | "skipped" | "selfFixed" };

/**
 * Suggestions with a rule-based explanation ("grammar") come first; the rest keep text order.
 * Observed on 2 local test essays (not a measurement): the rule templates cover few edits, so many correct fixes
 * (e.g. "are" -> "is") are unclassified too. The label therefore says "no rule explanation",
 * not "AI is unsure".
 * This is a proxy for reliability, not a measured confidence: GEC still over-corrects
 * (e.g. "last" -> "Last") and only the rule templates give evidence for a change.
 */
export function practiceOrder<T extends { type: string }>(entries: readonly T[]): T[] {
  return [...entries.filter(item => item.type === "grammar"), ...entries.filter(item => item.type !== "grammar")];
}

/** Ask the learner to self-fix first only when a rule explains the change. */
export function hideAnswerFirst(type: string): boolean {
  // Word choice (vocabulary) is a matter of meaning and GEC often over-corrects it, so its answer stays visible.
  return type === "grammar" || type === "mechanics";
}

/**
 * Keep every decided item and only the first `limit` undecided ones, in their original
 * (text) order. Deciding one item reveals the next. `showAll` turns the limit off.
 */
export function progressiveReview<T extends ReviewEntry>(entries: readonly T[], limit: number, showAll: boolean) {
  if (showAll) return { shown: [...entries], hidden: 0 };
  let pending = 0;
  const shown = entries.filter(item => item.status !== "pending" || ++pending <= limit);
  return { shown, hidden: entries.length - shown.length };
}

/** True once a corrections run has no undecided suggestion left (including "none returned"). */
export function reviewExhausted(correctionsRun: boolean, pending: number): boolean {
  return correctionsRun && pending === 0;
}

export const revisionChecklist = [
  "Đọc to từng câu: mỗi câu có chủ ngữ và động từ chưa?",
  "Hòa hợp chủ ngữ – động từ: he/she/it + động từ thêm -s ở hiện tại đơn; we/they/I không thêm.",
  "Thì của động từ có nhất quán không? Kể chuyện đã xảy ra thì dùng quá khứ.",
  "Mạo từ a/an/the và danh từ số nhiều (two books, many people).",
  "Giới từ chỉ thời gian, nơi chốn: in/on/at.",
  "Chính tả: tra từ điển với từ bạn chưa chắc.",
  "Viết hoa đầu câu, tên riêng; dấu chấm, dấu phẩy đúng chỗ.",
  "Đối chiếu lại checklist yêu cầu đề: đã trả lời đủ mọi ý chưa?",
] as const;

type ProgressInput = Pick<WritingResult, "submissionId" | "parentSubmissionId" | "cefrLevel" | "correctedText"
  | "errors" | "originalText" | "provenance" | "gecCoverage" | "task" | "feedback">;

function fullyChecked(result: Pick<WritingResult, "correctedText" | "gecCoverage">) {
  const c = result.gecCoverage;
  return result.correctedText != null && c != null && c.totalBodySentences > 0
    && !c.rejected && !c.inputOverBudget && !c.incomplete && !c.sentenceLimit
    && c.changed + c.unchanged === c.totalBodySentences;
}

function sameCorrectionModel(previous: ProgressInput, current: ProgressInput) {
  const a = previous.provenance, b = current.provenance;
  return !!a?.gecRun && a.gecRun === b?.gecRun && !!(a.gecAdapterSha256 || a.gecModelSha256)
    && a.gecAdapterSha256 === b.gecAdapterSha256 && a.gecModelSha256 === b.gecModelSha256
    && a.provider === b.provider && a.guardVersion === b.guardVersion;
}

function requirementChanges(previous: ProgressInput, current: ProgressInput) {
  const a = previous.feedback, b = current.feedback;
  if (!sameWritingTask(previous.task, current.task) || !a?.modelSha256 || a.modelSha256 !== b?.modelSha256
    || !a.promptVersion || a.promptVersion !== b.promptVersion) return null;
  const before = writingRequirementReview(previous), after = writingRequirementReview(current);
  if (!before || !after) return null;
  const changes = { newlyMet: 0, needsReview: 0 };
  after.items.forEach((item, i) => {
    if (before.items[i].status !== "met" && item.status === "met") changes.newlyMet++;
    if (before.items[i].status === "met" && item.status !== "met") changes.needsReview++;
  });
  return changes;
}

export type VersionProgress = {
  cefr: "up" | "same" | "down" | "unknown"; from: string; to: string;
  suggestions: { before: number; after: number } | null; wordsBefore: number; wordsAfter: number;
  requirements: ReturnType<typeof requirementChanges>;
  headline: string; caveats: string[];
};

const wordCount = (text: string) => text.trim() ? text.trim().split(/\s+/u).length : 0;

/** Rule-based, honest comparison of a saved version with the version it came from. */
export function versionProgress(previous: ProgressInput, current: ProgressInput): VersionProgress {
  const a = cefrOrder.indexOf(previous.cefrLevel as typeof cefrOrder[number]);
  const b = cefrOrder.indexOf(current.cefrLevel as typeof cefrOrder[number]);
  const prev = previous.provenance, next = current.provenance;
  const sameCefrModel = !!prev?.cefrRun && prev.cefrRun === next?.cefrRun
    && !!prev.cefrAdapterSha256 && prev.cefrAdapterSha256 === next.cefrAdapterSha256
    && prev.inputPolicyVersion === next.inputPolicyVersion;
  const cefr = a < 0 || b < 0 || !sameCefrModel ? "unknown" : b > a ? "up" : b < a ? "down" : "same";
  const bothCorrected = previous.correctedText !== null && current.correctedText !== null;
  const comparable = sameCorrectionModel(previous, current) && fullyChecked(previous) && fullyChecked(current);
  const suggestions = comparable ? { before: previous.errors.length, after: current.errors.length } : null;
  const caveats: string[] = [];
  if (!sameCefrModel) caveats.push("Chưa xác nhận được hai lần chấm dùng cùng phiên bản ước lượng CEFR.");
  if (!bothCorrected) caveats.push("Có lần nộp không bật gợi ý sửa lỗi.");
  else if (!comparable) caveats.push("Chỉ so số gợi ý khi cùng bộ sửa lỗi đã kiểm tra trọn phần thân của cả hai bản và không loại gợi ý nào.");
  caveats.push("AI có thể bỏ sót lỗi. Ít gợi ý hơn chưa chắc nghĩa là bài tốt hơn.");

  let headline: string;
  if (cefr === "up") headline = `Mức CEFR ước lượng tăng từ ${previous.cefrLevel} lên ${current.cefrLevel}.`;
  else if (cefr === "down") headline = `Mức CEFR ước lượng là ${current.cefrLevel} (lần trước ${previous.cefrLevel}). Hãy xem lại các câu đã thay đổi.`;
  else if (suggestions && suggestions.after < suggestions.before)
    headline = `Số câu có gợi ý giảm từ ${suggestions.before} xuống ${suggestions.after}. Hãy kiểm tra xem bài còn đủ ý không.`;
  else if (cefr === "same") headline = `Mức CEFR ước lượng giữ ở ${current.cefrLevel}.`;
  else headline = "Đã lưu phiên bản mới. Hãy so sánh thay đổi bên dưới.";
  return { cefr, from: previous.cefrLevel, to: current.cefrLevel, suggestions, requirements: requirementChanges(previous, current),
    wordsBefore: wordCount(previous.originalText), wordsAfter: wordCount(current.originalText), headline, caveats };
}

export type CefrPoint = { submissionId: number; label: string; level: string; index: number };

/** Discrete CEFR steps of one practice round, oldest first; unknown levels are skipped. */
export function cefrSeries(items: readonly { submissionId: number; cefrLevel: string; versionNumber?: number | null }[]): CefrPoint[] {
  return [...items]
    .sort((x, y) => (x.versionNumber ?? 0) - (y.versionNumber ?? 0) || x.submissionId - y.submissionId)
    .flatMap(item => {
      const index = cefrOrder.indexOf(item.cefrLevel as typeof cefrOrder[number]);
      return index < 0 ? [] : [{ submissionId: item.submissionId, level: item.cefrLevel, index,
        label: item.versionNumber ? `PB ${item.versionNumber}` : `#${item.submissionId}` }];
    });
}

export const cefrLevels = cefrOrder;

/**
 * Once the learner edits the draft by hand, saved edit offsets no longer match it.
 * Find the suggestion's original sentence again (the occurrence nearest its old offset);
 * null when the sentence was already rewritten.
 */
export function locateSentence(draft: string, sentence: string, near: number): { start: number; end: number } | null {
  const needle = sentence.trim();
  if (!needle) return null;
  let best: number | null = null;
  for (let at = draft.indexOf(needle); at >= 0; at = draft.indexOf(needle, at + 1)) {
    if (best === null || Math.abs(at - near) < Math.abs(best - near)) best = at;
  }
  return best === null ? null : { start: best, end: best + needle.length };
}

/**
 * Library prompts arrive as one line with inline "*" bullets. Split them so a beginner sees
 * each point to answer. A closing instruction after the last bullet ("Write about 30 words.")
 * is kept apart when it follows a sentence end and a wide gap.
 */
export function taskPromptParts(prompt: string): { intro: string; bullets: string[]; outro: string } {
  const squash = (text: string) => text.replace(/\s+/gu, " ").trim();
  const [head, ...items] = prompt.split(/(?:^|\s)\*\s+/u);
  if (!items.length) return { intro: squash(prompt), bullets: [], outro: "" };
  let outro = "";
  const last = items[items.length - 1].match(/^([\s\S]*?[.!?])\s{2,}(\S[\s\S]*)$/u)
    ?? items[items.length - 1].match(/^([\s\S]*?[.!?])\s+(Write\b[\s\S]*)$/u);
  if (last) { items[items.length - 1] = last[1]; outro = squash(last[2]); }
  return { intro: squash(head), bullets: items.map(squash).filter(Boolean), outro };
}


const taskCeiling: Record<string, number> = { Beginner: 1, Intermediate: 3, Advanced: 5 };

/** True when the profile target is above the CEFR band a task of this level can show. */
export function targetAboveTask(taskLevel: string, target: string | null | undefined): boolean {
  const ceiling = taskCeiling[taskLevel];
  const wanted = cefrOrder.indexOf(target as typeof cefrOrder[number]);
  return ceiling !== undefined && wanted > ceiling;
}

export type SentenceShade = { start: number; end: number; suggestionIndex: number; state: "pending" | "fixed" | "skipped" };

/**
 * Write & Improve-style sentence shading. Every suggested sentence is shaded, even when its
 * word-level suggestions are not revealed yet: "pending" while any change in it is undecided,
 * "done" once all are handled. Only exact saved offsets (or a unique legacy match) are used;
 * overlapping or mismatched spans are skipped rather than guessed.
 */
export function sentenceShades(originalText: string,
  errors: readonly { original: string; sourceStart?: number | null; sourceEnd?: number | null }[],
  items: readonly { suggestionIndex: number; status: string }[]): SentenceShade[] {
  const shades: SentenceShade[] = [];
  for (const [suggestionIndex, error] of errors.entries()) {
    let start = error.sourceStart ?? null;
    if (start === null) {
      const first = originalText.indexOf(error.original);
      if (!error.original || first < 0 || originalText.indexOf(error.original, first + 1) >= 0) continue;
      start = first;
    }
    const end = error.sourceEnd ?? start + error.original.length;
    if (!error.original || originalText.slice(start, end) !== error.original) continue;
    if (shades.some(shade => start! < shade.end && shade.start < end)) continue;
    const own = items.filter(item => item.suggestionIndex === suggestionIndex);
    // Skipping is not fixing: a sentence counts as fixed only if at least one change was accepted or self-fixed.
    const state = own.some(item => item.status === "pending") ? "pending"
      : own.some(item => item.status === "accepted" || item.status === "selfFixed") ? "fixed" : "skipped";
    shades.push({ start, end, suggestionIndex, state });
  }
  return shades.sort((a, b) => a.start - b.start);
}

/** Conservatively highlight exact applications of earlier sentence suggestions.
 * Reconstruct the new text from unchanged passages and replacements. Abstain if
 * there were any other edits or the sentence alignment cannot be verified. */
export function revisedSentences(current: ProgressInput, previous: ProgressInput) {
  const spans: { start: number; end: number }[] = [];
  if (current.parentSubmissionId !== previous.submissionId || !sameWritingTask(previous.task, current.task)
    || !sameCorrectionModel(previous, current) || !fullyChecked(previous) || !fullyChecked(current)
    || previous.gecCoverage?.totalBodySentences !== current.gecCoverage?.totalBodySentences
    || current.errors.some(e => e.sourceStart == null || e.sourceEnd == null)) return [];
  let from = 0, to = 0;
  for (const error of previous.errors) {
    const { sourceStart: start, sourceEnd: end, original, suggestion } = error;
    if (start == null || end == null || start < from || previous.originalText.slice(start, end) !== original) return [];
    const gap = previous.originalText.slice(from, start);
    if (!current.originalText.startsWith(gap, to)) return [];
    to += gap.length;
    const accepted = !!suggestion.trim() && suggestion !== original && current.originalText.startsWith(suggestion, to);
    if (!accepted && !current.originalText.startsWith(original, to)) return [];
    const stop = to + (accepted ? suggestion : original).length;
    if (accepted && !current.errors.some(e => to < e.sourceEnd! && e.sourceStart! < stop)) spans.push({ start: to, end: stop });
    from = end;
    to = stop;
  }
  return previous.originalText.slice(from) === current.originalText.slice(to) ? spans : [];
}

type DictionaryLike = { entries?: { translations?: { text?: string }[]; meanings?: { partOfSpeech?: string; definitions?: { definition?: string }[] }[] }[] };

/** Phrases such as "listen to" are looked up by their first word; single words as they are. */
export function dictionaryLookupWord(term: string): string {
  const words = term.trim().split(/\s+/u);
  return words.length > 1 ? words[0] : term.trim();
}

/**
 * A short, editable card meaning from the app's existing en-vi dictionary: the first two
 * definitions of the first sense. For a phrase, the remaining words are noted ("đi với “to”").
 * Empty when the dictionary has nothing, so the learner writes it.
 */
export function dictionaryGloss(response: DictionaryLike, term: string): string {
  const meaning = response.entries?.[0]?.meanings?.find(m => m.definitions?.some(d => d.definition?.trim()));
  if (!meaning) return (response.entries ?? []).flatMap(entry => entry.translations ?? []).map(item => item.text?.trim()).filter(Boolean).slice(0, 2).join(" / ");
  const definitions = (meaning.definitions ?? []).map(d => d.definition?.trim()).filter(Boolean).slice(0, 2).join(" / ");
  const rest = term.trim().split(/\s+/u).slice(1).join(" ");
  return `${meaning.partOfSpeech ? `(${meaning.partOfSpeech}) ` : ""}${definitions}${rest ? ` — đi với “${rest}”` : ""}`;
}

/** Rough planning + writing + checking time for a task (about 10 words a minute while drafting). */
export function suggestedMinutes(task: { wordMode: string; minWords: number; maxWords: number }): number {
  const words = task.wordMode === "about" || task.wordMode === "minimum" ? task.minWords : (task.minWords + task.maxWords) / 2;
  return Math.min(45, Math.max(10, Math.round((10 + words / 10) / 5) * 5));
}

export type NextStep = { key: string; title: string; detail: string; count?: number; /** Error kinds behind this step, used to open just those suggestions. */ categories?: string[] };

// Each group turns error kinds into one concrete practice step. Kinds come from the explanation templates.
const stepGroups: { key: string; categories: string[]; title: string; detail: string }[] = [
  { key: "sva", categories: ["VERB:SVA"], title: "Ôn hòa hợp chủ ngữ – động từ",
    detail: "Gạch chân chủ ngữ của từng câu ở hiện tại đơn. Chủ ngữ số ít (he, she, it, my friend) thì động từ thêm -s/-es; chủ ngữ số nhiều thì không." },
  { key: "tense", categories: ["VERB:TENSE", "VERB:INFL"], title: "Ôn thì và động từ bất quy tắc",
    detail: "Tìm mốc thời gian (yesterday, last week, every day) rồi đọc lại các động từ trong câu đó; tra bảng động từ bất quy tắc cho dạng quá khứ." },
  { key: "form", categories: ["VERB:FORM"], title: "Ôn dạng động từ sau từ đặc biệt",
    detail: "Sau can/must/should dùng động từ nguyên mẫu; sau enjoy, thank you for dùng V-ing; sau want, decide dùng to + V." },
  { key: "number", categories: ["NOUN:NUM", "NOUN:INFL"], title: "Ôn danh từ số ít / số nhiều",
    detail: "Tìm từ chỉ số lượng (many, two, some, a lot of) và kiểm tra danh từ theo sau; nhớ các danh từ không đếm được như homework, advice, information." },
  { key: "article", categories: ["ARTICLE", "DET"], title: "Ôn mạo từ a/an/the",
    detail: "Danh từ đếm được số ít cần a/an/the hoặc một từ như my, this; dùng the khi người đọc đã biết vật bạn nói tới." },
  { key: "prep", categories: ["PREP", "PART"], title: "Ôn cụm động từ + giới từ",
    detail: "Ghi các cụm đã sai (listen to, depend on, good at) vào thẻ từ vựng bên dưới và ôn lại trước lần viết sau." },
  { key: "spell", categories: ["SPELL"], title: "Luyện chính tả các từ đã sai",
    detail: "Lưu các từ sai chính tả vào thẻ từ vựng; tự viết lại mỗi từ trong một câu mới." },
  { key: "mechanics", categories: ["PUNCT", "ORTH", "CONTR"], title: "Soát dấu câu và viết hoa",
    detail: "Đọc to từng câu: mỗi câu một ý và kết thúc bằng dấu chấm; viết hoa đầu câu, tên riêng, ngày và tháng." },
  { key: "words", categories: ["VERB", "NOUN", "ADJ", "ADV", "MORPH", "WO", "PRON", "CONJ", "ADJ:FORM", "NOUN:POSS"],
    title: "Kiểm tra cách dùng từ",
    detail: "Với mỗi từ AI đề xuất thay, tra nghĩa và câu ví dụ trong từ điển trước khi dùng; chỉ nhận khi đúng ý bạn." },
];

/**
 * Up to three concrete next steps, built only from what LEWA measured: error kinds, prompt
 * relevance and word count. It is a practice plan, not a score.
 */
export function nextSteps(result: Pick<WritingResult, "errors" | "correctedText" | "originalText"
  | "relevance" | "task" | "feedback" | "gecCoverage">): NextStep[] {
  const steps: NextStep[] = [];
  const relevance = result.relevance;
  if (relevance?.offTopic) steps.push({ key: "topic", title: "Bám sát đề bài",
    detail: "Bài có vẻ chưa trả lời đúng đề. Đọc lại đề, gạch chân câu hỏi chính và viết ít nhất một câu trả lời trực tiếp cho từng ý." });
  const review = writingRequirementReview(result);
  if (review && (review.missing || review.partial)) {
    const missing = review.items.find(item => item.status === "missing");
    const partial = review.items.find(item => item.status === "partial");
    steps.push({ key: "points", title: "Rà lại các ý của đề", count: review.missing + review.partial,
      detail: missing ? `AI chưa tìm thấy câu trả lời cho “${missing.requirement}”. Nếu còn thiếu, hãy bổ sung ý này.`
        : `Ý “${partial?.requirement}” còn chưa rõ. Đọc lại câu được trích rồi bổ sung chi tiết nếu cần.` });
  }
  const task = result.task, words = wordCount(result.originalText);
  if (task && task.wordMode !== "metadata" && words < task.minWords) steps.push({ key: "length", title: "Viết đủ độ dài",
    detail: `Bài có ${words} từ, đề yêu cầu ${task.wordMode === "range" ? `${task.minWords}–${task.maxWords}` : task.wordMode === "minimum" ? `ít nhất ${task.minWords}` : `khoảng ${task.minWords}`} từ. Thêm một ví dụ hoặc lý do cụ thể cho ý chính.` });
  else if (task && task.wordMode === "range" && words > task.maxWords) steps.push({ key: "length", title: "Rút gọn bài",
    detail: `Bài có ${words} từ, vượt giới hạn ${task.maxWords} từ. Bỏ câu lặp ý và giữ mỗi đoạn một ý chính.` });
  const counts = new Map<string, number>();
  for (const error of result.errors) for (const explanation of error.explanations ?? []) {
    const group = stepGroups.find(item => item.categories.includes(explanation.category));
    if (group) counts.set(group.key, (counts.get(group.key) ?? 0) + 1);
  }
  const ranked = stepGroups.filter(group => counts.has(group.key))
    .sort((a, b) => counts.get(b.key)! - counts.get(a.key)!);
  for (const group of ranked) steps.push({ key: group.key, title: group.title, detail: group.detail, count: counts.get(group.key), categories: group.categories });
  if (!steps.length && result.correctedText !== null) {
    if (!fullyChecked(result)) steps.push({ key: "check", title: "Tự rà lại ngữ pháp",
      detail: "Chưa có kết quả đầy đủ cho từng câu. Hãy đọc lại cả bài, nhất là các câu dài và phần cuối." });
    else if (task && !review) steps.push({ key: "self", title: "Tự đối chiếu với đề",
      detail: "Đọc từng yêu cầu và tìm câu trả lời tương ứng trong bài trước khi nộp lại." });
    else steps.push({ key: "review", title: "Đọc lại bài một lượt",
      detail: "Kiểm tra xem từng câu có diễn đạt đúng ý và các đoạn có nối tiếp nhau tự nhiên không." });
  }
  return steps.slice(0, 3);
}
