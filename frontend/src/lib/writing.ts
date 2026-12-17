export type WritingExplanation = {
  category: string;
  original: string;
  suggestion: string;
  message: string;
  templateVersion: string;
};

export type WritingSuggestion = {
  original: string;
  suggestion: string;
  explanations?: WritingExplanation[] | null;
  sourceStart?: number | null;
  sourceEnd?: number | null;
};

export type WritingGecCoverage = {
  totalBodySentences: number;
  changed: number;
  unchanged: number;
  rejected: number;
  inputOverBudget: number;
  incomplete: number;
  sentenceLimit: number;
  sentenceProcessingLimit?: number | null;
};

export type WritingFeedback = {
  status: "ready" | "unavailable";
  items: {
    criterion: "content" | "organization" | "vocabulary" | "grammar";
    quote: string;
    comment: string;
    action: string;
    suggestionIndex: number | null;
  }[];
  message: string;
  modelId: string | null;
  modelSha256: string | null;
  promptVersion: string | null;
  taskCoverage?: {
    requirement: string;
    status: "met" | "partial" | "missing";
    evidence: string | null;
  }[] | null;
};

export type WritingTask = {
  id: string; version: string; title: string; prompt: string; level: "Beginner" | "Intermediate" | "Advanced";
  genre: string; topic: string; minWords: number; maxWords: number; wordMode: "range" | "minimum" | "about" | "metadata";
  requirements: string[]; sourceSha256: string; sourcePromptSha256: string; reviewStatus: string;
};

export function isWritingTask(value: unknown): value is WritingTask {
  if (!value || typeof value !== "object") return false;
  const t = value as Record<string, unknown>;
  return typeof t.id === "string" && /^[a-f0-9-]{36}$/u.test(t.id)
    && typeof t.version === "string" && /^[a-f0-9]{64}$/u.test(t.version)
    && boundedText(t.title, 200) && boundedText(t.prompt, 8000) && boundedText(t.genre, 100) && boundedText(t.topic, 200)
    && ["Beginner", "Intermediate", "Advanced"].includes(String(t.level))
    && ["range", "minimum", "about", "metadata"].includes(String(t.wordMode))
    && Number.isInteger(t.minWords) && Number(t.minWords) >= 1 && Number.isInteger(t.maxWords)
    && Number(t.maxWords) >= Number(t.minWords) && Number(t.maxWords) <= 1000
    && Array.isArray(t.requirements) && t.requirements.length > 0 && t.requirements.length <= 12
    && t.requirements.every(r => boundedText(r, 1000)) && t.reviewStatus === "automated-reviewed-not-expert"
    && typeof t.sourceSha256 === "string" && /^[a-f0-9]{64}$/u.test(t.sourceSha256)
    && typeof t.sourcePromptSha256 === "string" && /^[a-f0-9]{64}$/u.test(t.sourcePromptSha256);
}

export function taskWordGuidance(t: WritingTask, format: "full" | "compact" = "full"): string {
  if (t.wordMode === "about") return `${format === "compact" ? "Khoảng" : "Theo đề: khoảng"} ${t.minWords} từ`;
  if (t.wordMode === "minimum") return `${format === "compact" ? "Ít nhất" : "Theo đề: ít nhất"} ${t.minWords} từ`;
  const range = `${t.minWords}–${t.maxWords} từ`;
  if (format === "compact") return t.minWords === t.maxWords ? `${t.minWords} từ` : range;
  return `${t.wordMode === "metadata" ? "Độ dài gợi ý" : "Theo đề"}: ${range}`;
}

export type WritingTaskCatalogue = { items: WritingTask[]; version: string; sourceCount: number };
export function isWritingTaskCatalogue(value: unknown): value is WritingTaskCatalogue {
  if (!value || typeof value !== "object") return false;
  const c = value as Record<string, unknown>;
  return c.sourceCount === 50 && typeof c.version === "string" && /^[a-f0-9]{64}$/u.test(c.version)
    && Array.isArray(c.items) && c.items.length > 0 && c.items.length <= 50 && c.items.every(isWritingTask)
    && new Set(c.items.map(t => t.id)).size === c.items.length;
}

