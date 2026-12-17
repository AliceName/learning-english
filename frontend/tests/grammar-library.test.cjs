// Run: node --test frontend/tests/grammar-library.test.cjs
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const load = (file, imports = {}) => {
  const filename = path.join(__dirname, "..", "src", "lib", file);
  const mod = { exports: {} };
  vm.runInNewContext(ts.transpileModule(fs.readFileSync(filename, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText, { module: mod, exports: mod.exports, require(name) {
    assert.ok(Object.hasOwn(imports, name), `Unexpected dependency: ${name}`);
    return imports[name];
  } }, { filename });
  return mod.exports;
};
const lib = load("grammar-library.ts");
const { nextSteps } = load("writing-practice.ts", { "./writing": load("writing.ts") });

const point = (lessonId, level, tags, mastery = "new") => ({ lessonId, title: `P${lessonId}`, level, topic: "", tags, questionCount: 10,
  mastery, attempts: mastery === "new" ? 0 : 1, bestScore: null, lastAttemptAt: null });
const points = [point(1, "A1", ["VERB:SVA"], "known"), point(2, "A1", ["ARTICLE", "DET"]), point(3, "A2", ["VERB:TENSE", "VERB:INFL"], "familiar"),
  point(4, "B2", ["VERB:SVA"]), point(5, "B2", ["PREP"])];

test("each Writing focus uses exactly the error categories of the matching Writing step group", () => {
  for (const [key, focus] of Object.entries(lib.grammarFocus)) {
    for (const category of focus.categories) {
      const [step] = nextSteps({
        originalText: "An example sentence.", correctedText: null,
        errors: [{ explanations: [{ category }] }],
      });
      assert.equal(step?.key, key, category);
      assert.deepEqual([...step.categories], [...focus.categories], category);
    }
  }
});

test("filtering by level and Writing focus keeps library order", () => {
  assert.deepEqual(Array.from(lib.filterPoints(points, null, "sva"), p => p.lessonId), [1, 4]);
  assert.deepEqual(Array.from(lib.filterPoints(points, "B2", "sva"), p => p.lessonId), [4]);
  assert.deepEqual(Array.from(lib.filterPoints(points, "A1", null), p => p.lessonId), [1, 2]);
  assert.deepEqual(Array.from(lib.filterPoints(points, null, "tense"), p => p.lessonId), [3]);
  assert.equal(lib.filterPoints(points, null, "unknown-focus").length, 0);
});

test("counts and the suggested next point prefer a started point over a new one", () => {
  assert.deepEqual({ ...lib.masteryCounts(points) }, { new: 3, familiar: 1, known: 1, mastered: 0 });
  assert.equal(lib.nextPoint(points).lessonId, 3);
  assert.equal(lib.nextPoint(points.filter(p => p.mastery !== "familiar")).lessonId, 2);
  assert.equal(lib.nextPoint([point(9, "A1", [], "mastered")]), null);
});

test("library responses are validated before rendering", () => {
  assert.equal(lib.isGrammarLibrary({ courseId: 115, points }), true);
  assert.equal(lib.isGrammarLibrary({ courseId: null, points: [] }), true);
  assert.equal(lib.isGrammarLibrary({ courseId: 1, points: [{ ...points[0], mastery: "expert" }] }), false);
  assert.equal(lib.isGrammarLibrary({ points: [] }), false);
});

test("ERRANT tags are shown by name; free-text tags stay as authored", () => {
  assert.equal(lib.tagLabel("VERB:SVA, VERB:TENSE"), "Hòa hợp chủ ngữ – động từ · Thì động từ");
  assert.equal(lib.tagLabel("ARTICLE, DET"), "Mạo từ · Từ hạn định");
  assert.equal(lib.tagLabel("Third Conditional"), "Third Conditional");
  assert.equal(lib.tagLabel("VERB:SVA, Unknown"), "VERB:SVA, Unknown");
});
