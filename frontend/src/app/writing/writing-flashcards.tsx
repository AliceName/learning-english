import { useEffect, useRef, useState } from "react";
import type { Deck } from "@/lib/flashcards";
import { dictionaryGloss, dictionaryLookupWord } from "@/lib/writing-practice";
import { cardMeaning, cleanExample, ownDeckNamed, WRITING_DECK_TITLE } from "@/lib/writing-vocabulary";
import { InfoTip } from "./info-tip";
import { VocabularyExample } from "./writing-task-vocabulary";
import styles from "./writing.module.css";

type Candidate = { term: string; context: string; source: "correction" | "original" | "upgrade"; reason: string; similarCardId: number | null; example?: string | null };
type DraftCard = Candidate & {
  selected: boolean; frontText: string; backText: string; exampleSentence: string; meaningFromDictionary?: boolean; meaningChecked?: boolean;
  /** A phrase with no prepared meaning: the dictionary would only know its first word. */ phraseNeedsMeaning?: boolean;
  saved?: string; error?: string;
};

async function request<T>(path: string, signal: AbortSignal, body?: object): Promise<T> {
  const response = await fetch(`/api/flashcards/${path}`, {
    signal, cache: "no-store",
    ...(body && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  });
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    throw new Error(problem?.detail || problem?.title || "Chưa kết nối được bộ thẻ.");
  }
  return response.json();
}

