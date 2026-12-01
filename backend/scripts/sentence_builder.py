"""Content tool for "Gõ câu theo ngữ pháp" (sentence builder).

Lessons are planned in backend/course-data/sentence-builder/plan.json (2-3 focused lessons and a review lesson for
each grammar point of the LEWA grammar library). Sentences are written with ChatGPT from a prompt this tool prints,
checked here, then reviewed by a person before learners see them.

  prompt  [point [lesson]]  Write one ChatGPT prompt per lesson to data/sentence-builder-prompts/ (outside git).
                            Lessons already saved are skipped unless named (point and lesson).
                            With --copy and a single lesson, also put it on the Windows clipboard.
  add     FILE...           Read ChatGPT replies (JSON, optionally inside ``` fences), validate them and save each to
                            backend/course-data/sentence-builder/<point>/<lesson>.json with status "draft".
                            Refuses to overwrite a lesson whose status is "approved" unless --force.
  validate [FILE...]        Validate saved lesson files (all of them by default). Exit code 1 on any error.
  approve POINT LESSON --by NAME
                            Mark a validated lesson as reviewed by a person; only approved lessons are shown to
                            learners outside Development.
  status                    List every planned lesson with its state (missing / draft / approved).

Rules mirror the API (SentenceBuilderLibrary): words are whitespace-separated with outer punctuation removed, so
"didn't" is one word. Uses Python's standard library only.
"""
import argparse
import json
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DATA = REPO / 'backend/course-data'
ROOT = DATA / 'sentence-builder'
PROMPTS = REPO / 'data/sentence-builder-prompts'
POS = ('noun', 'pronoun', 'verb', 'auxiliary', 'modal', 'adjective', 'adverb', 'preposition', 'determiner',
       'conjunction', 'numeral', 'interjection', 'particle')
ROLES = ('subject', 'verb', 'object', 'complement', 'adverbial', 'connector', 'question')
MAX_WORDS = {'A1': 12, 'A2': 14, 'B1': 18, 'B2': 22}
MIN_SENTENCES, MAX_SENTENCES = 15, 25
OUTER = re.compile(r'^[^\w]+|[^\w]+$', re.UNICODE)


def words(text):
    """Same split as DictationLibrary.WordCount / dictationWords."""
    return [w for w in (OUTER.sub('', part.replace('’', "'").replace('_', '')) for part in text.split()) if w]


def norm(text):
    return ' '.join(w.lower() for w in words(text))


def load_plan():
    plan = json.loads((ROOT / 'plan.json').read_text(encoding='utf-8'))
    grammar = {}
    for file in sorted(DATA.glob('grammar-library-*.json')):
        for point in json.loads(file.read_text(encoding='utf-8')):
            grammar[point['key']] = point
    points = {}
    for item in plan['points']:
        if item['point'] not in grammar:
            raise ValueError(f"plan.json: unknown grammar point {item['point']}")
        points[item['point']] = dict(item, grammar=grammar[item['point']])
    return plan, points


def lesson_path(point, lesson):
    return ROOT / point / f'{lesson}.json'


# ---------------------------------------------------------------- prompt

SCHEMA = '''{
  "point": "<POINT>",
  "lesson": "<LESSON>",
  "sentences": [
    {
      "en": "I have lived in this city for five years.",
      "vi": "Tôi đã sống ở thành phố này được năm năm rồi.",
      "accepted": ["I've lived in this city for five years."],
      "tokens": [["I","pronoun"],["have","auxiliary"],["lived","verb"],["in","preposition"],["this","determiner"],["city","noun"],["for","preposition"],["five","numeral"],["years","noun"]],
      "chunks": [
        {"en": "I have lived", "vi": "tôi đã sống", "role": "verb"},
        {"en": "in this city", "vi": "ở thành phố này", "role": "adverbial"},
        {"en": "for five years", "vi": "được năm năm", "role": "adverbial"}
      ],
      "words": [{"en": "live", "vi": "sống", "pos": "verb"}, {"en": "city", "vi": "thành phố", "pos": "noun"}],
      "note": "Hiện tại hoàn thành + for: việc bắt đầu trong quá khứ và vẫn còn đến bây giờ."
    }
  ]
}'''


