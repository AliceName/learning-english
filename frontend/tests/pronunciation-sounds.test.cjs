// Run: node --test frontend/tests/pronunciation-sounds.test.cjs
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const filename = path.join(__dirname, "..", "src", "lib", "pronunciation-sounds.ts");
const mod = { exports: {} };
vm.runInNewContext(ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText, { module: mod, exports: mod.exports }, { filename });
const { pronunciationSounds, findSound, soundScore, addSoundProgress } = mod.exports;

// The 39 phones the CMU-based scorer reports, without stress digits.
const CMU = ["AA", "AE", "AH", "AO", "AW", "AY", "B", "CH", "D", "DH", "EH", "ER", "EY", "F", "G", "HH", "IH", "IY", "JH", "K",
  "L", "M", "N", "NG", "OW", "OY", "P", "R", "S", "SH", "T", "TH", "UH", "UW", "V", "W", "Y", "Z", "ZH"];

test("every scorer phone has a lesson, slugs are unique and practice text stays within the recorder's rules", () => {
  assert.deepEqual([...new Set(pronunciationSounds.map(sound => sound.cmu))].sort(), [...CMU].sort());
  assert.equal(new Set(pronunciationSounds.map(sound => sound.slug)).size, pronunciationSounds.length);
  for (const sound of pronunciationSounds) {
    assert.ok(sound.words.length >= 5 && sound.phrases.length >= 2 && sound.sentences.length >= 2, sound.slug);
    for (const text of [...sound.words, ...sound.phrases, ...sound.sentences])
      assert.match(text, /^[A-Za-z '’.,!?;:()"-]+$/, `${sound.slug}: ${text}`);
  }
});

const word = (text, phones, status = "scored") => ({ index: 0, text, status, score: 1, reason: null,
  phones: phones.map(([sourcePhone, score]) => ({ sourcePhone, symbol: "", score, startSeconds: 0, endSeconds: 0 })) });

test("a sound's score averages only its own phones, with stress digits ignored", () => {
  const assessment = { words: [word("sheep", [["SH", 1.9], ["IY1", 1.2], ["P", 1.8]]), word("tea", [["T", 2], ["IY0", 1.0]])] };
  const result = soundScore(assessment, findSound("i-long"));
  assert.equal(result.count, 2);
  assert.equal(result.score, 1.1);
  assert.equal(result.tone, "listen");
});

test("final-sound lessons only count the last phone of each word; unscored words are skipped", () => {
  const assessment = { words: [word("cat", [["K", 1.8], ["AE1", 1.6], ["T", 0.6]]), word("tea", [["T", 2], ["IY1", 2]]),
    word("hat", [["HH", 1], ["AE1", 1], ["T", 2]], "unsupported")] };
  const result = soundScore(assessment, findSound("final-t"));
  assert.deepEqual({ score: result.score, count: result.count, tone: result.tone }, { score: 0.6, count: 1, tone: "practice" });
  assert.equal(soundScore({ words: [] }, findSound("r")).tone, "unassessed");
});

test("progress keeps the best score and counts attempts", () => {
  const once = addSoundProgress({}, "r", 1.2);
  const twice = addSoundProgress(once, "r", 0.9);
  assert.deepEqual({ ...twice.r }, { best: 1.2, attempts: 2 });
});

test("a retry cannot set a best sound score, and partial phones cannot prove a final consonant", () => {
  const scored = word("tent", [["T", 1.9]]);
  const value = { words: [scored], interpretation: { feedbackMode: "record_again" } };
  assert.equal(soundScore(value, findSound("final-t")).score, null);
  value.interpretation.feedbackMode = "limited_coverage";
  scored.reason = "Partial scoring";
  assert.equal(soundScore(value, findSound("final-t")).score, null);
  assert.equal(soundScore(value, findSound("t")).score, 1.9);
});

test("an unassessed sound does not create a zero best score or replace existing progress", () => {
  assert.equal(addSoundProgress({}, "r", null).r, undefined);
  const previous = addSoundProgress({}, "r", 1.5);
  assert.deepEqual({ ...addSoundProgress(previous, "r", null).r }, { best: 1.5, attempts: 1 });
});
