"use client";
import Link from "next/link";
import { useMemo, useRef, useState, type ReactNode } from "react";
import Icon from "@/components/site-icon";
import type { Deck, DeckDetail } from "@/lib/flashcards";
import { planThemeDecks, sameCardFront, vocabularyFor, type VocabularyItem } from "@/lib/writing-vocabulary";
import { InfoTip } from "./info-tip";
import styles from "./writing.module.css";

export function VocabularyExample({ text, term }: { text: string; term: string }) {
  const phrase = term.split(" (")[0].trim();
  const index = text.toLowerCase().indexOf(phrase.toLowerCase());
  if (!phrase) return <>{text}</>;
  // Examples can use a different verb form or only one alternative from the phrase.
  if (index < 0) {
    const words = new Set(phrase.toLowerCase().match(/[a-z]{4,}/g));
    return <>{text.split(/([a-z]+)/i).map((word, i) =>
      words.has(word.toLowerCase()) ? <strong key={i}>{word}</strong> : word)}</>;
  }
  return <>{text.slice(0, index)}<strong>{text.slice(index, index + phrase.length)}</strong>{text.slice(index + phrase.length)}</>;
}

type SaveState = "saved" | "exists" | "error";

async function flashcards<T>(path: string, signal: AbortSignal, body?: object): Promise<T> {
  const response = await fetch(`/api/flashcards/${path}`, { signal, cache: "no-store",
    ...(body && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }) });
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    throw new Error(problem?.detail || problem?.title || "Chưa kết nối được bộ thẻ.");
  }
  return response.json();
}

