"""Build shared CEFR vocabulary flashcard decks (A1-B2) from the CEFR-J Wordlist.

Source: cefrj-vocabulary-profile-1.5.csv from https://github.com/openlanguageprofiles/olp-en-cefrj
("The CEFR-J Wordlist Version 1.5. Compiled by Yukio Tono, Tokyo University of Foreign Studies").
Keep the CSV outside git, e.g. data/cefr-j/. The AI-translated Vietnamese glosses are committed in
backend/course-data/cefr-j-meanings-vi.json so every machine imports the same decks.

  translate  Ask Gemini for a short Vietnamese gloss of each headword + part of speech. Only the public
             word list is sent. Results are saved to --meanings after every batch, so a rerun resumes.
  apply      Validate and print the decks (dry run). With --apply, create admin-owned decks through the
             local API; admin decks are shared with every learner. Reruns resume and never duplicate.

Credentials (admin login, Gemini key) are read from the API project's local .NET User Secrets.
Uses Python's standard library only.
"""
import argparse
import csv
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LEVELS = ('A1', 'A2', 'B1', 'B2')
MAX_CARDS = 500
BATCH = 150
POS_VI = {'noun': 'n.', 'verb': 'v.', 'adjective': 'adj.', 'adverb': 'adv.', 'pronoun': 'pron.', 'preposition': 'prep.',
          'determiner': 'det.', 'conjunction': 'conj.', 'number': 'num.', 'modal auxiliary': 'modal', 'be-verb': 'v.',
          'do-verb': 'v.', 'have-verb': 'v.', 'interjection': 'interj.', 'infinitive-to': 'part.'}
DESCRIPTION = ('Từ vựng CEFR-J Wordlist v1.5 (Yukio Tono, Tokyo University of Foreign Studies; '
               'github.com/openlanguageprofiles/olp-en-cefrj). Nghĩa tiếng Việt do AI (Gemini) dịch tự động, '
               'có thể chưa chính xác với mọi ngữ cảnh. Bấm “Tạo bản sao để ôn” để có lịch ôn riêng.')
PROMPT = ('You write Vietnamese flashcard glosses for Vietnamese learners of English. For each item, give the most '
          'common Vietnamese meaning(s) of the English headword used as the given part of speech: 1 to 3 short meanings '
          'separated by "; ", at most 80 characters, no English, no explanations, no part-of-speech labels. A headword '
          'like "adviser/advisor" lists spelling variants of one word. Return every id exactly once.')


def secrets():
    project = ET.parse(REPO / 'backend/EnglishLearning.Api/EnglishLearning.Api.csproj')
    path = Path(os.environ['APPDATA']) / 'Microsoft/UserSecrets' / project.findtext('.//UserSecretsId') / 'secrets.json'
    raw = json.loads(path.read_text(encoding='utf-8-sig'))
    flat = {}
    def walk(node, prefix=''):
        for key, value in node.items():
            if isinstance(value, dict):
                walk(value, prefix + key + ':')
            else:
                flat[prefix + key] = value
    walk(raw)
    return flat


def load_words(csv_path):
    """Unique (headword, part of speech) items per level, in wordlist order."""
    items, seen = [], set()
    with csv_path.open(encoding='utf-8-sig', newline='') as handle:
        for row in csv.DictReader(handle):
            word, pos, level = row['headword'].strip(), row['pos'].strip(), row['CEFR'].strip()
            if level not in LEVELS or not word or pos not in POS_VI or (word, pos) in seen:
                continue
            seen.add((word, pos))
            items.append(dict(key=f'{word}|{pos}', word=word, pos=pos, level=level))
    return items