export default function WritingFlashcards({ submissionId, versionNumber, targetCefr, emptyReason, flaggedSentences = [] }: {
  submissionId: number; versionNumber?: number | null; targetCefr?: string | null;
  /** Learner sentences the AI suggested changes in; they are never used as card examples. */
  flaggedSentences?: readonly string[];
  /** Shown when nothing in the essay can become a card, so the empty list is explained. */
  emptyReason?: string;
}) {
  const [cards, setCards] = useState<DraftCard[] | null>(null);
  const [decks, setDecks] = useState<Deck[]>([]);
  // "writing" = the proposed deck "Từ vựng từ bài viết": reused if it exists, created on the first save otherwise.
  const [deckId, setDeckId] = useState<number | "writing">("writing");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  const selected = cards?.filter(card => card.selected && !card.saved) ?? [];
  const writingDeck = ownDeckNamed(decks, WRITING_DECK_TITLE);
  const ready = selected.length > 0 && selected.every(card => card.frontText.trim() && card.backText.trim());

  function update(term: string, patch: Partial<DraftCard>) {
    setCards(current => current?.map(card => card.term === term ? { ...card, ...patch } : card) ?? null);
  }

  async function load() {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true); setError(""); setMessage("");
    try {
      const [suggestions, available] = await Promise.all([
        request<{ submissionId: number; items: Candidate[] }>(`writing/${submissionId}`, controller.signal),
        request<Deck[]>("decks", controller.signal),
      ]);
      if (suggestions.submissionId !== submissionId) throw new Error("Chưa xác minh được phiên bản nguồn.");
      const owned = available.filter(deck => deck.canEdit);
      setDecks(owned); setDeckId("writing");
      const drafts = suggestions.items.map(item => {
        const meaning = cardMeaning(item.term);
        return {
          ...item, selected: false, frontText: item.term,
          // A prepared meaning for known phrases; the dictionary only for words; otherwise the learner writes it.
          backText: meaning && meaning !== "dictionary" ? meaning : "",
          meaningChecked: meaning !== "dictionary", phraseNeedsMeaning: meaning === null,
          // Correction cards use the corrected sentence; the learner's own sentence only when the AI flagged nothing in it.
          exampleSentence: cleanExample(item.source === "original" ? item.context : item.example ?? "", flaggedSentences),
        };
      });
      setCards(drafts);
      void prefillMeanings(drafts.filter(draft => cardMeaning(draft.term) === "dictionary").slice(0, 12), controller.signal);
    } catch (problem) {
      if (!controller.signal.aborted) setError(problem instanceof Error ? problem.message : "Chưa tải được gợi ý.");
    } finally { active.current = null; if (!controller.signal.aborted) setBusy(false); }
  }

  // Meanings come from the app's own en-vi dictionary (only the word is sent, never the essay).
  // They are a starting point: the learner keeps or edits them before saving.
  async function prefillMeanings(drafts: DraftCard[], signal: AbortSignal) {
    await Promise.all(drafts.map(async draft => {
      const checked = () => { if (!signal.aborted) update(draft.term, { meaningChecked: true }); };
      try {
        const response = await fetch(`/api/vocabulary?word=${encodeURIComponent(dictionaryLookupWord(draft.term))}&direction=en-vi`, { cache: "no-store", signal });
        if (!response.ok) return checked();
        const gloss = dictionaryGloss(await response.json(), draft.term).slice(0, 1000);
        if (!gloss || signal.aborted) return checked();
        setCards(current => current?.map(card => card.term === draft.term && !card.backText.trim()
          ? { ...card, backText: gloss, meaningFromDictionary: true, meaningChecked: true } : card) ?? null);
      } catch { checked(); /* No dictionary meaning: the learner writes it. */ }
    }));
  }

  async function save() {
    if (active.current || !ready) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true); setMessage("");
    let saved = 0, existing = 0, failed = 0, created = false;
    try {
      let target = deckId === "writing" ? writingDeck?.deckId ?? null : deckId;
      if (target === null) {
        try {
          const deck = await request<Deck>("decks", controller.signal,
            { title: WRITING_DECK_TITLE, description: "Từ và cụm từ lấy từ các bài bạn đã nộp ở trang Luyện viết của LEWA." });
          target = deck.deckId; created = true; setDecks(old => [...old, deck]);
        } catch (problem) {
          if (!controller.signal.aborted) setError(problem instanceof Error ? problem.message : "Chưa tạo được bộ thẻ.");
          return;
        }
      }
      for (const card of selected) {
        try {
          const result = await request<{ alreadySaved: boolean }>(`decks/${target}/writing/${submissionId}`, controller.signal, {
            sourceTerm: card.term, frontText: card.frontText, backText: card.backText, exampleSentence: card.exampleSentence,
          });
          if (result.alreadySaved) existing++; else saved++;
          update(card.term, { selected: false, saved: result.alreadySaved ? "Đã có thẻ trùng nội dung" : "Đã lưu", error: undefined });
        } catch (problem) {
          if (controller.signal.aborted) return;
          failed++;
          update(card.term, { error: problem instanceof Error ? problem.message : "Chưa lưu được thẻ." });
        }
      }
      setMessage(`${created ? `Đã tạo bộ “${WRITING_DECK_TITLE}” · ` : ""}Đã thêm ${saved} thẻ · ${existing} thẻ đã có · ${failed} thẻ chưa lưu.`);
    } finally { active.current = null; if (!controller.signal.aborted) setBusy(false); }
  }

  return <div className={styles.vocabularyPart} aria-labelledby="writing-cards-heading" aria-busy={busy}>
    <h3 id="writing-cards-heading">Từ bài của bạn<InfoTip kind="help" label="Từ được chọn thế nào?">
      <span>Chỉ lấy từ các chỗ AI sửa chính tả, chọn từ, giới từ; các cụm thông dụng bạn đã dùng trong bài; và từ trong gợi ý nâng cấp.</span>
      <span>Lỗi ngữ pháp (chia động từ, số nhiều, mạo từ) không làm thành thẻ.</span>
      <span>Nghĩa gợi ý lấy từ danh sách cụm từ và từ điển LEWA; hãy giữ nghĩa đúng với câu của bạn.</span></InfoTip></h3>
    <p className={styles.hint}>{versionNumber ? `Phiên bản ${versionNumber}` : `Bài #${submissionId}`}
      {targetCefr ? ` · CEFR mục tiêu ${targetCefr}` : ""}</p>
    {cards === null && <button type="button" disabled={busy} onClick={() => void load()}>{busy ? "Đang tìm…" : "Tìm gợi ý từ bài đã lưu"}</button>}
    {error && <p className={styles.error} role="alert">{error}</p>}
    {cards?.length === 0 && <p role="status">Bài này chưa có từ nào để làm thẻ. {emptyReason} Bạn có thể lưu cụm từ ở phần “Gợi ý cho chủ đề này”.</p>}
    {!!cards?.length && <>
      <div className={styles.writingCardGrid}>
        {cards.map(card => <article className={styles.change} key={card.term}>
          <div className={styles.toolbar}><h3 lang="en">{card.term}</h3>
            <span className={styles.pill}>{card.saved ?? (card.similarCardId ? "Có thẻ tương tự" : "Chưa lưu")}</span></div>
          <p className={styles.hint}>{card.reason}</p>
          <p className={styles.hint}>Câu trong bài đã nộp</p>
          <blockquote lang="en"><VocabularyExample text={card.context} term={card.term} /></blockquote>
          {card.backText.trim() && <p>{card.backText}</p>}
          {!card.saved && <>
            <label className={styles.checkbox}><input type="checkbox" disabled={busy} checked={card.selected}
              onChange={event => update(card.term, { selected: event.target.checked })} /> Chọn lưu {card.term}</label>
            <details><summary>Xem và sửa nội dung thẻ</summary>
              <div className={styles.writingCardFields}>
                <label>Mặt trước<input lang="en" maxLength={500} disabled={busy} value={card.frontText}
                  onChange={event => update(card.term, { frontText: event.target.value })} /></label>
                <label>Nghĩa hoặc mặt sau<textarea rows={2} maxLength={1000} disabled={busy} value={card.backText}
                  onChange={event => update(card.term, { backText: event.target.value, meaningFromDictionary: false })} /></label>
                {card.meaningFromDictionary && <p className={styles.hint}>Gợi ý từ từ điển — xóa bớt nghĩa không hợp ngữ cảnh.</p>}
                {!card.backText.trim() && card.meaningChecked && <p className={styles.hint}>{card.phraseNeedsMeaning
                  ? "Đây là cụm từ: hãy tự điền nghĩa của cả cụm (từ điển chỉ có nghĩa của từng từ)." : "Từ điển chưa có nghĩa cho từ này; hãy tự điền."}</p>}
                {!card.exampleSentence.trim() && card.source === "original" && <p className={styles.hint}>Câu trong bài còn gợi ý sửa nên không dùng làm ví dụ; hãy viết một câu đúng.</p>}
                <label>Câu ví dụ<textarea lang="en" rows={2} maxLength={1000} disabled={busy} value={card.exampleSentence}
                  onChange={event => update(card.term, { exampleSentence: event.target.value })} /></label>
              </div>
            </details>
          </>}
          {card.error && <p className={styles.error} role="alert">{card.error}</p>}
        </article>)}
      </div>
      <div className={styles.editActions}>
        <label>Lưu vào <select className={styles.targetSelect} value={deckId} disabled={busy}
          onChange={event => setDeckId(event.target.value === "writing" ? "writing" : Number(event.target.value))}>
          <option value="writing">{WRITING_DECK_TITLE}</option>
          {decks.filter(deck => deck.deckId !== writingDeck?.deckId).map(deck =>
            <option value={deck.deckId} key={deck.deckId}>{deck.title}{deck.isAdminDeck ? " (bộ chia sẻ)" : ""}</option>)}
        </select></label>
        <button className={styles.submit} type="button" disabled={busy || !ready} onClick={() => void save()}>
          {busy ? "Đang lưu…" : `Lưu thẻ đã chọn (${selected.length})`}
        </button>
      </div>
      {deckId === "writing" && !writingDeck && <p className={styles.hint}>Đề xuất: gom từ của các bài viết vào một bộ riêng. Bộ “{WRITING_DECK_TITLE}” sẽ được tạo khi bạn bấm lưu.</p>}
      {decks.some(deck => deck.deckId === deckId && deck.isAdminDeck)
        && <p className={styles.hint}>Nội dung và câu ví dụ lưu vào bộ chia sẻ có thể được người học khác xem.</p>}
      {message && <p className={styles.hint} role="status">{message}</p>}
    </>}
  </div>;
}