def build_prompt(point, lesson, plan):
    grammar = point['grammar']
    level = grammar['level']
    others = [f"- {item['title']}: {item['summary']}" for item in point['lessons'] if item['key'] != lesson['key']]
    count = plan.get('sentencesPerLesson', 20)
    # Sentences already saved for this grammar point, so a new lesson (above all a review lesson) does not repeat them.
    written = [sentence['en'] for item in point['lessons'] if item['key'] != lesson['key'] and lesson_path(point['point'], item['key']).exists()
               for sentence in json.loads(lesson_path(point['point'], item['key']).read_text(encoding='utf-8'))['sentences']]
    avoid = ('\nSentences already used in other lessons of this grammar point (do NOT repeat them or write near copies):\n'
             + '\n'.join(f'- {text}' for text in written) + '\n') if written else ''
    return f'''You are writing practice content for LEWA, an English-learning web app for Vietnamese learners.
The learner sees the Vietnamese meaning, hears the English, and types the English sentence word by word.
After a correct answer the app shows each word's part of speech and each chunk's grammatical role.

GRAMMAR POINT: {grammar['title']} (CEFR {level})
LESSON: {lesson['title']}
LESSON SUMMARY (Vietnamese, shown to learners): {lesson['summary']}
WHAT EVERY SENTENCE MUST PRACTISE: {lesson['focus']}

Other lessons of this grammar point (do NOT focus on them here):
{chr(10).join(others) or '- (none)'}
{avoid}
LEWA's own explanation of the grammar point, for reference (Vietnamese):
"""
{grammar['rules']}
"""
Common mistakes of Vietnamese learners (Vietnamese):
"""
{grammar['mistakes']}
"""

Write exactly {count} NEW, ORIGINAL sentences. Requirements:
1. Each sentence clearly uses the target grammar of THIS lesson. Vary subjects, verbs, topics (daily life, school,
   work, family, travel, health, technology) and sentence types allowed by the lesson (affirmative, negative,
   question). No two sentences may share the same structure with only one word changed.
2. Vocabulary and length suit CEFR {level}: at most {MAX_WORDS.get(level, 20)} words, natural everyday English that a
   native speaker would really say (correct but awkward sentences are not acceptable). British or American spelling,
   but consistent inside a sentence. Write small numbers as words (five, twenty); years and clock
   times may use digits (2015, 7:30 is not allowed - write seven thirty). No names of real brands or real
   people. No proper nouns except simple first names (Lan, Minh, Tom, Anna) and well-known cities/countries.
3. "en" ends with ".", "?" or "!". Use straight apostrophes ('). Do not copy sentences from textbooks or websites.
4. "vi": a natural Vietnamese translation (with diacritics) that a learner can translate back from. It must point to
   ONE English answer: keep the clues of the target grammar (for example "đã... rồi", "chưa bao giờ", "từ... đến nay"
   for the present perfect) so the learner cannot reasonably choose another tense or form.
5. "accepted": the app marks an answer right only if it matches "en" or one of these word for word, and "I've" is
   ONE word, different from "I have". So list (at most 6) the other versions a learner may type that are equally
   correct for the same Vietnamese meaning AND practise the same grammar:
   - the contraction, or the full form when "en" uses the contraction (I have / I've, does not / doesn't);
   - the other spelling (travelled / traveled, colour / color) and common synonyms that fit "vi" (holiday /
     vacation, film / movie, Mum / Mom);
   - when the lesson says both forms are correct (for example like/love/hate + -ing or to + verb), the other form.
   Use [] if there are none. Never put a different tense, a form the lesson teaches as wrong, or a wrong form here.
6. "tokens": every word of "en" in order, punctuation removed (keep apostrophes inside words: "didn't", "I've"),
   each with one part of speech from: {", ".join(POS)}. Tag by the word's job in THIS sentence ("to" before a verb is
   particle; "have" in "have lived" is auxiliary, in "have lunch" is verb).
7. "chunks": 2 to 5 meaningful groups of consecutive words taken EXACTLY from "en" (same spelling and capitalisation,
   1 to 10 words each, no word in two chunks; a one-word chunk is fine for a short subject such as "I" or "Lan"), each with a short Vietnamese meaning and one role from: {", ".join(ROLES)}.
   At least one chunk must contain the target grammar (e.g. the verb phrase).
8. "words": 1 or 2 key vocabulary words of the sentence (3 only when really needed; each becomes an extra practice
   item), in base form (e.g. "live" for "lived"; a compound noun or phrasal verb of up to 3 words such as
   "washing machine" or "turn off" is fine), with Vietnamese meaning and part of speech. Choose words a {level}
   learner may not know yet, never easy words such as I, the, have, go.
9. "note": one short Vietnamese sentence (max 140 characters) that correctly explains the grammar rule used in THIS
   sentence (not a general remark).

Return ONLY valid JSON (no comments, no markdown, no explanations) in exactly this shape:
{SCHEMA.replace('<POINT>', point['point']).replace('<LESSON>', lesson['key'])}
'''


