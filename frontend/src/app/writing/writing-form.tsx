"use client";

import { recordLearningInteraction, notifyLearningActivity } from "@/lib/learning-activity";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { flushSync } from "react-dom";
import Icon from "@/components/site-icon";
import BookmarkButton from "@/components/bookmarks/bookmark-button";
import { InfoTip } from "./info-tip";
import { GuidancePanel, WritingModes, WritingReference, modeLabels } from "./writing-modes";
import type { WritingMode, WritingHint } from "@/lib/writing";
import { isCefrLevel, isWritingResult, sameWritingCoverage, sameWritingTask, writingFeedbackEligible, taskWordGuidance, type WritingResult, type WritingTask } from "@/lib/writing";
import { diffWritingText } from "@/lib/writing-diff";
import { applyWritingEdits, currentEditPosition, editInDraft, writingEdits } from "@/lib/writing-revision";
import { writingInputIssue, type WritingCapabilities } from "@/lib/writing-capabilities";
import { clearWritingDraft, loadPreviousWritingDraft, loadWritingDraft, restorePreviousWritingDraft,
  saveWritingDraft, writingDraftStorage } from "@/lib/writing-draft";
import { writingAuthHref } from "@/lib/writing-return";
import { restoreWritingReview, writingCategoryLabels, writingReviewItems, writingReviewStatuses, writingReviewTypes, writingReviewView,
  type WritingReviewDecision, type WritingReviewItem, type WritingReviewStatus, type WritingReviewType } from "@/lib/writing-review";
import { hideAnswerFirst, locateSentence, nextSteps, practiceOrder, progressiveReview, revealLimit, reviewExhausted, revisedSentences, sentenceShades, suggestedMinutes, targetAboveTask, versionProgress } from "@/lib/writing-practice";
import { useWritingPreflight, watchWritingCapabilities } from "./use-writing-preflight";
import { RevisionChecklist, RevisionChecklistPanel, SelfCheck, TaskPrompt, VersionProgressCard } from "./writing-practice-panels";
import WritingComparison, { DiffText, visibleEdit, WritingSummary, WritingTabs, WritingOverview, type WritingTab } from "./writing-comparison";
import WritingHistoryPanel from "./writing-history";
import WritingFlashcards from "./writing-flashcards";
import WritingUpgrades from "./writing-upgrades";
import WritingTaskVocabulary from "./writing-task-vocabulary";
import { emptyVocabularyReason } from "@/lib/writing-vocabulary";
import WritingTaskLibrary, { taskLevels } from "./writing-task-library";
import { grammarFocus } from "@/lib/grammar-library";
import styles from "./writing.module.css";

const criterionLabels = { content: "Nội dung & bám đề", organization: "Tổ chức & mạch lạc",
  vocabulary: "Từ vựng & văn phong", grammar: "Giải thích chỉnh sửa ngữ pháp" };

const taskBands: Record<string, string> = { Beginner: "A1–A2", Intermediate: "B1–B2", Advanced: "C1–C2" };

const standingWarning = /^(CEFR là ước lượng thử nghiệm|CEFR không xét độ bám đề|Bản sửa là gợi ý thử nghiệm|Chưa có gợi ý thay đổi không có nghĩa|Một số gợi ý sửa rủi ro|Gợi ý sửa do AI bên ngoài)/u;

