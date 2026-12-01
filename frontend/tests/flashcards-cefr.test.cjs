// Run: node --test frontend/tests/flashcards-cefr.test.cjs
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const filename = path.join(__dirname, "..", "src", "lib", "flashcards.ts");
const mod = { exports: {} };
vm.runInNewContext(ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText, { module: mod, exports: mod.exports }, { filename });
const { cefrDeckInfo, splitCefrDecks } = mod.exports;

const deck = (deckId, title, admin = true) => ({ deckId, title, description: null, cardCount: 10, dueCount: 0, canEdit: !admin, isAdminDeck: admin });

test("only read-only admin decks with the importer's title pattern count as CEFR decks", () => {
  assert.deepEqual({ ...cefrDeckInfo(deck(1, "Từ vựng B2 · CEFR-J · phần 2/6")) }, { level: "B2", part: 2, parts: 6 });
  assert.equal(cefrDeckInfo(deck(2, "Từ vựng B2 · CEFR-J · phần 2/6", false)), null);
  assert.equal(cefrDeckInfo(deck(3, "Từ vựng B2 · CEFR-J · phần 2/6 (bản sao riêng)", false)), null);
  assert.equal(cefrDeckInfo(deck(4, "Du lịch")), null);
});

test("CEFR decks are grouped by level in part order, others stay in the library, copies are noticed", () => {
  const decks = [deck(1, "Từ vựng A2 · CEFR-J · phần 2/2"), deck(2, "Du lịch", false), deck(3, "Từ vựng A1 · CEFR-J · phần 1/1"),
    deck(4, "Từ vựng A2 · CEFR-J · phần 1/2"), deck(5, "Từ vựng A2 · CEFR-J · phần 1/2 (bản sao riêng)", false)];
  const { levels, others } = splitCefrDecks(decks);
  const plain = value => JSON.parse(JSON.stringify(value));
  assert.deepEqual(plain(levels.map(([level, parts]) => [level, parts.map(item => item.deck.deckId)])), [["A1", [3]], ["A2", [4, 1]]]);
  assert.deepEqual(plain(others.map(item => item.deckId)), [2, 5]);
  assert.deepEqual(plain(levels[1][1].map(item => item.copied)), [true, false]);
});
