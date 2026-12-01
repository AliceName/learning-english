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
const { checkDictation, dictationWords, dictationHint, addDictationProgress, isDictationSet } = mod.exports;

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

test("hint keeps punctuation and blanks each word; progress counts sentences and perfect ones", () => {
  assert.equal(dictationHint("I didn't go, sorry."), "___ ___ ___, ___.");
  const once = addDictationProgress({}, "A2", true);
  const twice = addDictationProgress(once, "A2", false);
  assert.deepEqual({ ...twice.A2 }, { sentences: 2, perfect: 1 });
  assert.equal(isDictationSet({ level: "A2", available: 3, source: "x", sentences: [{ id: "A2-1", text: "Hi." }] }), true);
  assert.equal(isDictationSet({ level: "A2", available: 3, source: "x", sentences: [{ id: 1, text: "Hi." }] }), false);
});