export default function WritingForm({ authenticated, unavailable, userId = null, targetLevel = null, draftBaseId = null, initialResult = null, initialNotice = "", initialTask = null, draftTaskId = null, custom = false }: {
  authenticated: boolean; unavailable: boolean; userId?: number | null; draftBaseId?: number | null;
  initialResult?: WritingResult | null; initialNotice?: string;
  initialTask?: WritingTask | null; draftTaskId?: string | null; custom?: boolean; targetLevel?: string | null;
}) {
  const [task, setTask] = useState<WritingTask | null>(initialResult?.task ?? initialTask);
  const [checkedRequirements, setCheckedRequirements] = useState<number[]>([]);
  const [restart, setRestart] = useState(false);
  const [topic, setTopic] = useState(initialResult?.topic ?? initialTask?.title ?? "");
  const [text, setText] = useState(initialResult?.originalText ?? "");
  // New essays ask for grammar suggestions by default; a saved essay keeps the mode it was checked with.
  const [mode, setMode] = useState<WritingMode>(initialResult?.mode === "practice" ? "practice" : "assessment");
  // Consent never lives in a draft or a saved submission.
  const [corrections, setCorrections] = useState(!initialResult || !!initialResult.guidance || initialResult.correctedText != null);
  const [continued, setContinued] = useState(false);
  const [requestId, setRequestId] = useState<string>();
  const [pending, setPending] = useState(false);
  const [feedbackPending, setFeedbackPending] = useState(false);
  const [feedbackNotice, setFeedbackNotice] = useState("");
  const [notice, setNotice] = useState(initialNotice);
  const [showAnnotations, setShowAnnotations] = useState(true);
  const [result, setResult] = useState<WritingResult | null>(initialResult);
  const [baseId, setBaseId] = useState(initialResult?.submissionId ?? draftBaseId);
  const [draftReady, setDraftReady] = useState(false);
  const [draftStatus, setDraftStatus] = useState("");
  const [previousDraft, setPreviousDraft] = useState(false);
  const [capabilities, setCapabilities] = useState<WritingCapabilities | null>();
  const [capabilityRetry, setCapabilityRetry] = useState(0);
  const [capabilityCheck, setCapabilityCheck] = useState<"idle" | "checking" | "done">("idle");
  const [decisions, setDecisions] = useState<WritingReviewDecision[]>([]);
  const [typeFilter, setTypeFilter] = useState<WritingReviewType | "all">("all");
  const [statusFilter, setStatusFilter] = useState<WritingReviewStatus | "all">("all");
  const [comparison, setComparison] = useState<WritingResult | null>(null);
  const [compareNotice, setCompareNotice] = useState("");
  const [partialConsent, setPartialConsent] = useState<{ text: string; corrections: boolean } | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const [showAllSuggestions, setShowAllSuggestions] = useState(false);
  // While printing, every suggestion and answer is shown so the PDF is a complete record of this version.
  const [tab, setTab] = useState<WritingTab>("essay");
  const [highlight, setHighlight] = useState<string | null>(null);
  const [printing, setPrinting] = useState(false);
  // "Nên làm tiếp" can narrow the suggestion list to the error kinds behind one step.
  const [stepFocus, setStepFocus] = useState<{ key: string; title: string; categories: string[] } | null>(null);
  const [shownAnswers, setShownAnswers] = useState<string[]>([]);
  const [selfFixNotice, setSelfFixNotice] = useState("");
  const inFlight = useRef(false);
  const resultHeading = useRef<HTMLHeadingElement>(null);
  const editor = useRef<HTMLTextAreaElement>(null);
  const started = useRef(0);
  const mounted = useRef(true);
  const activeRequest = useRef<AbortController | null>(null);
  const comparisonRequest = useRef<AbortController | null>(null);
  const composing = !result || continued;
  const localCorrections = corrections;
  const serviceReady = capabilities?.status === "ready";
  const serviceUnavailable = capabilities === null || capabilities?.status === "unavailable";
  const needsPreflight = authenticated && draftReady && composing && !pending && !requestId && !!text.trim();
  const preflight = useWritingPreflight(text, localCorrections, needsPreflight && serviceReady);
  const preflightFailed = Boolean(preflight.current?.error);
  const words = text.trim() ? text.trim().split(/\s+/u).length : 0;
  const changed = result !== null && (result.originalText !== text || (result.topic ?? "") !== topic.trim()
    || (result.correctedText != null || !!result.guidance) !== corrections);
  const editMap = useMemo(() => result ? writingEdits(result) : { edits: [], unmapped: 0 }, [result]);
  const reviewItems = useMemo(() => writingReviewItems(result?.errors ?? [], editMap.edits), [result, editMap]);
  const review = useMemo(() => writingReviewView(reviewItems, decisions, typeFilter, statusFilter), [reviewItems, decisions, typeFilter, statusFilter]);
  const allEntries = useMemo(() => writingReviewView(reviewItems, decisions, "all", "all").visible, [reviewItems, decisions]);
  const typeCounts = useMemo(() => reviewItems.reduce((counts, item) => counts.set(item.type, (counts.get(item.type) ?? 0) + 1),
    new Map<WritingReviewType, number>()), [reviewItems]);
  const steps = useMemo(() => result ? nextSteps(result) : [], [result]);
  // Standing caveats go behind a "!" icon; CEFR caveats sit on the CEFR card. Specific warnings stay visible.
  const generalWarnings = (result?.warnings ?? []).filter(warning => standingWarning.test(warning) && !warning.startsWith("CEFR"));
  const specificWarnings = (result?.warnings ?? []).filter(warning => !standingWarning.test(warning));
  // Show a few undecided suggestions at a time (Write & Improve-style), in text order.
  const focused = useMemo(() => stepFocus && !printing
    ? review.visible.filter(item => item.explanations.some(explanation => stepFocus.categories.includes(explanation.category))) : review.visible,
  [review.visible, stepFocus, printing]);
  const practice = useMemo(() => progressiveReview(practiceOrder(focused), revealLimit((result?.task ?? task)?.level),
    showAllSuggestions || printing || stepFocus !== null), [focused, result?.task, task, showAllSuggestions, printing, stepFocus]);
  const shownIds = useMemo(() => new Set(practice.shown.map(item => item.id)), [practice]);
  // Sentence shading uses every suggestion, including those not revealed yet.
  const statusById = useMemo(() => new Map(allEntries.map(item => [item.id, item.status])), [allEntries]);
  const shades = useMemo(() => result ? sentenceShades(result.originalText, result.errors, allEntries) : [], [result, allEntries]);
  const [sentenceFocus, setSentenceFocus] = useState<number | null>(null);
  const accepted = decisions.filter(decision => decision.status === "accepted").map(decision => decision.id);
  const managedText = result ? applyWritingEdits(result.originalText, editMap.edits, accepted) : "";
  const draftPositionsKnown = text === managedText;
  const canReview = draftReady && !pending && !feedbackPending;
  const canChooseEdits = canReview && draftPositionsKnown;
  // After hand edits the exact positions are gone, but an edit can still be applied where the learner did not touch it.
  // One word diff per draft change, shared by every suggestion card.
  const draftDiff = useMemo(() => text === managedText ? undefined : diffWritingText(managedText, text), [managedText, text]);
  // A hand-edited draft may also contain accepted replacements. Compare against the submitted text for display only.
  const draftChanges = useMemo(() => {
    if (!result || draftPositionsKnown || !showAnnotations) return undefined;
    return managedText === result.originalText ? draftDiff : diffWritingText(result.originalText, text);
  }, [result, text, managedText, draftPositionsKnown, draftDiff, showAnnotations]);
  const draftEdit = (edit: WritingReviewItem["edit"]) =>
    result && edit && canReview ? editInDraft(result.originalText, text, edit, editMap.edits, accepted, draftDiff) : null;
  const lastDecision = decisions.at(-1);
  const comparisonDiff = useMemo(() => comparison && result ? diffWritingText(comparison.originalText, result.originalText) : null, [comparison, result]);
  const checked = preflight.current?.value;
  const inputIssue = writingInputIssue(checked?.inputAssessment);
  const partialSentences = checked?.canAnalyze ? checked.sentences.filter(sentence => sentence.status !== "ready") : [];
  const partialAccepted = partialConsent?.text === text && partialConsent.corrections === corrections;
  const taskScope = task?.id ?? draftTaskId;
  const editing = Boolean(result || task || custom);
  const returnTarget = baseId ? `/writing?submissionId=${baseId}` : taskScope ? `/writing?taskId=${taskScope}` : custom ? "/writing?custom=1" : "/writing";
  const principal = authenticated ? userId : null;
  // The experimental qualitative-feedback column is hidden while the runtime has it switched off.
  const showFeedbackPanel = !result?.guidance && (Boolean(result?.feedback) || capabilities?.feedbackStatus !== "disabled");
  const apiEnabled = capabilities?.status === "ready" && capabilities.apiEnabled === true;
  const practiceEnabled = capabilities?.status === "ready" && capabilities.practiceEnabled === true && capabilities.correctionsEnabled;
  const modeBlocked = mode === "practice" && !practiceEnabled;
  const feedbackMinWords = capabilities?.feedbackMinWords ?? 80;
  const feedbackMaxWords = capabilities?.feedbackMaxWords ?? 150;
  // Limits are only shown when something needs the learner's attention.
  const preflightProblem = !authenticated || preflightFailed || (checked != null && (!checked.canAnalyze
    || Boolean(inputIssue) || (checked.inputAssessment?.warnings.length ?? 0) > 0
    || (localCorrections && !checked.correctionsEnabled) || partialSentences.length > 0));
  // Use the check for this exact draft. A retry with an existing request ID may already be saved.
  const preflightBlocksSubmit = !requestId && (!serviceReady || !checked?.canAnalyze || !!inputIssue
    || (localCorrections && !checked.correctionsEnabled) || (partialSentences.length > 0 && !partialAccepted));
  const checking = needsPreflight && !serviceUnavailable && !preflight.current;

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      activeRequest.current?.abort(); comparisonRequest.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (unavailable) return;
    let disposed = false;
    const storage = writingDraftStorage();
    const restored = loadWritingDraft(storage, principal, baseId, taskScope);
    // Hydrate browser-only storage after the server-rendered form has mounted.
    queueMicrotask(() => {
      if (disposed) return;
      if (restored) {
        setTopic(restored.topic); setText(restored.text); setCorrections(restored.corrections); setMode(restored.mode ?? "assessment");
        setTask(restored.task ?? null); setCheckedRequirements(restored.checkedRequirements ?? []);
        setContinued(Boolean(restored.continued || (result && restored.text !== result.originalText)));
        setRequestId(restored.requestId);
        setDecisions(restoreWritingReview(restored, result?.submissionId, reviewItems));
        setShownAnswers(restored.baseSubmissionId === result?.submissionId ? restored.shownAnswers ?? [] : []);
        setDraftStatus("Đã khôi phục bản nháp trong phiên này. Bản nháp chưa phải bài đã lưu tài khoản.");
      }
      if (principal !== null) setPreviousDraft(Boolean(loadPreviousWritingDraft(storage, principal, baseId, taskScope)));
      setDraftReady(true);
    });
    return () => { disposed = true; };
    // Route/account changes remount the form. A successful save changes baseId
    // without rehydrating an old draft over the just-saved text.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!draftReady || unavailable || !editing) return;
    const persist = () => {
      const storage = writingDraftStorage();
      const matchesSaved = result !== null && result.submissionId === baseId && !changed;
      if (!requestId && !continued && !decisions.length && !shownAnswers.length
        && ((matchesSaved && !checkedRequirements.length) || (!text && !task && !topic && !corrections))) {
        clearWritingDraft(storage, principal, baseId, taskScope);
        setDraftStatus(matchesSaved ? `Đang xem bài #${baseId} đã lưu trong tài khoản.` : "Chưa có bản nháp.");
      } else {
        const saved = saveWritingDraft(storage, principal, { topic, text, corrections, mode, task, checkedRequirements, baseSubmissionId: baseId,
          review: decisions, shownAnswers, requestId, continued });
        setDraftStatus(saved ? "Bản nháp đã lưu trong phiên trình duyệt này; sẽ giữ khi đăng nhập hoặc tải lại."
          : "Không lưu được nháp trong trình duyệt. Hãy sao chép bài trước khi rời trang.");
      }
    };
    const timer = setTimeout(persist, 0);
    window.addEventListener("pagehide", persist);
    return () => { clearTimeout(timer); window.removeEventListener("pagehide", persist); };
  }, [draftReady, unavailable, principal, baseId, topic, text, corrections, mode, result, changed, task, checkedRequirements, taskScope, editing, decisions, shownAnswers, continued, requestId]);

  useEffect(() => {
    if (!authenticated) return;
    // A failed preflight can also mean the service stopped after this page opened.
    return watchWritingCapabilities(value => {
      setCapabilities(value);
      setCapabilityCheck(state => state === "checking" ? "done" : state);
    });
  }, [authenticated, capabilityRetry, preflightFailed]);

  // Suggestions are on by default; when the AI service runs without GEC, fall back to
  // CEFR-only instead of blocking the first submission.
  const correctionsUnavailable = serviceReady && !capabilities.correctionsEnabled;
  useEffect(() => {
    if (!correctionsUnavailable || mode !== "assessment") return;
    queueMicrotask(() => setCorrections(false));
  }, [correctionsUnavailable, mode]);

  // Reopening a later version loads the version it came from, for the progress card.
  const parentId = result?.parentSubmissionId ?? null;
  useEffect(() => {
    if (!authenticated || parentId === null || comparison !== null) return;
    void compareSubmission(parentId);
    // compareSubmission is stable enough here: it only reads refs and setters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [authenticated, parentId]);

  useEffect(() => {
    if (!pending) return;
    const timer = setInterval(() => setElapsed(Math.floor((Date.now() - started.current) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [pending]);

  function persistBeforeNavigation() { saveDraft(requestId); }

  function saveDraft(key?: string) {
    if (!unavailable && draftReady && editing) saveWritingDraft(writingDraftStorage(), principal, { topic, text, corrections, mode, task,
      checkedRequirements, baseSubmissionId: baseId, review: decisions, shownAnswers, requestId: key, continued });
  }

  function chooseMode(next: WritingMode) {
    setMode(next);
    setRequestId(undefined);
    setPartialConsent(null);
    setNotice("");
    setCorrections(next !== "assessment" || !correctionsUnavailable);
  }

  function editHint(hint: WritingHint) {
    if (!result || !canReview) return;
    const sentence = result.originalText.slice(hint.start, hint.end);
    const start = text === result.originalText ? hint.start : text.indexOf(sentence);
    setContinued(true);
    if (start < 0 || (text !== result.originalText && start !== text.lastIndexOf(sentence))) {
      setNotice("Câu này đã thay đổi hoặc xuất hiện nhiều lần. Hãy kiểm tra lại trong bản nháp.");
      requestAnimationFrame(() => editor.current?.focus());
      return;
    }
    const shift = start - hint.start;
    const from = hint.mode === "suggest" ? hint.targetStart : hint.start;
    const to = hint.mode === "suggest" ? hint.targetEnd : hint.end;
    requestAnimationFrame(() => locate(from + shift, to + shift));
  }

  function continueVersion() {
    if (!result || !draftReady || pending || feedbackPending) return;
    setTab("essay");
    setContinued(true);
    requestAnimationFrame(() => editor.current?.focus());
  }

  function discardDraft() {
    if (!clearWritingDraft(writingDraftStorage(), principal, baseId, taskScope)) {
      setNotice("Không xóa được nháp trong trình duyệt. Bài hiện tại vẫn được giữ; hãy kiểm tra quyền lưu trữ trước khi thử lại."); return;
    }
    setTopic(result?.topic ?? task?.title ?? ""); setText(result?.originalText ?? ""); setCheckedRequirements([]);
    setMode(result?.guidance ? "practice" : "assessment");
    setCorrections(!result || !!result.guidance || result.correctedText != null); setDecisions([]); setShownAnswers([]);
    setContinued(false); setRequestId(undefined);
    setDraftStatus("Đã bỏ bản nháp. Các bài đã lưu tài khoản vẫn được giữ.");
  }

  function recoverPreviousDraft() {
    if (principal === null || unavailable) return;
    const restored = restorePreviousWritingDraft(writingDraftStorage(), principal, baseId, taskScope);
    if (!restored) { setNotice("Chưa khôi phục được nháp cũ. Bài đang soạn vẫn được giữ."); return; }
    setTopic(restored.topic); setText(restored.text); setCorrections(restored.corrections); setMode(restored.mode ?? "assessment");
    setTask(restored.task ?? null); setCheckedRequirements(restored.checkedRequirements ?? []);
    setContinued(Boolean(restored.continued || (result && restored.text !== result.originalText)));
    setRequestId(restored.requestId);
    setDecisions(restoreWritingReview(restored, result?.submissionId, reviewItems)); setPreviousDraft(false);
    setShownAnswers(restored.baseSubmissionId === result?.submissionId ? restored.shownAnswers ?? [] : []);
    setDraftStatus("Đã khôi phục nháp của tài khoản trước lần đăng nhập này.");
  }

  function chooseEdit(item: WritingReviewItem, status: WritingReviewDecision["status"]) {
    if (!result || !canReview || decisions.some(decision => decision.id === item.id)) return;
    if (status === "accepted") {
      const span = draftEdit(item.edit);
      if (!item.edit || !span) return;
      const nextText = canChooseEdits ? applyWritingEdits(result.originalText, editMap.edits, [...accepted, item.id])
        : text.slice(0, span.start) + item.edit.after + text.slice(span.end);
      if (nextText.length > 12000) { setNotice("Bản sửa vượt giới hạn ký tự. Hãy chỉnh sửa thủ công."); return; }
      setRequestId(undefined);
      setContinued(true);
      setText(nextText);
    }
    setDecisions([...decisions, { id: item.id, status }]);
    if (statusFilter !== "all" && statusFilter !== status) {
      requestAnimationFrame(() => document.getElementById("writing-review-status")?.focus());
    }
  }

  function undoChoice() {
    if (!result || !canReview || !lastDecision) return;
    if (lastDecision.status === "accepted") {
      const edit = editMap.edits.find(item => item.id === lastDecision.id);
      const span = edit ? draftEdit(edit) : null;
      if (!edit || !span) { setNotice("Bạn đã sửa tay đúng chỗ này nên không hoàn tác tự động được. Hãy sửa lại trong bản nháp."); return; }
      setRequestId(undefined);
      setText(canChooseEdits ? applyWritingEdits(result.originalText, editMap.edits, accepted.filter(id => id !== lastDecision.id))
        : text.slice(0, span.start) + edit.before + text.slice(span.end));
    }
    setDecisions(decisions.slice(0, -1));
  }

  function locate(start: number, end: number) {
    // The DOM textarea collapses CRLF to LF, but the saved text uses raw UTF-16 offsets.
    const editorOffset = (offset: number) => text.slice(0, offset).replace(/\r\n/g, "\n").length;
    editor.current?.focus(); editor.current?.setSelectionRange(editorOffset(start), editorOffset(end));
    editor.current?.scrollIntoView({ behavior: "auto", block: "center" });
  }

  // Exact edit span while it is still untouched in the draft; otherwise the
  // suggestion's original sentence, found again in the hand-edited draft.
  function selfFix(id: string, edit: WritingReviewItem["edit"], suggestion: WritingResult["errors"][number]) {
    const span = (edit && draftPositionsKnown ? currentEditPosition(edit, editMap.edits, accepted) : draftEdit(edit))
      ?? locateSentence(text, suggestion.original, suggestion.sourceStart ?? edit?.start ?? 0);
    setSelfFixNotice(span ? "" : id);
    if (!span) return;
    continueVersion();
    requestAnimationFrame(() => locate(span.start, span.end));
  }

  function openSuggestion(id: string) {
    const heading = document.getElementById(`writing-suggestion-${id}`);
    const details = heading?.closest("details");
    if (details) details.open = true;
    heading?.focus();
  }

  async function compareSubmission(id: number) {
    comparisonRequest.current?.abort();
    const controller = new AbortController();
    comparisonRequest.current = controller;
    setCompareNotice("");
    try {
      const response = await fetch(`/api/writing/submissions/${id}`, { cache: "no-store", signal: AbortSignal.any([controller.signal, AbortSignal.timeout(12_000)]) });
      const value: unknown = await response.json();
      if (!mounted.current || controller.signal.aborted) return;
      if (!response.ok || !isWritingResult(value) || value.submissionId !== id) throw new Error("Invalid comparison");
      setComparison(value);
    } catch { if (mounted.current && !controller.signal.aborted) setCompareNotice("Chưa tải được bài đối chiếu. Bản nháp và kết quả hiện tại vẫn được giữ."); }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current) return;
    if (!text.trim()) { setNotice("Hãy viết bài trước khi nộp."); return; }
    if (!authenticated || !draftReady || !composing || modeBlocked || preflightBlocksSubmit) return;
    persistBeforeNavigation();
    const controller = new AbortController();
    activeRequest.current = controller;
    inFlight.current = true;
    setPending(true);
    setRestart(false);
    setElapsed(0); started.current = Date.now();
    setNotice("");
    try {
      const submissionKey = requestId ?? crypto.randomUUID();
      setRequestId(submissionKey);
      saveDraft(submissionKey);
      const response = await fetch("/api/writing/submissions", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ topic: task ? undefined : topic, originalText: text, corrections, mode,
          taskId: task?.id, taskVersion: task?.version, parentSubmissionId: result?.submissionId,
          requestId: submissionKey }),
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(315_000)]),
      });
      const data: unknown = await response.json();
      if (!mounted.current || controller.signal.aborted) return;
      if (!response.ok) {
        const problem = data && typeof data === "object" ? data as Record<string, unknown> : {};
        setNotice(typeof problem.detail === "string" ? problem.detail
          : typeof problem.title === "string" ? problem.title : "Chưa thể chấm bài. Hãy thử lại sau.");
        return;
      }
      if (!isWritingResult(data) || data.mode === "api" || data.provenance?.provider === "gemini" || !data.cefrLevel || (mode === "practice") !== !!data.guidance || (data.parentSubmissionId ?? null) !== (result?.submissionId ?? null)
        || data.originalText !== text || (result && data.practiceRootId !== (result.practiceRootId ?? result.submissionId))
        || data.targetRecorded !== true) {
        setNotice("AI trả về kết quả chưa hợp lệ. Bài viết vẫn được giữ để bạn thử lại.");
        return;
      }
      notifyLearningActivity();
      comparisonRequest.current?.abort();
      if (result) setComparison(result);
      // A reviewed submission keeps its session decisions when reopened from history.
      setRequestId(undefined);
      if (!decisions.length) clearWritingDraft(writingDraftStorage(), principal, baseId, taskScope);
      else saveDraft();
      setTab("essay"); setHighlight(null);
      setResult(data); setBaseId(data.submissionId);
      setContinued(false);
      setDecisions([]); setTypeFilter("all"); setStatusFilter("all"); setStepFocus(null); setPartialConsent(null); setPreviousDraft(false);
      setShownAnswers([]); setShowAllSuggestions(false); setSentenceFocus(null);
      setFeedbackNotice("");
      const savedUrl = new URL(window.location.href);
      savedUrl.search = "";
      savedUrl.searchParams.set("submissionId", String(data.submissionId));
      window.history.replaceState(null, "", savedUrl);
      requestAnimationFrame(() => resultHeading.current?.focus());
    } catch (error) {
      if (!mounted.current || controller.signal.aborted) return;
      setNotice(error instanceof Error && error.name !== "TimeoutError" && error.name !== "TypeError"
        ? error.message : "Kết nối bị gián đoạn hoặc hết thời gian. Bạn có thể thử lại cùng bản nháp; hệ thống sẽ kiểm tra lần nộp trước.");
    } finally {
      inFlight.current = false;
      if (mounted.current) setPending(false);
    }
  }

  async function requestFeedback() {
    if (inFlight.current || !result || changed
      || !writingFeedbackEligible(result, feedbackMinWords, feedbackMaxWords) || !capabilities?.feedbackEnabled) return;
    const saved = result;
    const controller = new AbortController();
    activeRequest.current = controller;
    inFlight.current = true;
    setFeedbackPending(true);
    setFeedbackNotice("");
    try {
      const response = await fetch(`/api/writing/submissions/${saved.submissionId}/feedback`, {
        method: "POST", signal: AbortSignal.any([controller.signal, AbortSignal.timeout(30_000)]),
      });
      const data: unknown = await response.json();
      if (!mounted.current || controller.signal.aborted) return;
      if (!response.ok) {
        const problem = data && typeof data === "object" ? data as Record<string, unknown> : {};
        setFeedbackNotice(typeof problem.detail === "string" ? problem.detail
          : typeof problem.title === "string" ? problem.title : "Phần nhận xét chưa sẵn sàng. Bài đã lưu vẫn được giữ.");
        return;
      }
      if (!isWritingResult(data) || !data.feedback || data.submissionId !== saved.submissionId
        || data.originalText !== saved.originalText || data.topic !== saved.topic
        || data.cefrLevel !== saved.cefrLevel || data.correctedText !== saved.correctedText
        || data.practiceRootId !== saved.practiceRootId || data.parentSubmissionId !== saved.parentSubmissionId
        || data.versionNumber !== saved.versionNumber || data.parentVersionNumber !== saved.parentVersionNumber
        || data.targetCefr !== saved.targetCefr || data.targetRecorded !== saved.targetRecorded
        || !sameWritingTask(data.task, saved.task)
        || !sameWritingCoverage(data.gecCoverage, saved.gecCoverage)
        || data.errors.length !== saved.errors.length
        || data.errors.some((error, index) => error.original !== saved.errors[index].original
          || error.suggestion !== saved.errors[index].suggestion
          || (error.sourceStart ?? null) !== (saved.errors[index].sourceStart ?? null)
          || (error.sourceEnd ?? null) !== (saved.errors[index].sourceEnd ?? null))) {
        setFeedbackNotice("Nhận xét trả về chưa hợp lệ. Bài và kết quả chấm vẫn được giữ.");
        return;
      }
      setResult(data);
    } catch {
      if (mounted.current && !controller.signal.aborted) setFeedbackNotice("Chưa nhận được nhận xét trong thời gian cho phép. Bài và kết quả chấm vẫn được giữ; bạn có thể thử lại.");
    } finally {
      inFlight.current = false;
      if (mounted.current) setFeedbackPending(false);
    }
  }

  const serviceNotice = authenticated && serviceUnavailable && <div className={styles.notice} role="status" data-print-hide>
    AI hiện chưa kết nối được. Bản nháp vẫn được giữ. <button type="button" onClick={() => setCapabilityRetry(n => n + 1)}>Kiểm tra lại dịch vụ</button>
  </div>;
  const form = <form className={styles.editor} onSubmit={submit} aria-busy={pending}>
    <fieldset disabled={!composing || pending || (!draftReady && !unavailable)}>
      <div className={styles.panelHeading}><span className={styles.icon}><Icon name="writing" /></span><h2>{result ? "Chỉnh sửa & nộp lại" : "Bài viết của bạn"}</h2></div>
      {!result && initialTask && task && initialTask.id === task.id && initialTask.version !== task.version && <div className={styles.notice}>
        <p>Đề thư viện đã được cập nhật. Nháp đang giữ yêu cầu cũ; hãy đọc lại đề mới trước khi nộp.</p>
        <button type="button" onClick={() => { setRequestId(undefined); setTask(initialTask); setTopic(initialTask.title); setCheckedRequirements([]); }}>Dùng phiên bản đề mới, giữ nội dung nháp</button>
      </div>}
      {!task && !result && <><label htmlFor="writing-topic">Đề bài riêng (không bắt buộc)</label>
        <textarea id="writing-topic" className={styles.topic} value={topic} maxLength={500} rows={2} onChange={event => { setRequestId(undefined); setTopic(event.target.value); }} placeholder="Nhập hoặc dán đề bài riêng tại đây…" />
        <p className={styles.hint}>Tối đa 500 ký tự.</p></>}
      {result && task && <SelfCheck requirements={task.requirements} />}
      <label htmlFor="writing-text">Nội dung bài viết <span className={styles.required}>*</span></label>
      <textarea ref={editor} id="writing-text" lang="en" className={styles.essay} placeholder="Start writing in English here…" value={text} onChange={event => {
        const value = event.target.value;
        setRequestId(undefined); setText(value);
        if (authenticated && value.trim()) void recordLearningInteraction("writing");
      }} maxLength={12000} rows={13} required aria-describedby="writing-hint writing-count writing-draft-status" />
      <div className={styles.count} id="writing-count"><span><strong>{words}</strong> từ</span><span>{text.length.toLocaleString("vi-VN")} / 12.000 ký tự</span></div>
      {task && <p id="writing-hint" className={styles.hint}>{taskWordGuidance(task)}.</p>}
      {task && (((task.wordMode === "minimum" || task.wordMode === "range") && words < task.minWords) || (task.wordMode === "range" && words > task.maxWords)) && <p className={styles.hint}>Số từ hiện chưa theo yêu cầu đề.</p>}
      <WritingModes mode={mode} onChange={chooseMode} practiceEnabled={practiceEnabled} />
      {mode !== "practice" && capabilities?.feedbackEnabled && words > 0 && (words < feedbackMinWords || words > feedbackMaxWords)
        && <p className={styles.hint} id="writing-feedback-length">
          {task?.wordMode === "minimum" && words >= task.minWords && "Bài đã đủ số từ tối thiểu của đề. "}
          Nhận xét mở rộng là tùy chọn, chỉ hỗ trợ bài dài {feedbackMinWords}–{feedbackMaxWords} từ. Hãy ưu tiên độ dài đề yêu cầu.
        </p>}
      {mode === "assessment" && <label className={styles.checkbox}><input type="checkbox" checked={corrections} onChange={event => { setRequestId(undefined); setCorrections(event.target.checked); }} /><span>Gợi ý sửa lỗi ngữ pháp <small>Bỏ chọn nếu chỉ muốn ước lượng CEFR</small></span></label>}
      {!corrections && <p className={styles.modeSummary}>Lần nộp này chỉ ước lượng CEFR, không có gợi ý sửa lỗi.</p>}
      <div className={styles.draftStatus} id="writing-draft-status"><span role="status">{unavailable ? "Nháp hiện chỉ nằm trên trang này." : !draftReady ? "Đang kiểm tra bản nháp…" : draftStatus || "Nháp sẽ được lưu trong phiên trình duyệt hiện tại."}</span>
        <div className={styles.editActions}><button type="button" disabled={!draftReady || unavailable} onClick={discardDraft}>{result ? "Bỏ nháp, trở lại bài đã lưu" : "Xóa bản nháp"}</button>
          {previousDraft && <button type="button" onClick={recoverPreviousDraft}>Khôi phục nháp trước đăng nhập</button>}</div>
      </div>
      {composing && serviceNotice}
      {composing && text.trim() && !serviceUnavailable && preflightProblem && <section className={styles.preflight} aria-labelledby="writing-preflight-heading">
        <h3 id="writing-preflight-heading">Cần xem trước khi nộp<InfoTip label="Kiểm tra này làm gì?">Chỉ kiểm tra giới hạn xử lý; không xác nhận bài đúng tiếng Anh, đúng đề hay có chất lượng tốt.</InfoTip></h3>
        {!authenticated ? <p>Đăng nhập để kiểm tra khả năng chấm bài. Bản nháp của bạn được giữ trong phiên.</p>
          : !preflight.current ? <p role="status">Đang kiểm tra giới hạn của bài hiện tại…</p>
          : preflight.current.error ? <p className={styles.error}>{preflight.current.error} <button type="button" onClick={preflight.retry}>Kiểm tra lại</button></p>
          : checked ? <>
            {!checked.canAnalyze && <p>Bài quá dài để chấm CEFR. Hãy rút ngắn bài trước khi nộp.</p>}
            {inputIssue && <p className={styles.error} role="status">{inputIssue}</p>}
            {checked.inputAssessment?.warnings.map(warning => <p key={warning} className={styles.hint}>{warning}</p>)}
            {checked.canAnalyze && localCorrections && !checked.correctionsEnabled && <p>Gợi ý sửa lỗi chưa được bật. Hãy bỏ chọn sửa lỗi nếu bạn muốn chấm CEFR.</p>}
            {checked.canAnalyze && localCorrections && checked.correctionsEnabled && partialSentences.length > 0 && <p>Có thể sửa {checked.sentences.filter(sentence => sentence.status === "ready").length}/{checked.sentences.length} câu thân bài. Tối đa {checked.gecSentenceLimit} câu mỗi lượt.</p>}
            {partialSentences.length > 0 && <>
              <ul>{partialSentences.map(sentence => <li key={sentence.index}>
                Câu {sentence.index + 1}: {sentence.status === "sentenceLimit" ? "ngoài giới hạn số câu" : "quá dài để sửa"}.
                <button type="button" onClick={() => locate(sentence.start, sentence.end)}>Xem câu {sentence.index + 1}</button>
              </li>)}</ul>
              <label className={styles.checkbox}><input type="checkbox" checked={partialAccepted} onChange={event => setPartialConsent(event.target.checked ? { text, corrections } : null)} />
                <span>Tôi hiểu các câu trên sẽ được giữ nguyên; tiếp tục chấm và sửa phần còn lại.</span></label>
            </>}
            <details><summary>Chi tiết giới hạn xử lý</summary><p>CEFR: {checked.cefrTokens}/{checked.cefrLimit} token. Token là đơn vị xử lý văn bản, không phải số từ.</p>
              {localCorrections && checked.gecInputLimit && <p>Sửa lỗi: tối đa {checked.gecInputLimit} token cho một câu. Các giới hạn được kiểm trên nội dung hiện tại, không cắt bài âm thầm.</p>}</details>
          </> : null}
      </section>}
      {notice && !restart && <p className={styles.error} role="alert">{notice}</p>}
      <div className={styles.actions}><span><Icon name="shield" />{result ? "Bài nộp lại được lưu trong cùng lượt luyện." : "Nộp thành công để lưu bài vào tài khoản."}</span><button className={styles.submit} type="submit" disabled={!authenticated || !draftReady || !text.trim() || feedbackPending || preflightBlocksSubmit || modeBlocked}>{pending ? "AI đang đọc bài…" : checking ? "Đang kiểm tra…" : mode === "practice" ? "Kiểm tra để tự sửa" : result ? "Nộp lại bài viết" : corrections ? "Nộp để nhận phản hồi" : "Nộp & ước lượng CEFR"}<Icon name="arrow" /></button></div>
    </fieldset>
  </form>;
  if (!editing) return <main id="main-content" tabIndex={-1} className={styles.page} data-writing-guest={!authenticated}>
    <WritingTaskLibrary targetLevel={targetLevel} notice={notice} />
    <WritingHistoryPanel authenticated={authenticated} submissionId={null} onCompare={compareSubmission} onNavigate={persistBeforeNavigation} />
  </main>;

  const displayedTask = result ? result.task : task;
  const otherProgress = comparison && result && comparison.submissionId !== result.parentSubmissionId
    ? versionProgress(comparison, result) : null;
  const revised = comparison && result ? revisedSentences(result, comparison) : [];
  const hasAnnotations = editMap.edits.length > 0 || revised.length > 0 || shades.length > 0 || !!result?.guidance?.groups.length || (!!result && text !== result.originalText);
  const suggestions = result ? practice.shown.map((item, position) => {
      const next = practice.shown.slice(position + 1).find(other => other.status === "pending")
        ?? practice.shown.slice(0, position).find(other => other.status === "pending");
      const suggestion = result.errors[item.suggestionIndex];
      const edit = item.edit;
      const uncertain = !hideAnswerFirst(item.type);
      const answerShown = printing || item.status !== "pending" || uncertain || shownAnswers.includes(item.id);
      const editable = item.status === "pending" && draftEdit(edit) !== null;
      const body = <>
        <div className={styles.suggestionPair}>
          <div><h4>Bạn đã viết</h4><p lang="en">{visibleEdit(edit?.before ?? suggestion.original) || "∅"}</p></div>
          <div><h4>Đề xuất của AI</h4>{answerShown
            ? <p lang="en">{visibleEdit(edit?.after ?? suggestion.suggestion) || "∅"}</p>
            : <p className={styles.answerHidden}>Đáp án đang ẩn để bạn tự sửa trước.</p>}</div>
        </div>
        {edit && edit.before !== suggestion.original && <details className={styles.suggestionContext}>
          <summary>Xem câu gốc</summary><p lang="en">{suggestion.original}</p>
        </details>}
        <div className={styles.editActions}>
          <button type="button" disabled={!canReview} data-finish onClick={() => selfFix(item.id, edit, suggestion)}>Tự sửa tại vị trí {item.number}</button>
          {!answerShown && <button type="button" onClick={() => setShownAnswers(ids => [...ids, item.id])}>Xem đáp án {item.number}</button>}
          {edit && answerShown && <button type="button" className={styles.submit} disabled={!editable || item.status !== "pending"} data-finish onClick={() => chooseEdit(item, "accepted")}>Nhận thay đổi {item.number}</button>}
          <button type="button" disabled={!canReview || item.status !== "pending"} data-finish onClick={() => chooseEdit(item, "selfFixed")}>Đã tự sửa {item.number}</button>
          <button type="button" disabled={!canReview || item.status !== "pending"} data-finish onClick={() => chooseEdit(item, "skipped")}>Bỏ qua {item.number}</button>
          {next && <button type="button" className={styles.nextSuggestion} data-finish onClick={() => openSuggestion(next.id)}>Gợi ý tiếp ({next.number}) →</button>}
        </div>
        {!edit && <p className={styles.hint}>Vị trí chưa xác định chắc chắn. Bạn có thể tự sửa trong bản nháp.</p>}
        {edit && answerShown && item.status === "pending" && canReview && !editable && <p className={styles.hint}>Bạn đã sửa tay chỗ này trong bản nháp nên không nhận thay đổi tự động được. Nếu đã sửa xong, chọn “Đã tự sửa {item.number}”.</p>}
        {selfFixNotice === item.id && <p className={styles.hint} role="status">Không còn tìm thấy câu gốc trong bản nháp — có thể bạn đã sửa câu này. Nếu xong, chọn “Đã tự sửa {item.number}” để sang gợi ý tiếp theo.</p>}
        {item.explanations.map((explanation, explanationIndex) => <div className={styles.explanation} key={explanationIndex}>
          <Icon name="bulb" /><p>{Object.hasOwn(writingCategoryLabels, explanation.category) && <strong>{writingCategoryLabels[explanation.category]}. </strong>}{explanation.message}</p>
        </div>)}
      </>;
      return { item, body, uncertain };
    }) : [];
  const notes = new Map(suggestions.map(({ item, body, uncertain }) => [item.id, <>
    <strong>{writingReviewTypes[item.type]} · {item.number}</strong>
    {uncertain && <p className={styles.hint}>Chưa có quy tắc giải thích</p>}
    {body}
  </>]));
  const renderEssays = (hints?: WritingHint[], visibleNotes: Map<string, ReactNode> = notes) => result && <>
    <WritingComparison key={result.submissionId} result={result} hints={hints} notes={visibleNotes} onHighlight={setHighlight} draftChanges={draftChanges} draft={text}
      draftPositionsKnown={draftPositionsKnown} edits={editMap.edits} accepted={accepted} visibleIds={shownIds} shades={shades} statusById={statusById}
      revised={revised}
      onSentence={index => { setSentenceFocus(index); requestAnimationFrame(() => document.getElementById("writing-sentence-why")?.focus()); }}
      showAnnotations={showAnnotations} onSelect={openSuggestion}
      onEdit={continueVersion} continued={continued} editDisabled={pending || feedbackPending || !draftReady} />
    {sentenceFocus !== null && result.errors[sentenceFocus] && <section className={styles.sentencePanel} aria-labelledby="writing-sentence-why">
      <h3 id="writing-sentence-why" tabIndex={-1}>Vì sao câu này cần xem?<InfoTip label="Lưu ý">Đây là loại lỗi AI nghĩ có trong câu, chưa phải đáp án. AI có thể nhầm.</InfoTip></h3>
      <p lang="en"><q>{result.errors[sentenceFocus].original}</q></p>
      <ul>{allEntries.filter(item => item.suggestionIndex === sentenceFocus).map(item => {
        const evidence = item.explanations[0];
        const shown = shownIds.has(item.id);
        return <li key={item.id}>
          <strong>{evidence ? writingCategoryLabels[evidence.category] ?? "Chưa phân loại" : "Chưa phân loại"}</strong>
          {": "}{evidence ? evidence.message : "AI đề xuất thay đổi ở đây nhưng chưa phân loại được loại lỗi."}
          {" "}{item.status !== "pending" ? <em>({writingReviewStatuses[item.status]})</em>
            : shown ? <button type="button" onClick={() => openSuggestion(item.id)}>Mở gợi ý {item.number}</button>
            : <em>(gợi ý chi tiết sẽ hiện ở lượt sau — hãy thử tự tìm trước)</em>}
        </li>; })}</ul>
      <button type="button" onClick={() => setSentenceFocus(null)}>Đóng</button>
    </section>}
    {continued && form}
  </>;
  const comparePanel = result && <>
    {comparison && comparison.submissionId === result.parentSubmissionId && <VersionProgressCard previous={comparison} current={result} />}
    {comparison && comparison.submissionId !== result.submissionId && <section className={styles.comparison} aria-label="Đối chiếu hai bài đã lưu">
      <h3>Đối chiếu với bài #{comparison.submissionId}<InfoTip label="Đọc kết quả đối chiếu thế nào?">{comparison.submissionId === result.parentSubmissionId
        ? "Tóm tắt CEFR và số gợi ý nằm ở thẻ “So với phiên bản trước” phía trên."
        : "Số gợi ý không phải điểm chất lượng; sửa vài lỗi có thể không đổi mức CEFR. Hai bài có thể khác đề."}</InfoTip></h3>
      {otherProgress && <p>CEFR <strong>{otherProgress.cefr === "unknown" ? "không so trực tiếp" : `${otherProgress.from} → ${otherProgress.to}`}</strong>.
        {" "}Số câu có gợi ý <strong>{otherProgress.suggestions
          ? `${otherProgress.suggestions.before} → ${otherProgress.suggestions.after}` : "không so được"}</strong>.</p>}
      {comparisonDiff && <details><summary>Xem thay đổi giữa hai bài</summary><p lang="en" className={styles.diffText}><DiffText diff={comparisonDiff} /></p>
        {!comparisonDiff.detailed && <p lang="en" className={styles.diffText}>{result.originalText}</p>}</details>}
      <button type="button" onClick={() => { comparisonRequest.current?.abort(); setComparison(null); }}>Đóng đối chiếu</button>
    </section>}
    {compareNotice && <p className={styles.error} role="alert">{compareNotice}</p>}
  </>;
  const essayVisible = tab === "essay" || printing;
  return <main id="main-content" tabIndex={-1} className={styles.page} data-writing-guest={!authenticated} data-workspace>
    <header className={styles.heading}>
      <div className={styles.topLine}>
        <nav aria-label="Đường dẫn trang" className={styles.breadcrumb}>
          <Link href={authenticated ? "/dashboard" : "/"} prefetch={false} aria-label="Trang chủ" onClick={persistBeforeNavigation}><Icon name="home" /></Link>
          <Icon name="chevron" />
          <Link href="/writing" title="Về thư viện đề" prefetch={false} onClick={persistBeforeNavigation}>Thư viện đề</Link>
          <span>/</span><span aria-current={result ? undefined : "page"}>Luyện viết</span>
          {result && <><span>/</span><span aria-current="page">Kết quả</span></>}
        </nav>
      {result && <div className={styles.headingActions}>
        <BookmarkButton targetType="writing" targetId={result.submissionId} title={"Bài viết #" + result.submissionId} />
        {hasAnnotations && <button type="button" className={styles.secondaryButton} aria-pressed={showAnnotations} onClick={() => setShowAnnotations(value => !value)}><Icon name="eye" /> Chú thích</button>}
        {!continued && <button type="button" className={styles.submit} disabled={pending || feedbackPending || !draftReady} onClick={continueVersion}><Icon name="writing" /> Sửa bài này</button>}
        <button type="button" className={styles.secondaryButton} title="Mở hộp in của trình duyệt; chọn “Lưu dưới dạng PDF”."
          onClick={() => { flushSync(() => setPrinting(true)); try { window.print(); } finally { setPrinting(false); } }}><Icon name="file" /> Xuất PDF</button>
        <button type="button" className={styles.secondaryButton} disabled={pending || feedbackPending || !draftReady} aria-expanded={restart} aria-controls="writing-restart" onClick={() => { setNotice(""); setRestart(value => !value); }}><Icon name="replay" /> Luyện lại từ đầu</button>
      </div>}
      </div>
      <div className={styles.titleLine}>
        <span className={styles.icon}><Icon name="writing" /></span>
        <div>
          <h1 ref={resultHeading} tabIndex={-1}>{displayedTask?.title || result?.topic || (result ? "Kết quả bài viết" : "Luyện viết theo đề riêng")}</h1>
          <div className={styles.toolbar}>
            {displayedTask && <span className={`${styles.pill} ${styles.taskLevel}`}>{taskLevels[displayedTask.level]}</span>}
            {displayedTask && <span className={styles.pill}><Icon name="file" />{taskWordGuidance(displayedTask, "compact")}</span>}
            {displayedTask && <span className={styles.pill} title="Thời gian gợi ý gồm lập ý, viết và tự soát lại. Bạn có thể viết lâu hơn.">
              <Icon name="clock" /> Gợi ý {suggestedMinutes(displayedTask)} phút</span>}
            {result && <span className={`${styles.pill} ${styles.savedPill}`}><Icon name="check" /> {result.versionNumber ? `Đang xem phiên bản ${result.versionNumber}` : `Đã lưu bài #${result.submissionId}`}</span>}
            {result && <span className={styles.pill}>{modeLabels[result.mode ?? (result.provenance?.provider === "gemini" ? "api" : "assessment")]}</span>}
            {result && continued && <span className={styles.pill}>Bản nháp từ {result.versionNumber ? `phiên bản ${result.versionNumber}` : `bài #${result.submissionId}`}</span>}
            {authenticated && (isCefrLevel(targetLevel)
              ? <span className={styles.pill}>Mục tiêu {targetLevel}</span>
              : <Link className={styles.pill} href="/account">Đặt CEFR mục tiêu</Link>)}
          </div>
          {authenticated && displayedTask && targetAboveTask(displayedTask.level, targetLevel) && <p className={styles.hint}>
            Đề này phù hợp với mức {taskBands[displayedTask.level]}. Để luyện mức {targetLevel}, hãy chọn đề khó hơn.</p>}
          {result && <p className={styles.hint}>Lượt #{result.practiceRootId ?? result.submissionId}{result.parentSubmissionId
            ? ` · Phát triển từ ${result.parentVersionNumber ? `phiên bản ${result.parentVersionNumber}` : `bài #${result.parentSubmissionId}`}` : ""}
            {" · "}<Link href={`/writing?submissionId=${result.submissionId}`} target="_blank" rel="noopener noreferrer" prefetch={false}>Mở lại bài đã lưu</Link></p>}
        </div>
      </div>
      {result && <div id="writing-restart" hidden={!restart}>
        {restart && <div className={styles.notice}>
          <p>Bắt đầu lượt riêng với ô viết trống? Thao tác này thay nháp chưa nộp của lượt mới cùng đề.</p>
          <div className={styles.editActions}>
            <Link href={task ? `/writing?taskId=${task.id}` : "/writing?custom=1"} prefetch={false} onClick={event => {
              if (pending || feedbackPending) { event.preventDefault(); return; }
              persistBeforeNavigation();
              const storage = writingDraftStorage();
              if (!clearWritingDraft(storage, principal, null, task?.id)
                || (!task && !saveWritingDraft(storage, principal, { topic, text: "", corrections: true, baseSubmissionId: null }))) {
                event.preventDefault(); setNotice("Chưa tạo được nháp mới. Nội dung vẫn được giữ.");
              }
            }}>Xác nhận bắt đầu lượt mới</Link>
            <button type="button" onClick={() => setRestart(false)}>Giữ bài hiện tại</button>
          </div>
          {notice && <p className={styles.error} role="alert">{notice}</p>}
        </div>}
      </div>}
    </header>
    {!authenticated && <div className={styles.notice}>{unavailable ? "Chưa kết nối được tài khoản. Bạn có thể soạn bài; hãy sao chép bài trước khi rời trang vì chưa xác định được nơi lưu nháp." : <>Bạn có thể soạn và giữ nháp trong phiên này. <Link href={writingAuthHref("login", returnTarget)} onClick={persistBeforeNavigation}>Đăng nhập và tiếp tục bài viết</Link> để chấm và lưu vào tài khoản.</>}</div>}
    {!composing && serviceNotice}
    {capabilities?.busy && <p className={styles.hint} role="status" data-print-hide>AI đang xử lý một yêu cầu khác. Bạn vẫn có thể soạn và kiểm tra giới hạn.</p>}
    {pending && <div className={styles.pending} role="status"><strong>Đang phân tích bài viết · {elapsed} giây</strong><p>Máy chủ sẽ xác nhận khi lưu bài thành công.</p></div>}
    {result && <WritingOverview result={result} />}
    {displayedTask && <details className={styles.prompt} open={!result || printing}>
      <summary><Icon name="file" /> Xem yêu cầu đề bài <Icon name="chevron" /></summary>
      <TaskPrompt prompt={displayedTask.prompt} />
    </details>}
    {result && <WritingTabs active={tab} onChange={setTab} />}
    {result ? <>
      <div id="writing-panel-essay" role="tabpanel" aria-labelledby="writing-tab-essay" hidden={!essayVisible}>
        <div className={styles.resultLayout}>
          <div className={styles.review}>
            {result.guidance
              ? <GuidancePanel key={result.submissionId} text={result.originalText} guidance={result.guidance}
                renderEssays={renderEssays} disabled={!canReview} printing={printing} onEdit={editHint}
                onAssess={() => { chooseMode("assessment"); continueVersion(); }} />
              : renderEssays()}
            {!result.guidance && <section className={styles.suggestions} aria-labelledby="writing-suggestions-heading">
              <div className={styles.sectionHeading}><span className={styles.icon}><Icon name="writing" /></span><h2 id="writing-suggestions-heading">Chi tiết gợi ý sửa bài
                {practice.shown.length > 0 && <InfoTip kind="help" label="Cách xử lý gợi ý">
                  <span>Nên tự sửa trước: bấm “Tự sửa tại vị trí”, sửa trong bản nháp rồi chọn “Đã tự sửa”. Chỉ xem đáp án khi cần.</span>
                  <span>Nhãn “Chưa có quy tắc giải thích”: gợi ý có thể đúng hoặc sai, hãy cân nhắc trước khi nhận.</span>
                  <span>Lựa chọn được lưu cùng bản nháp trong trình duyệt.</span></InfoTip>}
                {generalWarnings.length > 0 && <InfoTip kind="warn" label="Lưu ý về kết quả AI">
                  {generalWarnings.map(warning => <span key={warning}>{warning}</span>)}</InfoTip>}</h2>
                {result.provenance?.provider === "gemini" && <span className={styles.pill}>Gợi ý sửa: Gemini</span>}
                {result.provenance?.provider === "local" && <span className={styles.pill}>{result.provenance.gecRun?.startsWith("qwen-") ? "Qwen · sửa ngữ pháp" : "AI cục bộ"}</span>}</div>
              {stepFocus && !printing && <div className={styles.revealNotice} role="status">
                <p>Đang xem {practice.shown.length} gợi ý thuộc bước “{stepFocus.title}”.</p>
                <button type="button" onClick={() => setStepFocus(null)}>Xem mọi gợi ý</button></div>}
              {specificWarnings.length > 0 && <div className={styles.limits}>{specificWarnings.map(warning => <p key={warning}>{warning}</p>)}</div>}
              {review.total > 0 && <section className={styles.reviewControls} aria-labelledby="writing-review-heading">
                <h2 id="writing-review-heading">Xem xét gợi ý<InfoTip label="Lưu ý về gợi ý của AI">AI có thể sai hoặc bỏ sót lỗi — bạn quyết định từng gợi ý.</InfoTip></h2>
                <div className={styles.typeChips} role="group" aria-label="Lọc gợi ý theo loại lỗi">
                  <button type="button" aria-pressed={typeFilter === "all"} onClick={() => setTypeFilter("all")}>Tất cả <span>{reviewItems.length}</span></button>
                  {(Object.keys(writingReviewTypes) as WritingReviewType[]).filter(type => typeCounts.has(type)).map(type =>
                    <button type="button" key={type} className={styles[`chip_${type}`]} aria-pressed={typeFilter === type}
                      onClick={() => setTypeFilter(value => value === type ? "all" : type)}>
                      {writingReviewTypes[type]} <span>{typeCounts.get(type)}</span></button>)}
                </div>
                <details className={styles.filters} open={statusFilter !== "all"}><summary>Lọc theo trạng thái</summary>
                <div className={styles.toolbar}>
                  <label>Trạng thái
                    <select id="writing-review-status" value={statusFilter} onChange={event => setStatusFilter(event.target.value as typeof statusFilter)}>
                      <option value="all">Tất cả trạng thái</option>
                      {Object.entries(writingReviewStatuses).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                    </select>
                  </label>
                  {statusFilter !== "all" && <button type="button" onClick={() => {
                    setStatusFilter("all");
                    document.getElementById("writing-review-status")?.focus();
                  }}>Xóa bộ lọc trạng thái</button>}
                </div>
                </details>
                <div className={styles.reviewStats}>
                  <p role="status">Tổng {review.total} · Đã tự sửa {review.selfFixed} · Đã nhận {review.accepted} · Đã bỏ qua {review.skipped} · Chưa xử lý {review.pending}</p>
                  <span>{Math.round(review.percent ?? 0)}% đã xem xét</span>
                </div>
                <progress aria-label="Tiến độ xem xét toàn bộ gợi ý" value={review.reviewed} max={review.total} />
                <p className={styles.hint} role="status">Đang hiển thị {practice.shown.length}/{review.total} gợi ý.</p>
                {(practice.hidden > 0 || showAllSuggestions) && <div className={styles.revealNotice}>
                  <p>{showAllSuggestions ? "Đang hiện mọi gợi ý cùng lúc." : `Mỗi lượt hiện ${revealLimit((result.task ?? task)?.level)} gợi ý chưa xử lý; còn ${practice.hidden} gợi ý sẽ hiện khi bạn xử lý các gợi ý trên.`}</p>
                  <button type="button" onClick={() => setShowAllSuggestions(value => !value)}>{showAllSuggestions ? "Hiện từng phần" : "Hiện tất cả gợi ý"}</button>
                </div>}
              </section>}
              {result.errors.length === 0 && result.correctedText === null && <p className={styles.hint}>Chưa có phân tích ngữ pháp cho bài này.</p>}
              {result.correctedText !== null && result.correctedText !== result.originalText && review.pending === 0 &&
                <details className={styles.proposal}><summary>Xem toàn bộ bản AI đề xuất đã lưu</summary><p lang="en">{result.correctedText}</p>
                  {result.errors.flatMap(item => item.explanations ?? [])
                    .filter(explanation => !reviewItems.some(item => item.explanations.includes(explanation)))
                    .map((explanation, index) => <p className={styles.hint} key={index}>{explanation.message}</p>)}
                </details>}
              {review.total > 0 && <section className={styles.reviewChoices} aria-label="Lựa chọn chỉnh sửa">
                {!draftPositionsKnown && <p className={styles.notice}>Bản nháp đã được sửa riêng. Những chỗ bạn chưa sửa tay vẫn nhận hoặc hoàn tác thay đổi được; chỗ đã sửa tay thì chọn “Đã tự sửa”.</p>}
                <button type="button" disabled={!canReview || !lastDecision || (lastDecision.status === "accepted" && !draftEdit(editMap.edits.find(edit => edit.id === lastDecision.id) ?? null))} onClick={undoChoice}>Hoàn tác lựa chọn gần nhất</button>
              </section>}
              {!printing && review.total > 0 && focused.length === 0 && <p className={styles.hint}>Không có gợi ý phù hợp với bộ lọc.</p>}
              {suggestions.map(({ item, body, uncertain }) => <details key={item.id} className={styles.suggestion}
                data-review-id={item.id} data-highlight={highlight === item.id} open={printing}>
                <summary>
                  <h3 id={`writing-suggestion-${item.id}`} tabIndex={-1}>Gợi ý {item.number}</h3>
                  <span className={styles.pill}>{writingReviewTypes[item.type]}</span>
                  <span className={styles.pill}>{writingReviewStatuses[item.status]}</span>
                  {uncertain && <span className={`${styles.pill} ${styles.uncertainPill}`}>Chưa có quy tắc giải thích</span>}
                  <Icon name="chevron" />
                </summary>
                {body}
              </details>)}
            </section>}
            {essayVisible && comparePanel}
            {authenticated && apiEnabled && result && !continued && result.mode !== "api" && result.provenance?.provider !== "gemini"
              && !result.upgrades?.length && <WritingReference key={result.submissionId} id={result.submissionId} text={result.originalText} />}
            {!!result?.upgrades?.length && <WritingUpgrades upgrades={result.upgrades} />}
          </div>
          <aside className={styles.side}>
            {showFeedbackPanel && <section className={styles.feedback} aria-busy={feedbackPending} aria-labelledby="writing-feedback-heading">
              <div className={styles.sectionHeading}><span className={styles.icon}><Icon name="sparkles" /></span><h2 id="writing-feedback-heading">Nhận xét & gợi ý cải thiện<InfoTip label="Về phần nhận xét">Nhận xét tiếng Việt đang thử nghiệm, dùng bài đã lưu #{result.submissionId}. Không cho điểm hay chứng nhận trình độ.</InfoTip></h2></div>
              {result.feedback?.status === "ready" ? <>
                <p className={styles.feedbackMessage}>{result.feedback.message}</p>
                {Boolean(result.feedback.taskCoverage?.length) && <a href="#writing-requirements">Xem lại từng yêu cầu của đề</a>}
                {result.feedback.items.map((item, index) => <details className={styles.feedbackItem} key={item.criterion} open={index === 0 || printing}>
                  <summary>{criterionLabels[item.criterion]}</summary><blockquote lang="en">{item.quote}</blockquote>
                  <p>{item.comment}</p><p><strong>Bước tiếp theo</strong> · {item.action}</p>
                </details>)}
              </> : <>
                {result.feedback?.status === "unavailable" && <p className={styles.feedbackMessage}>{result.feedback.message}</p>}
                {capabilities?.feedbackEnabled && !writingFeedbackEligible(result, feedbackMinWords, feedbackMaxWords) && <p className={styles.hint}>
                  Nhận xét mở rộng chỉ hỗ trợ bài đã lưu dài {feedbackMinWords}–{feedbackMaxWords} từ. Giới hạn này chỉ áp dụng cho phần nhận xét.
                </p>}
                {capabilities?.feedbackEnabled ? <button type="button" onClick={requestFeedback}
                  disabled={!authenticated || pending || feedbackPending || changed || !writingFeedbackEligible(result, feedbackMinWords, feedbackMaxWords)}>
                  {feedbackPending ? "Đang nhận xét · tối đa 30 giây…" : result.feedback ? "Thử nhận xét lại" : "Yêu cầu AI nhận xét"}
                </button> : <p className={styles.feedbackMessage}>{capabilities?.feedbackStatus === "disabled" ? "Nhận xét mở rộng chưa được bật. Bạn vẫn dùng được gợi ý và giải thích đang hiển thị." : "Chưa xác nhận được khả năng nhận xét. Bài đã lưu vẫn được giữ."}
                  {capabilities?.feedbackStatus !== "disabled" && <button type="button" disabled={capabilityCheck === "checking"}
                    onClick={() => { setCapabilityCheck("checking"); setCapabilityRetry(n => n + 1); }}>
                    {capabilityCheck === "checking" ? "Đang kiểm tra…" : "Kiểm tra trạng thái nhận xét"}</button>}
                  {capabilityCheck === "done" && capabilities?.feedbackStatus !== "disabled" && <span role="status"> Đã kiểm tra lại: phần nhận xét chưa sẵn sàng. Hãy kiểm tra dịch vụ AI đang dùng.</span>}</p>}
                {changed && capabilities?.feedbackEnabled && <p className={styles.hint}>Hãy nộp bản nháp mới trước khi yêu cầu nhận xét, để tránh nhận xét nhầm bài cũ.</p>}
              </>}
              {feedbackPending && <p className={styles.hint} role="status">CEFR và bài viết đã được lưu. Phần nhận xét đang được xử lý riêng.</p>}
              {feedbackNotice && <p className={styles.error} role="alert">{feedbackNotice}</p>}
            </section>}
            {!result.guidance && steps.length > 0 && <section className={styles.nextSteps} aria-labelledby="writing-next-steps-heading">
              <div className={styles.sectionHeading}><span className={styles.icon}><Icon name="bulb" /></span><h2 id="writing-next-steps-heading">Nên làm tiếp<InfoTip label="Các bước này dựa trên gì?">Gợi ý dựa trên ngữ pháp, chủ đề, độ dài và nhận xét từng ý nếu có.</InfoTip></h2></div>
              <ol>{steps.map(step => <li key={step.key}>
                <h3>{step.title}{step.count ? <span className={styles.pill}>{step.count} {step.key === "points" ? "ý" : "chỗ"}</span> : null}</h3>
                <p>{step.detail}</p>
                {step.categories && step.count ? <button type="button" className={styles.stepLink} aria-pressed={stepFocus?.key === step.key}
                  onClick={() => { setStepFocus(focus => focus?.key === step.key ? null : { key: step.key, title: step.title, categories: step.categories! });
                    requestAnimationFrame(() => document.getElementById("writing-suggestions-heading")?.scrollIntoView({ block: "start" })); }}>
                  {stepFocus?.key === step.key ? "Bỏ lọc, xem mọi gợi ý" : `Xem ${step.count} chỗ trong bài`}</button> : null}
                {Object.hasOwn(grammarFocus, step.key) && <span className={styles.grammarLinks}><Link className={styles.grammarLink} href={`/grammar?focus=${step.key}`} prefetch={false}>Học điểm ngữ pháp này</Link>
                  <Link className={styles.grammarLink} href={`/grammar/go-cau?focus=${step.key}`} prefetch={false}>Gõ câu mẫu</Link></span>}
              </li>)}</ol>
            </section>}
            <WritingSummary result={result} canRequestFeedback={Boolean(!result.guidance && authenticated && capabilities?.feedbackEnabled
              && !changed && result.feedback?.status !== "ready" && writingFeedbackEligible(result, feedbackMinWords, feedbackMaxWords))} />
            {!result.guidance && <details className={styles.checklist} open={printing}>
              <summary><Icon name="clipboard" /> Checklist ngữ pháp <Icon name="chevron" /></summary>
              {reviewExhausted(result.correctedText !== null, review.pending)
                ? <RevisionChecklistPanel noneReturned={review.total === 0}
                  onContinue={() => { setStatusFilter("all"); continueVersion(); }} disabled={pending || feedbackPending || !draftReady} />
                : <RevisionChecklist />}
            </details>}
          </aside>
        </div>
      </div>
      <div id="writing-panel-words" role="tabpanel" aria-labelledby="writing-tab-words" hidden={tab !== "words" || printing} data-print-hide>
        <section className={styles.wordPanel} aria-labelledby="writing-words-heading">
          <div className={styles.toolbar}>
            <div className={styles.sectionHeading}><span className={styles.icon}><Icon name="cards" /></span>
              <h2 id="writing-words-heading">Từ vựng<InfoTip label="Hai phần này khác nhau thế nào?">
                <span>“Từ bài của bạn”: từ AI sửa và cụm thông dụng bạn đã dùng, có câu của bạn làm ngữ cảnh.</span>
                <span>“Gợi ý cho chủ đề này”: cụm LEWA soạn sẵn theo chủ đề đề bài, dùng được cho lần viết sau.</span></InfoTip></h2></div>
            {authenticated && <Link href="/flashcards" prefetch={false}>Mở Flashcards</Link>}
          </div>
          <WritingTaskVocabulary compact embedded authenticated={authenticated}
            text={result.task ? `${result.task.topic} ${result.task.prompt}` : result.topic ?? ""} genre={result.task?.genre}
            personal={authenticated && <WritingFlashcards key={result.submissionId} submissionId={result.submissionId}
              versionNumber={result.versionNumber} targetCefr={result.targetCefr} emptyReason={emptyVocabularyReason(result.errors)}
              flaggedSentences={result.errors.map(error => error.original)} />} />
        </section>
      </div>
    </> : <div className={styles.reviewGrid}>
      {form}
      <aside className={styles.feedback}>
        {task ? <SelfCheck requirements={task.requirements} /> : <>
          <div className={styles.sectionHeading}><span className={styles.icon}><Icon name="sparkles" /></span><h2>Sau khi nộp</h2></div>
          <p className={styles.hint}>Bạn sẽ nhận ước lượng CEFR và các gợi ý sửa lỗi để tự sửa rồi nộp lại.</p></>}
        <WritingTaskVocabulary compact authenticated={authenticated} text={task ? `${task.topic} ${task.prompt}` : topic} genre={task?.genre} />
      </aside>
    </div>}
    <div id={result ? "writing-panel-history" : undefined} role={result ? "tabpanel" : undefined}
      aria-labelledby={result ? "writing-tab-history" : undefined} hidden={!!result && (tab !== "history" || printing)} data-print-hide>
      {tab === "history" && !printing && comparePanel}
      <WritingHistoryPanel authenticated={authenticated} submissionId={result?.submissionId ?? null} practiceRootId={result?.practiceRootId ?? result?.submissionId}
        taskId={displayedTask?.id ?? null} taskTitle={displayedTask?.title ?? null}
        onCompare={async id => {
          await compareSubmission(id);
          document.getElementById("writing-panel-history")?.scrollIntoView({ block: "start" });
        }} onNavigate={persistBeforeNavigation} />
    </div>
  </main>;
}