def translate(args):
    settings = secrets()
    key = next((settings.get(name) or os.environ.get(name) for name in ('WritingAi:Api:ApiKey', 'TranslationAi:ApiKey',
                'CourseGenerationAi:ApiKey', 'GEMINI_API_KEY', 'GOOGLE_API_KEY') if settings.get(name) or os.environ.get(name)), None)
    if not key:
        raise ValueError('No Gemini key in User Secrets (CourseGenerationAi:ApiKey) or GEMINI_API_KEY.')
    appsettings = json.loads((REPO / 'backend/EnglishLearning.Api/appsettings.json').read_text(encoding='utf-8-sig'))
    model = args.model or settings.get('CourseGenerationAi:Model') or appsettings['CourseGenerationAi']['Model']
    meanings = json.loads(args.meanings.read_text(encoding='utf-8')) if args.meanings.exists() else {}
    todo = [item for item in load_words(args.csv) if item['key'] not in meanings]
    print(f'{len(meanings)} glosses saved, {len(todo)} to translate with {model}.', flush=True)
    schema = {'type': 'object', 'properties': {'items': {'type': 'array', 'items': {'type': 'object',
              'properties': {'id': {'type': 'integer'}, 'vi': {'type': 'string'}}, 'required': ['id', 'vi']}}}, 'required': ['items']}
    config = {'responseMimeType': 'application/json', 'responseJsonSchema': schema, 'temperature': 0, 'maxOutputTokens': 16384}
    if model.startswith('gemini-3'):
        config['thinkingConfig'] = {'thinkingLevel': 'LOW'}
    url = f'https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(model)}:generateContent'
    for start in range(0, len(todo), BATCH):
        batch = todo[start:start + BATCH]
        lines = '\n'.join(json.dumps({'id': i, 'word': item['word'], 'pos': item['pos']}) for i, item in enumerate(batch))
        body = json.dumps({'systemInstruction': {'parts': [{'text': PROMPT}]},
                           'contents': [{'role': 'user', 'parts': [{'text': lines}]}], 'generationConfig': config}).encode()
        for attempt in range(6):
            req = urllib.request.Request(url, body, {'Content-Type': 'application/json', 'x-goog-api-key': key}, method='POST')
            try:
                with urllib.request.urlopen(req, timeout=180) as response:
                    payload = json.load(response)
                break
            except urllib.error.HTTPError as error:
                if error.code not in (429, 500, 502, 503, 504) or attempt == 5:
                    raise RuntimeError(f'Gemini HTTP {error.code}: {error.read().decode("utf-8", "replace")[:300]}') from None
                time.sleep(min(60, 5 * 2 ** attempt))
        candidate = payload['candidates'][0]
        if candidate.get('finishReason') != 'STOP':
            raise RuntimeError(f"Gemini stopped with {candidate.get('finishReason')}; rerun to resume.")
        text = ''.join(part.get('text', '') for part in candidate['content']['parts'] if not part.get('thought'))
        added = 0
        for result in json.loads(text)['items']:
            index, gloss = result.get('id'), ' '.join(str(result.get('vi', '')).split())
            if isinstance(index, int) and 0 <= index < len(batch) and 0 < len(gloss) <= 120:
                meanings[batch[index]['key']] = gloss
                added += 1
        temp = args.meanings.with_suffix('.tmp')
        temp.write_text(json.dumps(meanings, ensure_ascii=False, indent=0, sort_keys=True) + '\n', encoding='utf-8')
        temp.replace(args.meanings)
        print(f'  batch {start // BATCH + 1}/{math.ceil(len(todo) / BATCH)}: {added}/{len(batch)} glosses', flush=True)
        time.sleep(args.pause)
    missing = sum(item['key'] not in meanings for item in load_words(args.csv))
    print(f'Done. {missing} items still without a gloss' + (' — rerun translate to retry them.' if missing else '.'))


def plan_decks(items, meanings):
    decks, skipped = [], []
    for level in LEVELS:
        cards = []
        for item in (item for item in items if item['level'] == level):
            gloss = meanings.get(item['key'])
            if not gloss:
                skipped.append(item['key'])
                continue
            cards.append(dict(frontText=item['word'], backText=f"({POS_VI[item['pos']]}) {gloss}"))
        parts = max(1, math.ceil(len(cards) / MAX_CARDS))
        size = math.ceil(len(cards) / parts)
        for part in range(parts):
            chunk = cards[part * size:(part + 1) * size]
            decks.append(dict(title=f'Từ vựng {level} · CEFR-J · phần {part + 1}/{parts}', cards=chunk))
    return decks, skipped