def prompt(args):
    plan, points = load_plan()
    selected = [points[args.point]] if args.point else list(points.values())
    if args.point and args.point not in points:
        raise ValueError(f'Unknown point {args.point}')
    PROMPTS.mkdir(parents=True, exist_ok=True)
    written = []
    for point in selected:
        for lesson in point['lessons']:
            if args.lesson and lesson['key'] != args.lesson:
                continue
            if not args.lesson and lesson_path(point['point'], lesson['key']).exists():
                continue  # already written; name the lesson to write its prompt again
            text = build_prompt(point, lesson, plan)
            target = PROMPTS / f"{point['point']}--{lesson['key']}.md"
            target.write_text(text, encoding='utf-8')
            written.append((target, text))
    if not written:
        raise ValueError('No lesson matched.')
    for target, _ in written:
        print(target.relative_to(REPO))
    if args.copy:
        if len(written) != 1:
            raise ValueError('--copy needs exactly one lesson (give point and lesson).')
        subprocess.run(['clip'], input=written[0][1].encode('utf-16-le'), check=True)
        print('Copied to the clipboard.')


# ---------------------------------------------------------------- validate

def validate_lesson(data, points, origin):
    errors = []
    def err(where, message):
        errors.append(f'{origin}: {where}: {message}')
    if not isinstance(data, dict):
        return [f'{origin}: the reply must be a JSON object']
    point = points.get(data.get('point'))
    if point is None:
        return [f"{origin}: unknown point {data.get('point')!r}"]
    lesson = next((item for item in point['lessons'] if item['key'] == data.get('lesson')), None)
    if lesson is None:
        return [f"{origin}: lesson {data.get('lesson')!r} is not planned for {point['point']}"]
    level = point['grammar']['level']
    sentences = data.get('sentences')
    if not isinstance(sentences, list) or not MIN_SENTENCES <= len(sentences) <= MAX_SENTENCES:
        return [f'{origin}: "sentences" must hold {MIN_SENTENCES}-{MAX_SENTENCES} items']
    seen = set()
    for index, item in enumerate(sentences, 1):
        where = f'sentence {index}'
        if not isinstance(item, dict):
            err(where, 'must be an object'); continue
        en, vi = item.get('en'), item.get('vi')
        if not isinstance(en, str) or not re.fullmatch(r"[A-Za-z0-9 ,.'?!;:\-]+", en or '') or en[-1:] not in '.?!':
            err(where, 'en must be plain English ending with . ? or !'); continue
        target = words(en)
        if not 3 <= len(target) <= MAX_WORDS.get(level, 22):
            err(where, f'en must have 3-{MAX_WORDS.get(level, 22)} words (has {len(target)})')
        if norm(en) in seen:
            err(where, 'duplicate sentence')
        seen.add(norm(en))
        if not isinstance(vi, str) or not 3 <= len(vi.strip()) <= 220:
            err(where, 'vi must be a Vietnamese translation of 3-220 characters')
        elif not any(unicodedata.category(c) == 'Mn' or ord(c) > 127 for c in unicodedata.normalize('NFD', vi)):
            err(where, 'vi looks like it has no Vietnamese diacritics')
        accepted = item.get('accepted', [])
        if not isinstance(accepted, list) or not all(isinstance(a, str) for a in accepted) or len(accepted) > 6:
            err(where, 'accepted must be a list of at most 6 strings')
        else:
            variants = {norm(en)}
            for alt in accepted:
                if not re.fullmatch(r"[A-Za-z0-9 ,.'?!;:\-]+", alt) or not 1 <= len(words(alt)) <= 30:
                    err(where, f'accepted answer {alt!r} is not plain English')
                elif norm(alt) in variants:
                    err(where, f'accepted answer {alt!r} repeats another answer')
                variants.add(norm(alt))
        tokens = item.get('tokens')
        if not isinstance(tokens, list) or not all(isinstance(t, list) and len(t) == 2 for t in tokens):
            err(where, 'tokens must be [[word, pos], ...]')
        else:
            if [t[0] for t in tokens] != target:
                err(where, f'tokens {[t[0] for t in tokens]} do not match the words of en {target}')
            bad = sorted({t[1] for t in tokens if t[1] not in POS})
            if bad:
                err(where, f'unknown parts of speech {bad}')
        chunks = item.get('chunks')
        if not isinstance(chunks, list) or not 2 <= len(chunks) <= 5:
            err(where, 'chunks must hold 2-5 items')
        else:
            used = []
            for chunk in chunks:
                text = chunk.get('en') if isinstance(chunk, dict) else None
                part = words(text or '')
                # The first place the words occur that no earlier chunk uses ("I" in "If I knew, I would ...").
                places = [i for i in range(len(target) - len(part) + 1) if part and target[i:i + len(part)] == part]
                start = next((i for i in places if not any(set(range(i, i + len(part))) & other for other in used)),
                             places[0] if places else None)
                # One-word chunks ("I", "Lan") are fine for the breakdown; the API does not turn them into practice items.
                if not isinstance(text, str) or not 1 <= len(part) <= 10 or start is None:
                    err(where, f'chunk {text!r} must be 1-10 consecutive words of en'); continue
                span = set(range(start, start + len(part)))
                if any(span & other for other in used):
                    err(where, f'chunk {text!r} overlaps another chunk')
                used.append(span)
                if not isinstance(chunk.get('vi'), str) or not chunk['vi'].strip() or len(chunk['vi']) > 120:
                    err(where, f'chunk {text!r} needs a short vi meaning')
                if chunk.get('role') not in ROLES:
                    err(where, f'chunk {text!r} role must be one of {ROLES}')
        vocab = item.get('words')
        if not isinstance(vocab, list) or not 1 <= len(vocab) <= 3:
            err(where, 'words must hold 1-3 items')
        else:
            for word in vocab:
                text = word.get('en') if isinstance(word, dict) else None
                if not isinstance(text, str) or len(text) > 30 or not (re.fullmatch(r"[A-Za-z][A-Za-z'\-]*( [A-Za-z][A-Za-z'\-]*){0,2}", text)):
                    err(where, f'word {text!r} must be an English word or a phrase of up to 3 words'); continue
                if not isinstance(word.get('vi'), str) or not word['vi'].strip() or len(word['vi']) > 80:
                    err(where, f'word {text!r} needs a short vi meaning')
                if word.get('pos') not in POS:
                    err(where, f'word {text!r} pos must be one of {POS}')
        note = item.get('note')
        if not isinstance(note, str) or not 5 <= len(note.strip()) <= 200:
            err(where, 'note must be a Vietnamese sentence of 5-200 characters')
    return errors


