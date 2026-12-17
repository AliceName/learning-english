import type { WritingEdit } from "@/lib/writing-revision";

const clauseWords = /\b(?:i|you|he|she|it|we|they|who|which|that|is|are|was|were|am|has|have|had|do|does|did|can|could|will|would|shall|should|must|may|might)\b/i;
const words = /^[\p{L}\p{M}]+(?:[-’'][\p{L}\p{M}]+)*(?:\s+[\p{L}\p{M}]+(?:[-’'][\p{L}\p{M}]+)*){0,3}$/u;

/** Recognize comma-only edits in simple inline lists, not arbitrary punctuation changes.
 * Ambiguous/clausal lists remain in the existing correction group.
 */
export function oxfordCommaStyle(source: string, edit: WritingEdit) {
  const before = edit.before.trim(), after = edit.after.trim();
  if (!(before === "" && after === "," || before === "," && after === "")) return null;
  if (source.slice(edit.start, edit.end) !== edit.before) return null;
  const prefix = source.slice(0, edit.start).split(/[.!?;:\r\n]/u).at(-1)!.trim();
  if (/^(?:if|when|while|because|although|after|before|unless|once|since)\b/i.test(prefix)
    || /["“”]/u.test(prefix)) return null;
  const entries = prefix.split(",");
  if (entries.length < 2 || !entries[0].trim()) return null;
  // The last item follows and/or; temporal/prepositional tails are outside the list.
  const tail = source.slice(edit.end).match(/^\s*(?:and|or)\s+([^.!?;:,\r\n]+)/iu)?.[1];
  if (!tail || /["“”]/u.test(tail)) return null;
  const last = tail.split(/\s+(?:before|after|to|for|with|from|in|on|at|by|during|when|because|but)\s+/iu)[0].trim();
  const middle = entries.slice(1).map(value => value.trim());
  if (!words.test(last) || clauseWords.test(last)
    || middle.some(value => !words.test(value) || clauseWords.test(value))) return null;
  // A multiword independent clause ("students agreed") is not evidence of a list.
  if (middle.some(value => /\s/u.test(value) && !/^(?:the|a|an|my|your|his|her|its|our|their)\s/iu.test(value))) return null;
  return {
    title: "Dấu phẩy Oxford",
    explanation: "Dấu phẩy trước “and/or” trong danh sách này là lựa chọn phong cách viết. Bạn có thể áp dụng hoặc giữ nguyên cách viết gốc; gợi ý này không được xếp vào nhóm lỗi ngữ pháp.",
  };
}
