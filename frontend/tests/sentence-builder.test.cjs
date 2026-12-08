// Run: node --test frontend/tests/sentence-builder.test.cjs
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const filename = path.join(__dirname, "..", "src", "lib", "sentence-builder.ts");
const mod = { exports: {} };
vm.runInNewContext(ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText, { module: mod, exports: mod.exports }, { filename });
const { isSbLessonView, isSbPoints, isSbGrade, isSbSettings, lessonDone, slotWords, slotWidths, sentenceBuilderHref } = mod.exports;
const plain = value => JSON.parse(JSON.stringify(value));

const progress = (basic, advanced) => ({ basic, intermediate: { done: 0, total: 10 }, advanced });
const lesson = { key: "for-since", title: "For, since", summary: "s", review: false, status: "approved", sentences: 4,
  progress: progress({ done: 21, total: 21 }, { done: 1, total: 4 }) };
const point = { key: "b1-present-perfect", title: "Hiện tại hoàn thành", level: "B1", grammarLessonId: 7, grammarCourseId: 3, lessons: [lesson] };
const item = { id: "a".repeat(64), audioId: "b".repeat(64), tier: "sentence", prompt: "Tôi…", answer: "I have lived here.", slots: 4,
  voices: ["us"], tokens: [{ text: "I", pos: "pronoun", ipa: "aɪ" }], chunks: [{ text: "I have lived", vi: "tôi đã sống", role: "verb" }],
  note: "n", done: false };

test("server payloads are checked before the page uses them", () => {
  assert.equal(isSbPoints([point]), true);
  assert.equal(isSbPoints([{ ...point, lessons: [{ ...lesson, progress: { basic: { done: 1, total: 2 } } }] }]), false);
  assert.equal(isSbLessonView({ point, lesson, difficulty: "basic", items: [item], resumeIndex: 0 }), true);
  assert.equal(isSbLessonView({ point, lesson, difficulty: "expert", items: [item], resumeIndex: 0 }), false);
  assert.equal(isSbLessonView({ point, lesson, difficulty: "basic", items: [{ ...item, voices: ["au"] }], resumeIndex: 0 }), false);
  assert.equal(isSbGrade({ correct: 3, total: 4, perfect: false, answer: "x" }), true);
  assert.equal(isSbSettings({ voice: "gb", rate: 1.2, autoplay: false, ipa: true }), true);
  assert.equal(isSbSettings({ voice: "gb", rate: 3, autoplay: false, ipa: true }), false);
});

test("a lesson is done at a difficulty only when every item there is done", () => {
  assert.deepEqual(plain(lessonDone(lesson)), { percent: 100, difficulties: ["basic"] });
  assert.deepEqual(plain(lessonDone({ ...lesson, progress: progress({ done: 0, total: 21 }, { done: 1, total: 4 }) })), { percent: 25, difficulties: [] });
});

test("answer slots follow the answer's words and keep extra typed words", () => {
  assert.deepEqual(plain(slotWords("I have", 4)), ["I", "have", "", ""]);
  assert.deepEqual(plain(slotWords("a b c d e", 4)), ["a", "b", "c", "d", "e"]);
  assert.deepEqual(plain(slotWidths("I've lived here.")), [5, 6, 5]);
  assert.equal(sentenceBuilderHref("b1-present-perfect", "for-since"), "/grammar/go-cau/b1-present-perfect/for-since");
});