export type WritingMode = "assessment" | "practice";
export type WritingHint = {
  start: number; end: number; message: string;
} & ({ mode: "review"; original?: null; suggestion?: null; targetStart?: null; targetEnd?: null } | {
  mode: "suggest"; original: string; suggestion: string; targetStart: number; targetEnd: number;
});
export type WritingGuidance = { groups: WritingHint[][]; checked: number; total: number };

export type WritingResult = {
  mode?: WritingMode | "api" | null; // Legacy records only.
  guidance?: WritingGuidance | null;
  versionNumber?: number | null;
  parentVersionNumber?: number | null;
  targetCefr?: string | null;
  targetRecorded?: boolean;
  task?: WritingTask | null;
  practiceRootId?: number | null;
  parentSubmissionId?: number | null;
  submissionId: number;
  topic: string | null;
  originalText: string;
  cefrLevel: string;
  correctedText: string | null;
  errors: WritingSuggestion[];
  warnings: string[];
  createdAt: string;
  gecCoverage?: WritingGecCoverage | null;
  provenance?: {
    cefrRun: string | null;
    cefrAdapterSha256: string | null;
    gecRun: string | null;
    gecAdapterSha256: string | null;
    gecModelSha256?: string | null;
    explanationVersion: string | null;
    guardVersion?: string | null;
    inputPolicyVersion?: string | null;
    /** "gemini" when corrections came from the outside API (plan B); absent or null means the LEWA model. */
    provider?: string | null;
  } | null;
  feedback?: WritingFeedback | null;
  relevance?: WritingRelevance | null;
  /** Plan B (Gemini): better ways to write already-correct parts. Advice only, never applied or counted as errors. */
  upgrades?: WritingUpgrade[] | null;
};

export type WritingUpgrade = {
  original: string; suggestion: string; kind: "grammar" | "vocabulary" | "cohesion";
  level: string | null; term: string | null; message: string; sourceStart: number; sourceEnd: number;
};

function validUpgrades(value: unknown, text: string): boolean {
  if (value == null) return true;
  return Array.isArray(value) && value.length <= 10 && value.every(raw => {
    if (!raw || typeof raw !== "object") return false;
    const item = raw as Record<string, unknown>;
    return boundedText(item.original, 400) && boundedText(item.suggestion, 400)
      && (item.kind === "grammar" || item.kind === "vocabulary" || item.kind === "cohesion")
      && (item.level == null || (typeof item.level === "string" && ["B1", "B2", "C1", "C2"].includes(item.level)))
      && (item.term == null || boundedText(item.term, 60)) && boundedText(item.message, 600)
      && Number.isInteger(item.sourceStart) && Number.isInteger(item.sourceEnd)
      && text.slice(item.sourceStart as number, item.sourceEnd as number) === item.original;
  });
}

export function isWritingReference(value: unknown, text: string): value is { provider: "gemini"; upgrades: WritingUpgrade[] } {
  const item = value as { provider?: unknown; upgrades?: unknown };
  return item?.provider === "gemini" && Array.isArray(item.upgrades) && item.upgrades.length <= 6
    && validUpgrades(item.upgrades, text);
}

/** Prompt relevance from the local embedding model (library tasks only). */
export type WritingRelevance = {
  score: number; offTopic: boolean; topicSimilarity: number; pointsCovered: number | null; pointsTotal: number | null;
  points: { point: string; covered: boolean; evidence: string | null }[]; keywords: string[];
  thresholdsVersion: string; model: string;
};

