const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');
function load(file) {
  const mod = { exports: {} };
  const filename = path.join(__dirname, '../src/lib', file + '.ts');
  vm.runInNewContext(ts.transpileModule(fs.readFileSync(filename, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText,
    { module: mod, exports: mod.exports, require: name => load(name.replace('./', '')) }, { filename });
  return mod.exports;
}
const { revealLimit, progressiveReview, reviewExhausted, versionProgress, cefrSeries, revisionChecklist } = load('writing-practice');

const item = (id, status = 'pending') => ({ id, status });

test('beginners see three undecided suggestions at a time, others five', () => {
  assert.equal(revealLimit('Beginner'), 3);
  assert.equal(revealLimit('Intermediate'), 5);
  assert.equal(revealLimit(null), 5);
});

test('progressive review keeps decided items and reveals the next pending one after a decision', () => {
  const entries = [item('a'), item('b'), item('c'), item('d'), item('e')];
  let view = progressiveReview(entries, 2, false);
  assert.deepEqual([...view.shown].map(x => x.id), ['a', 'b']);
  assert.equal(view.hidden, 3);
  view = progressiveReview([item('a', 'accepted'), item('b'), item('c'), item('d'), item('e')], 2, false);
  assert.deepEqual([...view.shown].map(x => x.id), ['a', 'b', 'c']);
  assert.equal(view.hidden, 2);
});

test('show all removes the limit and keeps text order', () => {
  const entries = [item('a'), item('b', 'skipped'), item('c')];
  const view = progressiveReview(entries, 1, true);
  assert.deepEqual([...view.shown].map(x => x.id), ['a', 'b', 'c']);
  assert.equal(view.hidden, 0);
});

test('review is exhausted only for a corrections run with nothing pending', () => {
  assert.equal(reviewExhausted(true, 0), true);
  assert.equal(reviewExhausted(true, 1), false);
  assert.equal(reviewExhausted(false, 0), false);
});

const version = (over) => ({ submissionId: 1, cefrLevel: 'B1', correctedText: 'x', errors: [1, 2, 3], originalText: 'one two three',
  provenance: { cefrRun: 'cefr', cefrAdapterSha256: 'a'.repeat(64), gecRun: 'gec', gecModelSha256: 'b'.repeat(64) },
  gecCoverage: { totalBodySentences: 3, changed: over.errors?.length ?? 3, unchanged: 3 - (over.errors?.length ?? 3),
    rejected: 0, inputOverBudget: 0, incomplete: 0, sentenceLimit: 0 }, ...over });

test('version progress reports fewer suggestions without claiming the essay is better', () => {
  const p = versionProgress(version({}), version({ submissionId: 2, errors: [1] }));
  assert.equal(p.cefr, 'same');
  assert.deepEqual({ ...p.suggestions }, { before: 3, after: 1 });
  assert.match(p.headline, /giảm từ 3 xuống 1/);
  assert.ok(p.caveats.some(c => /bỏ sót/.test(c)));
});

test('withhold comparisons for unknown provenance, filtered edits and unchecked sentences', () => {
  const current = version({ errors: [] });
  const unknown = versionProgress(version({ provenance: null }), { ...current, provenance: null });
  assert.equal(unknown.cefr, 'unknown');
  assert.equal(unknown.suggestions, null);
  for (const fields of [{ gecCoverage: null }, { gecCoverage: { ...current.gecCoverage, unchanged: 2, rejected: 1 } },
    { gecCoverage: { ...current.gecCoverage, totalBodySentences: 21, unchanged: 20, sentenceLimit: 1 } },
    { provenance: { ...current.provenance, gecModelSha256: 'c'.repeat(64) } }]) {
    assert.equal(versionProgress(version({}), { ...current, ...fields }).suggestions, null);
  }
});

test('version progress does not compare across different models or CEFR-only runs', () => {
  const otherModels = versionProgress(version({}), version({ cefrLevel: 'B2', provenance: { cefrRun: 'new', gecRun: 'other' } }));
  assert.equal(otherModels.cefr, 'unknown');
  assert.equal(otherModels.suggestions, null);
  const cefrOnly = versionProgress(version({ correctedText: null }), version({ cefrLevel: 'B2' }));
  assert.equal(cefrOnly.cefr, 'up');
  assert.equal(cefrOnly.suggestions, null);
  assert.match(cefrOnly.headline, /B1 lên B2/);
});

test('CEFR series is ordered by version and skips missing levels', () => {
  const series = JSON.parse(JSON.stringify(cefrSeries([
    { submissionId: 9, cefrLevel: 'B1', versionNumber: 2 },
    { submissionId: 7, cefrLevel: 'A2', versionNumber: 1 },
    { submissionId: 11, cefrLevel: '', versionNumber: 3 },
  ])));
  assert.deepEqual(series.map(p => [p.label, p.level, p.index]), [['PB 1', 'A2', 1], ['PB 2', 'B1', 2]]);
});

test('revision checklist is Vietnamese guidance that ends with the task requirements', () => {
  assert.ok(revisionChecklist.length >= 6);
  assert.match(revisionChecklist.at(-1), /yêu cầu đề/);
});

const { locateSentence } = load('writing-practice');

test('after the learner edits the draft, the suggestion sentence is found again near its old place', () => {
  const draft = 'I go home. Yesterday I go to school. I go home.';
  const found = locateSentence(draft, 'I go home.', 40);
  assert.deepEqual({ ...found }, { start: 37, end: 47 });
  assert.deepEqual({ ...locateSentence(draft, 'I go home.', 0) }, { start: 0, end: 10 });
});

test('a sentence the learner already rewrote cannot be located', () => {
  assert.equal(locateSentence('Yesterday I went to school.', 'Yesterday I go to school.', 0), null);
  assert.equal(locateSentence('anything', '   ', 0), null);
});

const { practiceOrder, hideAnswerFirst } = load('writing-practice');

test('rule-explained grammar suggestions come first, otherwise text order is kept', () => {
  const entries = [{ id: 'a', type: 'unclassified' }, { id: 'b', type: 'grammar' }, { id: 'c', type: 'unclassified' }, { id: 'd', type: 'grammar' }];
  assert.deepEqual([...practiceOrder(entries)].map(x => x.id), ['b', 'd', 'a', 'c']);
});

test('only rule-explained suggestions hide the answer; uncertain ones show it with a warning', () => {
  assert.equal(hideAnswerFirst('grammar'), true);
  assert.equal(hideAnswerFirst('mechanics'), true);
  assert.equal(hideAnswerFirst('unclassified'), false);
  assert.equal(hideAnswerFirst('vocabulary'), false);
});

test('self-fixed items count as decided in the progressive view', () => {
  const view = progressiveReview([item('a', 'selfFixed'), item('b'), item('c')], 1, false);
  assert.deepEqual([...view.shown].map(x => x.id), ['a', 'b']);
});

const { taskPromptParts } = load('writing-practice');

test('task prompts with inline "*" bullets become intro, list items and a closing instruction', () => {
  const parts = JSON.parse(JSON.stringify(taskPromptParts("Your friend Rie sends you an email:     Hi, Can you come? Rie Write a note to Rie. In your note:     * say you can come to dinner    * say what you like to eat.     Write about 30 words.")));
  assert.deepEqual(parts, { intro: 'Your friend Rie sends you an email: Hi, Can you come? Rie Write a note to Rie. In your note:',
    bullets: ['say you can come to dinner', 'say what you like to eat.'], outro: 'Write about 30 words.' });
});

test('prompts that start with a bullet or have no bullets keep all their text', () => {
  const lead = JSON.parse(JSON.stringify(taskPromptParts('* What do you do? How often? * Tell us about the last time you did this.')));
  assert.deepEqual(lead, { intro: '', bullets: ['What do you do? How often?', 'Tell us about the last time you did this.'], outro: '' });
  const plain = JSON.parse(JSON.stringify(taskPromptParts('Write a report.  You should write about: goals.')));
  assert.deepEqual(plain, { intro: 'Write a report. You should write about: goals.', bullets: [], outro: '' });
});

const { targetAboveTask } = load('writing-practice');

test('a target above what the task level can show is flagged', () => {
  assert.equal(targetAboveTask('Beginner', 'B1'), true);
  assert.equal(targetAboveTask('Beginner', 'A2'), false);
  assert.equal(targetAboveTask('Intermediate', 'C1'), true);
  assert.equal(targetAboveTask('Intermediate', 'B2'), false);
  assert.equal(targetAboveTask('Advanced', 'C2'), false);
  assert.equal(targetAboveTask('Beginner', null), false);
});

test('a closing "Write ..." instruction is split off even after a single space', () => {
  const parts = JSON.parse(JSON.stringify(taskPromptParts('In your email: * apologise to Alex * suggest another day when you could meet. Write your email in about 100 words.')));
  assert.deepEqual(parts.bullets, ['apologise to Alex', 'suggest another day when you could meet.']);
  assert.equal(parts.outro, 'Write your email in about 100 words.');
});

const { sentenceShades } = load('writing-practice');

test('each suggested sentence is shaded: pending while any change in it is undecided, done after', () => {
  const originalText = 'I go home. It is fine. She go to school.';
  const errors = [
    { original: 'I go home.', suggestion: 'I went home.', sourceStart: 0, sourceEnd: 10 },
    { original: 'She go to school.', suggestion: 'She goes to school.', sourceStart: 23, sourceEnd: 40 },
  ];
  const items = [{ id: '0:1', suggestionIndex: 0, status: 'selfFixed' }, { id: '1:1', suggestionIndex: 1, status: 'pending' }];
  const shades = JSON.parse(JSON.stringify(sentenceShades(originalText, errors, items)));
  assert.deepEqual(shades, [
    { start: 0, end: 10, suggestionIndex: 0, state: 'fixed' },
    { start: 23, end: 40, suggestionIndex: 1, state: 'pending' },
  ]);
});

test('sentences without a trustworthy position or overlapping an earlier one are not shaded', () => {
  const originalText = 'Hi. Hi. Bye.';
  const errors = [
    { original: 'Hi.', suggestion: 'Hello.' },
    { original: 'Bye.', suggestion: 'Goodbye.', sourceStart: 8, sourceEnd: 12 },
    { original: 'Bye.', suggestion: 'Bye!', sourceStart: 8, sourceEnd: 12 },
    { original: 'wrong', suggestion: 'x', sourceStart: 0, sourceEnd: 3 },
  ];
  const items = errors.map((_, i) => ({ id: i + ':1', suggestionIndex: i, status: 'pending' }));
  const shades = JSON.parse(JSON.stringify(sentenceShades(originalText, errors, items)));
  assert.deepEqual(shades.map(s => s.suggestionIndex), [1]);
});

const writingLib = load('writing');

test('saved relevance is accepted only when consistent and quoting the essay', () => {
  const base = { submissionId: 5, topic: 'T', originalText: 'Hi Ken. We went to the beach.', cefrLevel: 'A2', correctedText: null,
    errors: [], warnings: [], createdAt: '2026-11-20T10:00:00Z' };
  const relevance = { score: 3, offTopic: false, topicSimilarity: 0.41, pointsCovered: 1, pointsTotal: 2,
    points: [{ point: 'say hello', covered: true, evidence: 'Hi Ken.' }, { point: 'suggest a time', covered: false, evidence: null }],
    keywords: ['ken', 'beach'], thresholdsVersion: 'relevance-minilm-v1', model: 'minilm' };
  assert.equal(writingLib.isWritingResult({ ...base, relevance }), true);
  assert.equal(writingLib.isWritingResult({ ...base, relevance: null }), true);
  assert.equal(writingLib.isWritingResult({ ...base, relevance: { ...relevance, score: 7 } }), false);
  assert.equal(writingLib.isWritingResult({ ...base, relevance: { ...relevance, points: [{ point: 'x', covered: true, evidence: 'Not in essay.' }], pointsTotal: 1 } }), false);
});

test('a sentence whose suggestions were all skipped is not shown as fixed', () => {
  const text = 'I go home. She go out.';
  const errors = [{ original: 'I go home.', suggestion: 'I went home.', sourceStart: 0, sourceEnd: 10 },
    { original: 'She go out.', suggestion: 'She goes out.', sourceStart: 11, sourceEnd: 22 }];
  const items = [{ suggestionIndex: 0, status: 'skipped' }, { suggestionIndex: 1, status: 'skipped' }, { suggestionIndex: 1, status: 'accepted' }];
  const shades = JSON.parse(JSON.stringify(sentenceShades(text, errors, items)));
  assert.deepEqual(shades.map(s => s.state), ['skipped', 'fixed']);
});

const { revisedSentences } = load('writing-practice');

test('use the previous suggestion only when the alignment and two correction runs are verified', () => {
  const previous = version({ originalText: 'We run. I go home. We eat.',
    errors: [{ original: 'I go home.', suggestion: 'I went home.', sourceStart: 8, sourceEnd: 18 }] });
  const current = version({ submissionId: 2, parentSubmissionId: 1, originalText: 'We run. I went home. We eat.', errors: [] });
  const spans = revisedSentences(current, previous);
  assert.deepEqual([...spans].map(s => current.originalText.slice(s.start, s.end)), ['I went home.']);
  for (const change of [{ originalText: current.originalText + ' We play.' }, { parentSubmissionId: 0 }, { gecCoverage: null },
    { originalText: 'We run. I went away. We eat.' }, { errors: [{ sourceStart: 8, sourceEnd: 20 }] },
    { provenance: { ...current.provenance, guardVersion: 'other' } }]) {
    assert.equal(revisedSentences({ ...current, ...change }, previous).length, 0);
  }
});

const { dictionaryGloss, dictionaryLookupWord } = load('writing-practice');

test('card meanings are prefilled from the first Vietnamese definitions, with the preposition noted for phrases', () => {
  const response = { entries: [{ meanings: [{ partOfSpeech: 'Tính từ', definitions: [{ definition: 'Đẹp; hay.' }, { definition: 'Tốt, tốt đẹp.' }, { definition: 'Thứ ba.' }] }] }] };
  assert.equal(dictionaryGloss(response, 'beautiful'), '(Tính từ) Đẹp; hay. / Tốt, tốt đẹp.');
  const listen = { entries: [{ meanings: [{ partOfSpeech: 'Động từ', definitions: [{ definition: 'Nghe, lắng nghe.' }] }] }] };
  assert.equal(dictionaryGloss(listen, 'listen to'), '(Động từ) Nghe, lắng nghe. — đi với “to”');
  assert.equal(dictionaryGloss({ entries: [] }, 'x'), '');
  assert.equal(dictionaryGloss({ entries: [{ meanings: [], translations: [{ text: 'giao diện' }] }] }, 'interface'), 'giao diện');
  assert.equal(dictionaryLookupWord('listen to'), 'listen');
  assert.equal(dictionaryLookupWord('beautiful'), 'beautiful');
});

const vocab = load('writing-vocabulary');
test('task vocabulary picks the main theme, a second theme only with two hits, and the task-type phrases', () => {
  const zoo = vocab.vocabularyFor('about zoos Some people believe zoos are good places for people to learn about animals.', 'Write paragraphs to answer the question');
  assert.equal(zoo.themes[0].key, 'nature');
  assert.equal(zoo.genre.key, 'opinion');
  const party = vocab.vocabularyFor('A party Your teacher says you cannot go to the party. Write an email.', 'An email');
  assert.deepEqual([...party.themes].map(t => t.key), ['celebrations']);
  assert.equal(party.genre.key, 'message');
  assert.deepEqual([...vocab.vocabularyFor('', '').themes], []);
  assert.equal(vocab.sameCardFront('  Keep   FIT ', 'keep fit'), true);
  for (const group of [...vocab.vocabularyThemes, ...vocab.vocabularyGenres]) {
    assert.ok(group.items.length >= 6, group.key);
    for (const entry of group.items) assert.ok(entry.term && entry.meaning && /[.?!]$|^Best wishes/.test(entry.example.trim().split('\n').pop()), entry.term);
    assert.equal(new Set(group.items.map(entry => entry.term)).size, group.items.length);
  }
});

test('next steps carry the error kinds so the page can open just those suggestions', () => {
  const { nextSteps } = load('writing-practice');
  const steps = nextSteps({ errors: [{ explanations: [{ category: 'VERB:SVA' }] }, { explanations: [{ category: 'VERB:SVA' }] }],
    correctedText: 'x', originalText: 'x' });
  assert.equal(steps[0].key, 'sva'); assert.equal(steps[0].count, 2); assert.deepEqual([...steps[0].categories], ['VERB:SVA']);
});

test('saving by topic reuses a deck with the same name and proposes new decks for the rest', () => {
  const groups = vocab.vocabularyFor('A party Your friend invited you to a birthday party with food.', 'An email');
  const [party, food] = [groups.themes[0], groups.genre];
  const decks = [{ deckId: 7, title: 'từ vựng: ' + party.label.toUpperCase(), canEdit: true, isAdminDeck: false },
    { deckId: 9, title: vocab.themeDeckTitle(food.label), canEdit: true, isAdminDeck: true }];
  const plans = vocab.planThemeDecks([party.items[0].term, food.items[1].term, party.items[2].term, 'unknown'], [party, food], decks);
  assert.deepEqual(JSON.parse(JSON.stringify(plans.map(p => [p.title, p.deckId, p.terms.length]))),
    [[vocab.themeDeckTitle(party.label), 7, 2], [vocab.themeDeckTitle(food.label), null, 1]]);
});

test('empty vocabulary reason says whether the essay had no fixes, only grammar fixes, or unclear word fixes', () => {
  assert.match(vocab.emptyVocabularyReason([]), /không có chỗ sửa/);
  assert.match(vocab.emptyVocabularyReason([{ explanations: [{ category: 'VERB:SVA' }, { category: 'PUNCT' }] }]), /ngữ pháp hoặc dấu câu/);
  assert.match(vocab.emptyVocabularyReason([{ explanations: [{ category: 'NOUN' }] }, { explanations: null }]), /chưa tách được/);
});

test('the proposed essay deck is reused only when the learner owns it', () => {
  const decks = [{ deckId: 3, title: 'TỪ VỰNG TỪ BÀI VIẾT', canEdit: false, isAdminDeck: false },
    { deckId: 4, title: ' từ vựng  từ bài viết ', canEdit: true, isAdminDeck: true },
    { deckId: 5, title: 'Từ vựng từ bài viết', canEdit: true, isAdminDeck: false }];
  assert.equal(vocab.ownDeckNamed(decks, vocab.WRITING_DECK_TITLE).deckId, 5);
  assert.equal(vocab.ownDeckNamed(decks.slice(0, 2), vocab.WRITING_DECK_TITLE), undefined);
});

test('card meanings never use the first word of a phrase, and examples with errors are dropped', () => {
  assert.equal(vocab.cardMeaning('take notes'), 'ghi chép');
  assert.equal(vocab.cardMeaning('Make progress'), 'tiến bộ');
  assert.equal(vocab.cardMeaning('beautiful'), 'dictionary');
  assert.equal(vocab.cardMeaning('celebrate'), 'tổ chức mừng điều gì');
  assert.equal(vocab.cardMeaning('listen to'), 'dictionary');
  assert.equal(vocab.cardMeaning('keep in touch with'), 'giữ liên lạc với');
  assert.equal(vocab.cardMeaning('look after the garden'), null);
  assert.equal(vocab.cardMeaning('throw a party'), 'tổ chức một bữa tiệc');
  const sentence = 'I will learn ten new word every week and take notes in a small notebook.';
  assert.equal(vocab.cleanExample(sentence, ['I will learn ten new word every week and take notes in a small notebook.']), '');
  assert.equal(vocab.cleanExample(sentence, ['She go home.']), sentence);
});
