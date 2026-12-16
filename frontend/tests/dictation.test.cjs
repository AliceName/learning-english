// Run: node --test frontend/tests/dictation.test.cjs
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const filename = path.join(__dirname, "..", "src", "lib", "dictation.ts");
const mod = { exports: {} };
vm.runInNewContext(ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText, { module: mod, exports: mod.exports, Uint16Array }, { filename });
const { checkDictation, dictationWords, dictationHint, isDictationProgress, isDictationSet } = mod.exports;

test("words drop surrounding punctuation but keep apostrophes and hyphens", () => {
  assert.deepEqual(Array.from(dictationWords("Roy didn’t say good-bye, did he?")), ["Roy", "didn't", "say", "good-bye", "did", "he"]);
});

test("a perfect answer ignores case and punctuation", () => {
  const result = checkDictation("Do you need something to eat?", "do you need something to eat");
  assert.equal(result.perfect, true);
  assert.equal(result.correct, 6);
});

test("wrong, missing and extra words are told apart", () => {
  const result = checkDictation("She wanted the grey coat.", "She want grey big coat");
  assert.deepEqual(Array.from(result.tokens, x => x).map(token => `${token.text}:${token.status}${token.typed ? `(${token.typed})` : ""}`),
    ["She:correct", "wanted:wrong(want)", "the:missing", "grey:correct", "coat:correct"]);
  assert.deepEqual(Array.from(result.extra), ["big"]);
  assert.equal(result.perfect, false);
  assert.equal(result.total, 5);
});

test("an empty answer marks every word missing", () => {
  const result = checkDictation("I have two fish.", "");
  assert.ok(result.tokens.every(token => token.status === "missing"));
  assert.equal(result.correct, 0);
});

test("hint keeps punctuation and blanks each word", () => {
  assert.equal(dictationHint("I didn't go, sorry."), "___ ___ ___, ___.");
  assert.equal(dictationHint("I didn't — go, sorry.", 2), "— ___, ___.");
  assert.equal(dictationHint("The U.S. has 50 states.", 1), "___. ___ ___ ___.");
  assert.equal(dictationHint("I am here.", 3), "");
});

test("sentence sets need hash ids and known voices; server progress needs whole non-negative counts", () => {
  const id = "a".repeat(64);
  assert.equal(isDictationSet({ level: "A2", available: 3, source: "x", sentences: [{ id, text: "Hi.", voices: ["us", "gb"] }] }), true);
  assert.equal(isDictationSet({ level: "A2", available: 3, source: "x", sentences: [{ id, text: "Hi.", voices: [] }] }), true);
  assert.equal(isDictationSet({ level: "A2", available: 3, source: "x", sentences: [{ id: "A2-1", text: "Hi.", voices: [] }] }), false);
  assert.equal(isDictationSet({ level: "A2", available: 3, source: "x", sentences: [{ id, text: "Hi.", voices: ["au"] }] }), false);
  assert.equal(isDictationSet({ level: "A2", available: 3, source: "x", sentences: [{ id, text: "Hi." }] }), false);
  assert.equal(isDictationProgress([{ level: "A1", available: 100, practised: 3, perfect: 1, attempts: 4 }]), true);
  assert.equal(isDictationProgress([{ level: "Z9", available: 100, practised: 3, perfect: 1, attempts: 4 }]), false);
  assert.equal(isDictationProgress([{ level: "A1", available: 100, practised: -1, perfect: 1, attempts: 4 }]), false);
});

test("the word count matches the server's DictationLibrary.WordCount", () => {
  // Same rule both sides: whitespace-separated words without outer punctuation; the server rejects other totals.
  assert.equal(dictationWords("Roy didn't like his girlfriend's meals.").length, 6);
  assert.equal(dictationWords("Say good-bye — now!").length, 3);
});