function validRelevance(value: unknown, text: string): boolean {
  if (value == null) return true;
  if (typeof value !== "object") return false;
  const r = value as Record<string, unknown>;
  const points = r.points, keywords = r.keywords;
  return Number.isInteger(r.score) && Number(r.score) >= 0 && Number(r.score) <= 5 && r.offTopic === (r.score === 0)
    && typeof r.topicSimilarity === "number" && Number.isFinite(r.topicSimilarity)
    && Array.isArray(points) && points.length <= 20 && points.every(p => p && typeof p === "object"
      && boundedText((p as Record<string, unknown>).point, 400) && typeof (p as Record<string, unknown>).covered === "boolean"
      && ((p as Record<string, unknown>).evidence == null || ((p as Record<string, unknown>).covered === true
        && typeof (p as Record<string, unknown>).evidence === "string" && text.includes((p as Record<string, unknown>).evidence as string))))
    && (r.pointsTotal == null ? r.pointsCovered == null && points.length === 0
      : r.pointsTotal === points.length && r.pointsCovered === points.filter(p => (p as Record<string, unknown>).covered).length)
    && Array.isArray(keywords) && keywords.length <= 12 && keywords.every(k => boundedText(k, 40))
    && boundedText(r.thresholdsVersion, 80) && boundedText(r.model, 160);
}

const levels = new Set(["A1", "A2", "B1", "B2", "C1", "C2"]);
export function isCefrLevel(value: unknown): value is string {
  return typeof value === "string" && levels.has(value);
}

export function isWritingRequestId(value: unknown): value is string {
  return typeof value === "string" && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/iu.test(value)
    && value !== "00000000-0000-0000-0000-000000000000";
}

export function validWritingVersion(item: Record<string, unknown>): boolean {
  const number = item.versionNumber;
  const parent = item.parentVersionNumber;
  return (number == null || (Number.isInteger(number) && Number(number) >= 1 && Number(number) <= Number(item.submissionId)))
    && (parent == null || (Number.isInteger(parent) && Number(parent) >= 1 && item.parentSubmissionId != null && Number(parent) < Number(number)))
    && (item.parentSubmissionId == null || (Number.isInteger(item.parentSubmissionId) && Number(item.parentSubmissionId) > 0
      && Number(item.parentSubmissionId) < Number(item.submissionId)))
    && (item.targetRecorded === undefined || typeof item.targetRecorded === "boolean")
    && (item.targetCefr == null || (item.targetRecorded === true && isCefrLevel(item.targetCefr)));
}
const criteria = new Set(["content", "organization", "vocabulary", "grammar"]);
const boundedText = (value: unknown, max: number) => typeof value === "string" && value.trim().length > 0 && value.length <= max;
const nullableText = (value: unknown, max: number) => value === null || boundedText(value, max);
const nullableHash = (value: unknown) => value === null || (typeof value === "string" && /^[a-f0-9]{64}$/u.test(value));

export function writingBoundary(text: string, offset: number): boolean {
  return Number.isInteger(offset) && offset >= 0 && offset <= text.length
    && (offset === 0 || offset === text.length || !(text.charCodeAt(offset - 1) >= 0xd800
      && text.charCodeAt(offset - 1) <= 0xdbff && text.charCodeAt(offset) >= 0xdc00 && text.charCodeAt(offset) <= 0xdfff));
}

function validCoverage(value: unknown, correctedText: unknown, errors: unknown[]): boolean {
  if (value == null) return true;
  if (typeof value !== "object" || typeof correctedText !== "string") return false;
  const coverage = value as Record<string, unknown>;
  const groups = ["changed", "unchanged", "rejected", "inputOverBudget", "incomplete", "sentenceLimit"];
  const counts = groups.map(key => coverage[key]);
  return Number.isInteger(coverage.totalBodySentences) && Number(coverage.totalBodySentences) >= 0
    && Number(coverage.totalBodySentences) <= 12000
    && counts.every(count => Number.isInteger(count) && Number(count) >= 0 && Number(count) <= 12000)
    && counts.reduce<number>((sum, count) => sum + Number(count), 0) === coverage.totalBodySentences
    && (coverage.sentenceProcessingLimit == null || Number.isInteger(coverage.sentenceProcessingLimit))
    && [20, 60].includes(Number(coverage.sentenceProcessingLimit ?? 20))
    && coverage.sentenceLimit === Math.max(0, Number(coverage.totalBodySentences) - Number(coverage.sentenceProcessingLimit ?? 20))
    && coverage.changed === errors.length;
}