/** Topic phrases for the current task, with an optional save into one of the learner's own decks. */
export default function WritingTaskVocabulary({ text, genre, authenticated, compact = false, embedded = false, personal }: {
  /** English topic, title and prompt of the task, or the learner's own topic. */
  text: string; genre?: string; authenticated: boolean; compact?: boolean;
  /** Inside the result page's "Từ vựng" section: a sub-heading instead of its own card. */ embedded?: boolean; personal?: ReactNode;
}) {
  const vocabulary = useMemo(() => vocabularyFor(text, genre), [text, genre]);
  const groups = [...vocabulary.themes, ...(vocabulary.genre ? [vocabulary.genre] : [])];
  const [selected, setSelected] = useState<string[]>([]);
  const [decks, setDecks] = useState<Deck[] | null>(null);
  // "topic" = one deck per vocabulary group, created on save when the learner has none with that name.
  const [deckId, setDeckId] = useState<number | "topic">("topic");
  const [states, setStates] = useState<Record<string, SaveState>>({});
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);
  const [groupKey, setGroupKey] = useState<string | null>(null);
  if (!groups.length) return embedded ? personal : null;
  const current = groups.find(group => group.key === groupKey) ?? groups[0];
  const personalVisible = !!personal && groupKey === "personal";
  const all = groups.flatMap(group => group.items);

  async function openSaving() {
    if (active.current) return;
    const controller = new AbortController(); active.current = controller;
    setBusy(true); setError("");
    try {
      const owned = (await flashcards<Deck[]>("decks", controller.signal)).filter(deck => deck.canEdit);
      setDecks(owned); setDeckId("topic");
    } catch (problem) { setError(problem instanceof Error ? problem.message : "Chưa tải được bộ thẻ."); }
    finally { active.current = null; setBusy(false); }
  }

  const plans = decks && deckId === "topic" ? planThemeDecks(selected, groups, decks) : [];
  const newDecks = plans.filter(plan => plan.deckId === null).map(plan => plan.title);

  async function save() {
    if (active.current || !decks || !selected.length) return;
    const controller = new AbortController(); active.current = controller;
    setBusy(true); setMessage(""); setError("");
    let saved = 0, existing = 0, failed = 0, created = 0;
    const targets = deckId === "topic" ? plans : [{ title: "", deckId, terms: selected }];
    try {
      for (const target of targets) {
        let id = target.deckId;
        if (id === null) {
          const deck = await flashcards<Deck>("decks", controller.signal,
            { title: target.title, description: "Cụm từ gợi ý theo chủ đề từ trang Luyện viết của LEWA." });
          id = deck.deckId; created++; setDecks(old => old ? [...old, deck] : [deck]);
        }
        const detail = await flashcards<DeckDetail>(`decks/${id}`, controller.signal);
        for (const term of target.terms) {
          const entry = all.find(candidate => candidate.term === term) as VocabularyItem;
          if (detail.cards.some(card => sameCardFront(card.frontText, entry.term))) {
            existing++; setStates(old => ({ ...old, [term]: "exists" })); continue;
          }
          try {
            await flashcards(`decks/${id}/cards`, controller.signal, { frontText: entry.term, backText: entry.meaning, exampleSentence: entry.example });
            saved++; setStates(old => ({ ...old, [term]: "saved" }));
          } catch { failed++; setStates(old => ({ ...old, [term]: "error" })); }
        }
      }
      setSelected([]);
      setMessage(`${created ? `Đã tạo ${created} bộ mới · ` : ""}Đã thêm ${saved} thẻ · ${existing} thẻ đã có trong bộ · ${failed} thẻ chưa lưu.`);
    } catch (problem) { setError(problem instanceof Error ? problem.message : "Chưa lưu được thẻ."); }
    finally { active.current = null; setBusy(false); }
  }

  const stateLabel: Record<SaveState, string> = { saved: "Đã lưu", exists: "Đã có trong bộ", error: "Chưa lưu được" };
  const source = <InfoTip kind="help" label="Danh sách này lấy từ đâu?">
    <span>Cụm từ thông dụng do LEWA soạn theo chủ đề và dạng bài, chọn theo từ khóa trong đề.</span>
    <span>Không phải bắt buộc: chỉ dùng cụm nào hợp với ý bạn muốn viết.</span></InfoTip>;
  const list = (group: typeof current) => (
      <ul className={styles.vocabularyList}>{group.items.map(entry => <li key={entry.term}>
        <div>{authenticated && decks !== null && states[entry.term] !== "saved" && states[entry.term] !== "exists"
          ? <label className={styles.checkbox}><input type="checkbox" disabled={busy} checked={selected.includes(entry.term)}
            onChange={event => setSelected(old => event.target.checked ? [...old, entry.term] : old.filter(term => term !== entry.term))} />
            <strong lang="en">{entry.term}</strong></label>
          : <strong lang="en">{entry.term}</strong>}
        {states[entry.term] && <span className={styles.pill}>{stateLabel[states[entry.term]]}</span>}
        </div>
        <span>{entry.meaning}</span>
        <p lang="en" className={styles.hint}><VocabularyExample term={entry.term} text={entry.example} /></p>
      </li>)}</ul>
  );
  const saving = <>
    {authenticated && (decks === null
      ? <button type="button" className={styles.secondaryButton} disabled={busy} onClick={() => void openSaving()}><Icon name="cards" /> {busy ? "Đang tải bộ thẻ…" : "Chọn cụm để lưu vào Flashcards"}</button>
      : <><div className={styles.editActions}>
        <label>Lưu vào <select className={styles.targetSelect} value={deckId} disabled={busy}
          onChange={event => setDeckId(event.target.value === "topic" ? "topic" : Number(event.target.value))}>
          <option value="topic">Bộ theo chủ đề</option>
          {decks.map(deck => <option value={deck.deckId} key={deck.deckId}>{deck.title}{deck.isAdminDeck ? " (bộ chia sẻ)" : ""}</option>)}
        </select></label>
        <button className={styles.submit} type="button" disabled={busy || !selected.length} onClick={() => void save()}>
          {busy ? "Đang lưu…" : `Lưu cụm đã chọn (${selected.length})`}</button>
      </div>
      {deckId === "topic" && <p className={styles.hint} role="status">{!selected.length ? "Mỗi chủ đề sẽ có một bộ riêng, ví dụ “Từ vựng: " + groups[0].label + "”. Bộ trùng tên đã có thì dùng lại."
        : plans.map(plan => `${plan.title} (${plan.terms.length} cụm${plan.deckId === null ? ", bộ mới" : ""})`).join(" · ")}
        {newDecks.length > 0 && ` — sẽ tạo ${newDecks.length} bộ mới khi bạn bấm lưu.`}</p>}
      </>)}
    {error && <p className={styles.error} role="alert">{error}</p>}
    {message && <p className={styles.hint} role="status">{message}</p>}
  </>;
  if (!embedded) return <section className={`${styles.feedback} ${styles.taskVocabulary}`} aria-labelledby="writing-vocabulary-heading" aria-busy={busy}>
    <div className={styles.toolbar}>
      <div className={styles.sectionHeading}><span className={styles.icon}><Icon name="book" /></span>
        <h2 id="writing-vocabulary-heading">Từ vựng cho đề này{source}</h2></div>
      {authenticated && <Link href="/flashcards" prefetch={false}>Mở Flashcards</Link>}
    </div>
    {groups.map(group => <details key={group.key} open={!compact}>
      <summary>{group.label} <span className={styles.pill}>{group.items.length}</span></summary>
      {list(group)}
    </details>)}
    {saving}
  </section>;

  return <div className={styles.wordLayout}>
    <aside className={styles.wordOptions} aria-label="Nhóm từ vựng">
      <h3><Icon name="filter" /> Nhóm từ vựng</h3>
      {personal && <button type="button" aria-pressed={personalVisible} onClick={() => setGroupKey("personal")}><Icon name="writing" /> Từ bài của bạn</button>}
      <h4>Gợi ý cho chủ đề này{source}</h4>
      {groups.map(group => <button type="button" key={group.key} aria-pressed={!personalVisible && current.key === group.key}
        onClick={() => setGroupKey(group.key)}>{group.label}<span>{group.items.length}</span></button>)}
    </aside>
    <div hidden={!personalVisible}>{personal}</div>
    <section hidden={personalVisible} aria-labelledby="writing-vocabulary-heading" aria-busy={busy}>
      <div className={styles.wordHeading}>
        <h3 id="writing-vocabulary-heading">{current.label} ({current.items.length})</h3>
        {authenticated && saving}
      </div>
      {list(current)}
    </section>
  </div>;
}