def apply(args):
    items = load_words(args.csv)
    meanings = json.loads(args.meanings.read_text(encoding='utf-8')) if args.meanings.exists() else {}
    decks, skipped = plan_decks(items, meanings)
    for deck in decks:
        print(f"{deck['title']}: {len(deck['cards'])} cards")
    print(f'{len(decks)} decks, {sum(len(d["cards"]) for d in decks)} cards; {len(skipped)} items skipped (no gloss).')
    if not args.apply:
        print('Dry run only. Add --apply to create the decks as the local admin.')
        return
    base = args.base_url.rstrip('/')
    url = urllib.parse.urlsplit(base)
    if url.hostname not in ('localhost', '127.0.0.1', '::1') or url.scheme not in ('http', 'https') or url.path or url.query:
        raise ValueError('This importer only sends saved credentials to a local API origin.')
    settings = secrets()
    email, password = settings.get('BootstrapAdmin:Email'), settings.get('BootstrapAdmin:Password')
    if not email or not password:
        raise ValueError('Initialize the local admin before importing.')
    token = None
    def api(method, route, body=None):
        headers = {'Accept': 'application/json'}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode('utf-8')
        if data:
            headers['Content-Type'] = 'application/json'
        try:
            with urllib.request.urlopen(urllib.request.Request(base + '/api/v1/' + route, data, headers, method=method), timeout=60) as response:
                text = response.read()
                return json.loads(text) if text else None
        except urllib.error.HTTPError as error:
            raise RuntimeError(f'{method} {route}: HTTP {error.code}: {error.read().decode("utf-8", "replace")[:300]}') from None
    token = api('POST', 'auth/login', dict(email=email, password=password))['accessToken']
    owned = {deck['title']: deck for deck in api('GET', 'flashcards/decks') if deck.get('canEdit')}
    if len(owned) + sum(deck['title'] not in owned for deck in decks) > 100:
        raise ValueError('The admin account would exceed 100 decks.')
    for deck in decks:
        existing = owned.get(deck['title'])
        if existing is None:
            existing = api('POST', 'flashcards/decks', dict(title=deck['title'], description=DESCRIPTION))
            existing['cardCount'] = 0
        elif existing.get('description') != DESCRIPTION:
            api('PUT', f"flashcards/decks/{existing['deckId']}", dict(title=deck['title'], description=DESCRIPTION))
        fronts = [card['frontText'] for card in api('GET', f"flashcards/decks/{existing['deckId']}")['cards']]
        if fronts != [card['frontText'] for card in deck['cards'][:len(fronts)]]:
            raise ValueError(f"Deck “{deck['title']}” already has other cards; refusing to add to it.")
        for card in deck['cards'][len(fronts):]:
            api('POST', f"flashcards/decks/{existing['deckId']}/cards", card)
        print(f"{deck['title']}: {len(deck['cards'])} cards (deck {existing['deckId']}, added {len(deck['cards']) - len(fronts)})", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('translate', 'apply'))
    parser.add_argument('--csv', type=Path, default=REPO / 'data/cefr-j/cefrj-vocabulary-profile-1.5.csv')
    parser.add_argument('--meanings', type=Path, default=REPO / 'backend/course-data/cefr-j-meanings-vi.json')
    parser.add_argument('--model', help='Gemini model (default: CourseGenerationAi:Model).')
    parser.add_argument('--pause', type=float, default=4.0, help='Seconds between Gemini calls.')
    parser.add_argument('--base-url', default='http://localhost:5000')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    (translate if args.command == 'translate' else apply)(args)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    try:
        main()
    except (ValueError, OSError, RuntimeError, KeyError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