export function writingCoverageSummary(coverage: WritingGecCoverage) {
  return {
    completed: coverage.changed + coverage.unchanged + coverage.rejected,
    rejected: coverage.rejected,
    unprocessed: coverage.inputOverBudget + coverage.incomplete + coverage.sentenceLimit,
  };
}

export function sameWritingCoverage(a: WritingGecCoverage | null | undefined, b: WritingGecCoverage | null | undefined): boolean {
  if (a == null || b == null) return a == null && b == null;
  return a.totalBodySentences === b.totalBodySentences && a.changed === b.changed && a.unchanged === b.unchanged
    && a.rejected === b.rejected && a.inputOverBudget === b.inputOverBudget
    && a.incomplete === b.incomplete && a.sentenceLimit === b.sentenceLimit
    && (a.sentenceProcessingLimit ?? 20) === (b.sentenceProcessingLimit ?? 20);
}

function validSuggestion(value: unknown): value is WritingSuggestion {
  if (!value || typeof value !== "object") return false;
  const item = value as Record<string, unknown>;
  if (typeof item.original !== "string" || item.original.length > 12000
    || typeof item.suggestion !== "string" || item.suggestion.length > 24000) return false;
  if ((item.sourceStart != null || item.sourceEnd != null)
    && (!Number.isInteger(item.sourceStart) || !Number.isInteger(item.sourceEnd)
      || Number(item.sourceStart) < 0 || Number(item.sourceEnd) <= Number(item.sourceStart)
      || Number(item.sourceEnd) > 12000)) return false;
  return item.explanations == null || (Array.isArray(item.explanations) && item.explanations.length <= 40
    && item.explanations.every(value => {
      if (!value || typeof value !== "object") return false;
      const explanation = value as Record<string, unknown>;
      return boundedText(explanation.category, 64) && boundedText(explanation.message, 1000)
        && boundedText(explanation.templateVersion, 100)
        && typeof explanation.original === "string" && typeof explanation.suggestion === "string"
        && (explanation.original.length > 0 || explanation.suggestion.length > 0)
        && (item.original as string).includes(explanation.original)
        && (item.suggestion as string).includes(explanation.suggestion);
    }));
}

function validTaskCoverage(value: unknown, original: string, task: unknown): boolean {
  if (value == null) return true;
  if (!isWritingTask(task) || !Array.isArray(value) || value.length !== task.requirements.length) return false;
  return value.every((entry, index) => {
    if (!entry || typeof entry !== "object" || entry.requirement !== task.requirements[index]) return false;
    if (entry.status === "missing") return entry.evidence === null;
    return (entry.status === "met" || entry.status === "partial") && boundedText(entry.evidence, 500)
      && original.includes(entry.evidence);
  });
}

/** Use only the submitted task snapshot and quotes verifiable in this exact submission. */
export function writingRequirementReview(result: Pick<WritingResult, "task" | "feedback" | "originalText">) {
  const items = result.feedback?.taskCoverage;
  if (result.feedback?.status !== "ready" || !items?.length
    || !validTaskCoverage(items, result.originalText, result.task)) return null;
  const counts = { met: 0, partial: 0, missing: 0 };
  for (const item of items) counts[item.status]++;
  return { items, ...counts };
}

