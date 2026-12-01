/** Dictation: sentences from the CEFR-SP practice file, checked word by word against what the learner typed. */
export const DICTATION_LEVELS = ["A1", "A2", "B1", "B2", "C1"] as const;
export type DictationLevel = (typeof DICTATION_LEVELS)[number];
export type DictationSentence = { id: string; text: string };
export type DictationSet = { level: string; available: number; sentences: DictationSentence[]; source: string };
export type DictationMode = "hint" | "free" | "listen";

export type DictationToken = { text: string; status: "correct" | "wrong" | "missing"; typed?: string };
export type DictationCheck = { tokens: DictationToken[]; extra: string[]; correct: number; total: number; perfect: boolean };

export function isDictationSet(value: unknown): value is DictationSet {
  if (!value || typeof value !== "object") return false;
  const set = value as Record<string, unknown>;
  return typeof set.level === "string" && Number.isInteger(set.available) && typeof set.source === "string"
    && Array.isArray(set.sentences) && set.sentences.length <= 20 && set.sentences.every(item => item && typeof item === "object"
      && typeof (item as DictationSentence).id === "string" && typeof (item as DictationSentence).text === "string"
      && (item as DictationSentence).text.length <= 300);
}

/** Words as written, without surrounding punctuation; inner apostrophes and hyphens stay ("didn't", "good-bye"). */
export function dictationWords(text: string): string[] {
  return text.replace(/[’‘]/g, "'").split(/\s+/u)
    .map(word => word.replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, ""))
    .filter(word => word.length > 0);
}

const same = (a: string, b: string) => a.localeCompare(b, "en", { sensitivity: "base" }) === 0;

/**
 * Aligns typed words to the sentence (longest common subsequence). Inside each gap, typed words pair with the
 * sentence's words in order as "wrong"; leftover sentence words are "missing", leftover typed words are extra.
 * Case and punctuation are ignored.
 */
export function checkDictation(sentence: string, typed: string): DictationCheck {
  const target = dictationWords(sentence), input = dictationWords(typed);
  const width = input.length + 1, table = new Uint16Array((target.length + 1) * width);
  for (let i = target.length - 1; i >= 0; i--)
    for (let j = input.length - 1; j >= 0; j--)
      table[i * width + j] = same(target[i], input[j]) ? table[(i + 1) * width + j + 1] + 1
        : Math.max(table[(i + 1) * width + j], table[i * width + j + 1]);
  const tokens: DictationToken[] = [], extra: string[] = [];
  let i = 0, j = 0, gapTarget: string[] = [], gapTyped: string[] = [];
  const flush = () => {
    gapTarget.forEach((word, index) => tokens.push(index < gapTyped.length
      ? { text: word, status: "wrong", typed: gapTyped[index] } : { text: word, status: "missing" }));
    extra.push(...gapTyped.slice(gapTarget.length));
    gapTarget = []; gapTyped = [];
  };
  while (i < target.length || j < input.length) {
    if (i < target.length && j < input.length && same(target[i], input[j])) {
      flush(); tokens.push({ text: target[i], status: "correct" }); i++; j++;
    } else if (j < input.length && (i === target.length || table[i * width + j + 1] >= table[(i + 1) * width + j])) gapTyped.push(input[j++]);
    else gapTarget.push(target[i++]);
  }
  flush();
  const correct = tokens.filter(token => token.status === "correct").length;
  return { tokens, extra, correct, total: target.length, perfect: correct === target.length && extra.length === 0 };
}

/** "_ _ _ _ _?" — one blank per word, keeping the sentence's own punctuation, for the hint mode. */
export function dictationHint(sentence: string): string {
  return sentence.split(/\s+/u).map(word => word.replace(/[\p{L}\p{N}'’-]+/gu, "___")).join(" ");
}

export type DictationProgress = Partial<Record<DictationLevel, { sentences: number; perfect: number }>>;
export const dictationProgressKey = (account: string) => `lewa:dictation-progress:${account}`;

export function readDictationProgress(account: string): DictationProgress {
  try {
    const value: unknown = JSON.parse(window.localStorage.getItem(dictationProgressKey(account)) ?? "{}");
    return value && typeof value === "object" ? value as DictationProgress : {};
  } catch { return {}; }
}

export function addDictationProgress(progress: DictationProgress, level: DictationLevel, perfect: boolean): DictationProgress {
  const current = progress[level] ?? { sentences: 0, perfect: 0 };
  return { ...progress, [level]: { sentences: current.sentences + 1, perfect: current.perfect + (perfect ? 1 : 0) } };
}
