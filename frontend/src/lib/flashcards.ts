export type Deck = { deckId: number; title: string; description: string | null; cardCount: number; dueCount: number; canEdit: boolean; isAdminDeck: boolean; courseId?: number | null; courseTitle?: string | null; recallCount?: number };
export type Flashcard = { cardId: number; deckId: number; frontText: string; backText: string; exampleSentence: string | null; intervalDays: number; repetition: number; nextReviewAt: string | null; updatedAt: string; isDue: boolean };
export type DeckDetail = { deck: Deck; cards: Flashcard[] };
export type DueFlashcard = { card: Flashcard; deckTitle: string };

export function pronounceFlashcard(text: string, language: string, onIssue: (message: string) => void) {
  if (!text.trim()) return;
  if (!("speechSynthesis" in window)) { onIssue("Trình duyệt chưa hỗ trợ đọc từ."); return; }
  onIssue("");
  window.speechSynthesis.cancel();
  const speech = new SpeechSynthesisUtterance(text);
  speech.lang = language;
  speech.rate = .9;
  speech.onerror = event => {
    if (event.error !== "canceled" && event.error !== "interrupted") onIssue("Chưa phát được giọng đọc trên trình duyệt.");
  };
  window.speechSynthesis.speak(speech);
}

/** Shared CEFR vocabulary decks created by backend/scripts/import_cefr_decks.py, e.g. "Từ vựng A1 · CEFR-J · phần 1/3". */
const cefrTitle = /^Từ vựng (A1|A2|B1|B2|C1|C2) · CEFR-J · phần ([1-9]\d?)\/([1-9]\d?)$/u;
export const COPY_SUFFIX = " (bản sao riêng)";

export function cefrDeckInfo(deck: Pick<Deck, "title" | "isAdminDeck" | "canEdit">) {
  const match = deck.isAdminDeck && !deck.canEdit ? cefrTitle.exec(deck.title) : null;
  return match ? { level: match[1], part: Number(match[2]), parts: Number(match[3]) } : null;
}

/** Splits the library into CEFR level decks (by level, in part order) and every other deck. */
export function splitCefrDecks<T extends Deck>(decks: readonly T[]) {
  const levels = new Map<string, { deck: T; part: number; parts: number; copied: boolean }[]>();
  const others: T[] = [];
  const ownTitles = new Set(decks.filter(deck => deck.canEdit).map(deck => deck.title));
  for (const deck of decks) {
    const info = cefrDeckInfo(deck);
    if (!info) { others.push(deck); continue; }
    const list = levels.get(info.level) ?? [];
    list.push({ deck, part: info.part, parts: info.parts, copied: ownTitles.has(deck.title + COPY_SUFFIX) });
    levels.set(info.level, list);
  }
  for (const list of levels.values()) list.sort((a, b) => a.part - b.part);
  const order = ["A1", "A2", "B1", "B2", "C1", "C2"];
  return { levels: [...levels.entries()].sort(([a], [b]) => order.indexOf(a) - order.indexOf(b)), others };
}