export function sameWritingTask(a: WritingResult["task"], b: WritingResult["task"]): boolean {
  if (!a || !b) return a == null && b == null;
  return a.id === b.id && a.version === b.version && a.prompt === b.prompt
    && a.wordMode === b.wordMode && a.minWords === b.minWords && a.maxWords === b.maxWords
    && a.requirements.length === b.requirements.length && a.requirements.every((r, i) => r === b.requirements[i]);
}

function validFeedback(value: unknown, original: string, topic: unknown, errors: WritingSuggestion[], task: unknown): boolean {
  if (value == null) return true;
  if (typeof value !== "object") return false;
  const feedback = value as Record<string, unknown>;
  if ((feedback.status !== "ready" && feedback.status !== "unavailable")
    || !boundedText(feedback.message, 1000) || !nullableText(feedback.modelId, 200)
    || !nullableHash(feedback.modelSha256) || !nullableText(feedback.promptVersion, 100)
    || !Array.isArray(feedback.items) || feedback.items.length > 4) return false;
  if (feedback.status === "unavailable") return feedback.items.length === 0 && feedback.taskCoverage == null;
  if (!feedback.items.length || !validTaskCoverage(feedback.taskCoverage, original, task)) return false;
  const seen = new Set<string>();
  return feedback.items.every(value => {
    if (!value || typeof value !== "object") return false;
    const item = value as Record<string, unknown>;
    if (typeof item.criterion !== "string" || !criteria.has(item.criterion) || seen.has(item.criterion)
      || !boundedText(item.quote, 1000) || !original.includes(item.quote as string)
      || !boundedText(item.comment, 500) || !boundedText(item.action, 500)) return false;
    seen.add(item.criterion);
    if (item.criterion === "content" && (typeof topic !== "string" || !topic.trim())) return false;
    if (item.criterion !== "grammar") return item.suggestionIndex === null;
    return Number.isInteger(item.suggestionIndex) && Number(item.suggestionIndex) >= 0
      && Number(item.suggestionIndex) < errors.length
      && errors[Number(item.suggestionIndex)].original.includes(item.quote as string);
  });
}

export function writingFeedbackEligible(result: Pick<WritingResult, "originalText">, minimum = 80, maximum = 150): boolean {
  const words = result.originalText.trim().split(/\s+/u).length;
  return words >= minimum && words <= maximum;
}

export function writingSubmissionId(value: unknown): number | null {
  if (typeof value !== "string" || !/^[1-9]\d{0,9}$/u.test(value)) return null;
  const id = Number(value);
  return id <= 2147483647 ? id : null;
}

