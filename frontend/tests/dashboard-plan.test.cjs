// Run: node --test frontend/tests/dashboard-plan.test.cjs
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

function loadModel() {
  const filename = path.join(__dirname, "..", "src", "app", "dashboard", "dashboard-model.ts");
  const code = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const module = { exports: {} };
  vm.runInNewContext(code, { module, exports: module.exports, require(name) {
    if (name === "@/lib/learning-activity") return { DAY_MS: 86_400_000, VIETNAM_OFFSET: 7 * 3_600_000 };
    throw new Error(`Unexpected dependency: ${name}`);
  } }, { filename });
  return module.exports;
}

const { todayPlan, DEFAULT_DAILY_GOAL } = loadModel();
const NOW = Date.parse("2026-12-01T05:00:00Z");
const deck = (dueCount, own = true) => ({ deckId: 1, title: "Mine", dueCount, canEdit: own, isAdminDeck: !own });
const round = (daysAgo) => ({ practiceRootId: 9, latestSubmissionId: 12, submissionCount: 1, topic: "My day", cefrLevel: "B1",
  createdAt: new Date(NOW - daysAgo * 86_400_000).toISOString() });
const writing = (daysAgo) => ({ rounds: [round(daysAgo)], latest: { task: { title: "School goals" } }, firstVersion: null });
const steps = [{ key: "tense", title: "Ôn thì động từ", detail: "" }];
const noPrefs = { dailyGoalMinutes: null, preferredSkill: null };

test("without a goal the default is used and a large card backlog is capped to about a third of it", () => {
  const plan = todayPlan([deck(50)], writing(1), steps, noPrefs, [], NOW);
  assert.equal(plan.goal, DEFAULT_DAILY_GOAL);
  assert.equal(plan.goalSet, false);
  assert.equal(plan.items[0].key, "cards");
  assert.match(plan.items[0].title, /^Ôn 28 trong 50 thẻ/);
  assert.equal(plan.items[0].minutes, 7);
  // Cards and the revision only reach 17 of 20 minutes, so a new essay fills the rest.
  assert.deepEqual(Array.from(plan.items, item => item.key), ["cards", "revise", "write"]);
  assert.equal(plan.plannedMinutes, 37);
  assert.equal(plan.doneMinutes, 0);
});

test("items are added in priority order until the goal is covered, at most four", () => {
  const plan = todayPlan([deck(8)], writing(10), steps, { dailyGoalMinutes: 60, preferredSkill: "speaking" }, [], NOW);
  assert.deepEqual(Array.from(plan.items, item => item.key), ["cards", "revise", "write", "skill-speaking"]);
  assert.equal(plan.goalSet, true);
  assert.equal(plan.plannedMinutes, 2 + 10 + 20 + 10);
});

test("today's recorded activities mark matching items done and count their estimates", () => {
  const plan = todayPlan([deck(0)], writing(0), [], { dailyGoalMinutes: 45, preferredSkill: "speaking" },
    ["flashcards", "speaking"], NOW);
  const done = Object.fromEntries(plan.items.map(item => [item.key, item.done]));
  assert.deepEqual(done, { cards: true, write: false, "skill-speaking": true });
  assert.equal(plan.doneMinutes, 5 + 10);
});

test("a first-time learner gets a first essay and a first deck, never an empty plan", () => {
  const plan = todayPlan([], { rounds: [], latest: null, firstVersion: null }, [], { dailyGoalMinutes: 10, preferredSkill: null }, [], NOW);
  assert.deepEqual(Array.from(plan.items, item => item.key), ["write"]);
  assert.match(plan.items[0].title, /bài đầu tiên/);
  // With nothing due and an essay this week, fillers still reach the goal.
  const quiet = todayPlan([deck(0)], writing(2), [], { dailyGoalMinutes: 25, preferredSkill: null }, [], NOW);
  assert.deepEqual(Array.from(quiet.items, item => item.key), ["write", "practice-speaking"]);
  assert.ok(quiet.plannedMinutes >= quiet.goal);
  const unknownSkill = todayPlan(null, null, [], { dailyGoalMinutes: 15, preferredSkill: "writing" }, [], NOW);
  assert.ok(unknownSkill.items.every(item => !item.key.startsWith("skill-")));
});
