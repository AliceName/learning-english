const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

function load(relative) {
  const filename = path.join(__dirname, "../src", relative + ".ts");
  const module = { exports: {} };
  const source = ts.transpileModule(fs.readFileSync(filename, "utf8"), { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
  } }).outputText;
  vm.runInNewContext(source, { module, exports: module.exports, Uint32Array,
    require: name => load(path.posix.join(path.posix.dirname(relative), name)),
  }, { filename });
  return module.exports;
}
const { oxfordCommaStyle } = load("components/course-text/writing-result-style");
const { writingEdits, applyWritingEdits } = load("lib/writing-revision");
function makeResult(originalText, correctedText) {
  return { originalText, correctedText, errors: [{ original: originalText, suggestion: correctedText,
    sourceStart: 0, sourceEnd: originalText.length }] };
}

test("separates the user's Oxford comma from a real verb-form correction in the same sentence", () => {
  const source = "Young people should carefully consider their abilities, interests and career opportunities before make a decision.";
  const corrected = source.replace("interests and", "interests, and").replace("before make", "before making");
  const { edits, unmapped } = writingEdits(makeResult(source, corrected));
  assert.equal(unmapped, 0);
  assert.equal(edits.length, 2);
  const style = edits.filter(edit => oxfordCommaStyle(source, edit));
  assert.equal(style.length, 1);
  assert.equal(oxfordCommaStyle(source, style[0]).title, "Dấu phẩy Oxford");
  const grammar = edits.filter(edit => !oxfordCommaStyle(source, edit));
  assert.equal(grammar[0].before, "make");
  assert.equal(applyWritingEdits(source, edits, grammar.map(edit => edit.id)), source.replace("before make", "before making"));
  assert.equal(applyWritingEdits(source, edits, style.map(edit => edit.id)), source.replace("interests and", "interests, and"));
});

test("both adding and removing serial commas in simple lists are optional style", () => {
  for (const [source, corrected] of [
    ["I bought apples, oranges and bananas.", "I bought apples, oranges, and bananas."],
    ["I bought apples, oranges, and bananas.", "I bought apples, oranges and bananas."],
    ["Choose tea, coffee or juice.", "Choose tea, coffee, or juice."],
  ]) {
    const { edits } = writingEdits(makeResult(source, corrected));
    assert.equal(edits.length, 1);
    assert.ok(oxfordCommaStyle(source, edits[0]));
  }
});

test("clause commas, other punctuation and spacing are not automatically relabeled as style", () => {
  for (const [source, corrected] of [
    ["I stayed and she left.", "I stayed, and she left."],
    ["After lunch, I stayed and she left.", "After lunch, I stayed, and she left."],
    ["If he sings, dance and laugh.", "If he sings, dance, and laugh."],
    ["They gathered, students spoke and parents listened.", "They gathered, students spoke, and parents listened."],
    ["I read books", "I read books."],
    ["She go to school.", "She goes to school."],
    ["New   school year.", "New school year."],
  ]) {
    const { edits } = writingEdits(makeResult(source, corrected));
    assert.ok(edits.length);
    for (const edit of edits) assert.equal(oxfordCommaStyle(source, edit), null, source);
  }
});