export function isWritingResult(value: unknown): value is WritingResult {
  if (!value || typeof value !== "object") return false;
  const item = value as Record<string, unknown>;
  return Number.isInteger(item.submissionId) && Number(item.submissionId) > 0
    && validWritingVersion(item)
    && (item.task == null || isWritingTask(item.task))
    && (item.practiceRootId == null || (Number.isInteger(item.practiceRootId) && Number(item.practiceRootId) > 0 && Number(item.practiceRootId) <= Number(item.submissionId)))
    && (item.parentSubmissionId == null || (Number.isInteger(item.parentSubmissionId) && Number(item.parentSubmissionId) > 0
      && Number(item.parentSubmissionId) < Number(item.submissionId) && item.practiceRootId != null
      && Number(item.practiceRootId) <= Number(item.parentSubmissionId)))
    && Number(item.submissionId) <= 2147483647
    && (item.topic === null || (typeof item.topic === "string" && item.topic.length <= 500))
    && typeof item.originalText === "string" && item.originalText.trim().length > 0 && item.originalText.length <= 12000
    && (isCefrLevel(item.cefrLevel) || item.cefrLevel === "")
    && (item.correctedText === null || (typeof item.correctedText === "string" && item.correctedText.length <= 24000))
    && Array.isArray(item.errors) && item.errors.length <= 200
    && item.errors.every(validSuggestion)
    && item.errors.every(error => error.sourceStart == null || (writingBoundary(item.originalText as string, error.sourceStart)
      && writingBoundary(item.originalText as string, error.sourceEnd as number)
      && (item.originalText as string).slice(error.sourceStart, error.sourceEnd ?? undefined) === error.original))
    && validCoverage(item.gecCoverage, item.correctedText, item.errors)
    && (item.mode === "practice" ? (item.correctedText === null && !item.errors.length && item.gecCoverage == null
      && validWritingGuidance(item.guidance, item.originalText))
      : (item.mode == null || item.mode === "assessment" || item.mode === "api") && item.guidance == null)
    && (item.mode !== "api" || (item.provenance as { provider?: string } | null)?.provider === "gemini")
    && Array.isArray(item.warnings) && item.warnings.length <= 30
    && item.warnings.every(warning => typeof warning === "string")
    && typeof item.createdAt === "string" && Number.isFinite(Date.parse(item.createdAt))
    && (item.provenance == null || (typeof item.provenance === "object"
      && nullableText((item.provenance as Record<string, unknown>).cefrRun, 200)
      && nullableText((item.provenance as Record<string, unknown>).gecRun, 200)
      && nullableHash((item.provenance as Record<string, unknown>).cefrAdapterSha256)
      && nullableHash((item.provenance as Record<string, unknown>).gecAdapterSha256)
      && ((item.provenance as Record<string, unknown>).gecModelSha256 == null
        || nullableHash((item.provenance as Record<string, unknown>).gecModelSha256))
      && nullableText((item.provenance as Record<string, unknown>).explanationVersion, 100)
      && ((item.provenance as Record<string, unknown>).guardVersion == null
        || boundedText((item.provenance as Record<string, unknown>).guardVersion, 100))
      && ((item.provenance as Record<string, unknown>).inputPolicyVersion == null
        || boundedText((item.provenance as Record<string, unknown>).inputPolicyVersion, 100))
      && ((item.provenance as Record<string, unknown>).provider == null
        || boundedText((item.provenance as Record<string, unknown>).provider, 40))))
    && validUpgrades(item.upgrades, item.originalText as string)
    && validFeedback(item.feedback, item.originalText as string, item.topic, item.errors as WritingSuggestion[], item.task)
    && validRelevance(item.relevance, item.originalText as string);
}

function validWritingGuidance(value: unknown, text: string): value is WritingGuidance {
  if (!value || typeof value !== "object") return false;
  const { checked, total, groups } = value as WritingGuidance;
  if (!Number.isInteger(checked) || !Number.isInteger(total) || checked < 0 || total < checked
    || checked > 20 || total > 12000 || !Array.isArray(groups) || groups.length > 7) return false;
  const ranges: WritingHint[] = [];
  for (const [index, group] of groups.entries()) {
    if (!Array.isArray(group) || !group.length || group.length > 3 || (index < groups.length - 1 && group.length !== 3)) return false;
    for (const hint of group) {
      if (!hint || !boundedText(hint.message, 1000) || !writingBoundary(text, hint.start)
        || !writingBoundary(text, hint.end) || hint.start >= hint.end
        || ranges.some(r => r.start < hint.end && hint.start < r.end)) return false;
      if (hint.mode === "review") {
        if (hint.original != null || hint.suggestion != null || hint.targetStart != null || hint.targetEnd != null) return false;
      } else if (hint.mode !== "suggest" || !writingBoundary(text, hint.targetStart)
        || !writingBoundary(text, hint.targetEnd) || hint.targetStart < hint.start || hint.targetEnd > hint.end
        || hint.targetStart >= hint.targetEnd || text.slice(hint.targetStart, hint.targetEnd) !== hint.original
        || hint.original === hint.suggestion || !boundedText(hint.suggestion, 500)) return false;
      ranges.push(hint);
    }
  }
  return ranges.length <= checked;
}