def clean(data):
    """Keep only the known fields, trimmed, so saved files are uniform."""
    def strip(value):
        return value.strip() if isinstance(value, str) else value
    return [dict(en=strip(s['en']), vi=strip(s['vi']), accepted=[strip(a) for a in s.get('accepted', [])],
                 tokens=[[t[0], t[1]] for t in s['tokens']],
                 chunks=[dict(en=strip(c['en']), vi=strip(c['vi']), role=c['role']) for c in s['chunks']],
                 words=[dict(en=strip(w['en']), vi=strip(w['vi']), pos=w['pos']) for w in s['words']],
                 note=strip(s['note'])) for s in data['sentences']]


def read_reply(path):
    text = Path(path).read_text(encoding='utf-8-sig').strip()
    fenced = re.search(r'```(?:json)?\s*(.*?)```', text, re.S)
    if fenced:
        text = fenced.group(1)
    start, end = text.find('{'), text.rfind('}')
    if start < 0 or end < start:
        raise ValueError(f'{path}: no JSON object found')
    return json.loads(text[start:end + 1])


def write_lesson(point, lesson, sentences, status='draft', reviewed_by=None):
    target = lesson_path(point, lesson)
    target.parent.mkdir(parents=True, exist_ok=True)
    body = dict(point=point, lesson=lesson, status=status, reviewedBy=reviewed_by, sentences=sentences)
    target.write_text(json.dumps(body, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    return target


def add(args):
    _, points = load_plan()
    failed = False
    for file in args.files:
        try:
            data = read_reply(file)
        except (ValueError, json.JSONDecodeError) as error:
            print(f'{file}: cannot read JSON: {error}'); failed = True; continue
        errors = validate_lesson(data, points, file)
        if errors:
            print('\n'.join(errors)); failed = True; continue
        existing = lesson_path(data['point'], data['lesson'])
        if existing.exists() and json.loads(existing.read_text(encoding='utf-8')).get('status') == 'approved' and not args.force:
            print(f'{existing.relative_to(REPO)} is already approved; use --force to replace it.'); failed = True; continue
        target = write_lesson(data['point'], data['lesson'], clean(data))
        print(f'Saved {target.relative_to(REPO)} ({len(data["sentences"])} sentences, draft).')
    if failed:
        sys.exit(1)


def validate(args):
    _, points = load_plan()
    files = [Path(f) for f in args.files] or sorted(ROOT.glob('*/*.json'))
    errors = []
    for file in files:
        data = json.loads(file.read_text(encoding='utf-8'))
        expected = lesson_path(data.get('point', ''), data.get('lesson', ''))
        if file.resolve() != expected.resolve():
            errors.append(f'{file}: must be saved as {expected.relative_to(REPO)}')
        if data.get('status') not in ('draft', 'approved') or (data.get('status') == 'approved' and not data.get('reviewedBy')):
            errors.append(f'{file}: status must be draft, or approved with reviewedBy')
        errors += validate_lesson(data, points, str(file.relative_to(REPO) if file.is_absolute() else file))
    print('\n'.join(errors) if errors else f'{len(files)} lesson files are valid.')
    if errors:
        sys.exit(1)


def approve(args):
    _, points = load_plan()
    target = lesson_path(args.point, args.lesson)
    data = json.loads(target.read_text(encoding='utf-8'))
    errors = validate_lesson(data, points, str(target))
    if errors:
        print('\n'.join(errors)); sys.exit(1)
    write_lesson(args.point, args.lesson, data['sentences'], 'approved', args.by)
    print(f'{target.relative_to(REPO)} approved by {args.by}.')


def status(_args):
    _, points = load_plan()
    total = {'missing': 0, 'draft': 0, 'approved': 0}
    for point in points.values():
        for lesson in point['lessons']:
            path = lesson_path(point['point'], lesson['key'])
            state = json.loads(path.read_text(encoding='utf-8')).get('status', 'draft') if path.exists() else 'missing'
            total[state] += 1
            print(f"{point['grammar']['level']}  {point['point']:<28} {lesson['key']:<20} {state}")
    print(f"{sum(total.values())} lessons: {total['approved']} approved, {total['draft']} draft, {total['missing']} missing.")


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    p = commands.add_parser('prompt'); p.add_argument('point', nargs='?'); p.add_argument('lesson', nargs='?'); p.add_argument('--copy', action='store_true')
    p = commands.add_parser('add'); p.add_argument('files', nargs='+'); p.add_argument('--force', action='store_true')
    p = commands.add_parser('validate'); p.add_argument('files', nargs='*')
    p = commands.add_parser('approve'); p.add_argument('point'); p.add_argument('lesson'); p.add_argument('--by', required=True)
    commands.add_parser('status')
    args = parser.parse_args()
    {'prompt': prompt, 'add': add, 'validate': validate, 'approve': approve, 'status': status}[args.command](args)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, json.JSONDecodeError, subprocess.CalledProcessError) as error:
        print(f'Error: {error}', file=sys.stderr)
        sys.exit(1)
