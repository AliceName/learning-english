"""Import the LEWA grammar library (backend/course-data/grammar-library-*.json) through the local admin API.

Run without --apply first: it only validates the files. With --apply it creates the system course
"Thư viện ngữ pháp LEWA", adds one grammar lesson per point and publishes it. A rerun resumes an
unfinished import, and refuses to touch a course whose lessons differ from these files.
--apply --update rewrites the lessons of the published library after the files were edited.
Credentials are read from the API project's local .NET User Secrets (BootstrapAdmin).
Uses Python's standard library only.
"""
import argparse
import json
import mimetypes
import os
import uuid
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
COURSE_TITLE = 'Thư viện ngữ pháp LEWA'
COURSE_DESCRIPTION = ('Các điểm ngữ pháp cốt lõi từ A1 đến B2, giải thích bằng tiếng Việt kèm lỗi người Việt hay gặp '
                      'và bài luyện có chấm điểm. Nội dung do nhóm LEWA biên soạn.')
LEVELS = ('A1', 'A2', 'B1', 'B2', 'C1', 'C2')
TYPES = ('multiple_choice', 'fill_blank', 'error_correction')


def load_points(folder):
    points = []
    for path in sorted(folder.glob('grammar-library-*.json')):
        points += json.loads(path.read_text(encoding='utf-8-sig'))
    return points


def validate(points):
    """Mirror the API's GrammarContent/GrammarQuestion rules so a bad file fails before any write."""
    if not points:
        raise ValueError('No grammar-library-*.json files found.')
    for field in ('key', 'title'):
        values = [point[field] for point in points]
        if len(set(values)) != len(values):
            raise ValueError(f'Duplicate point {field}.')
    for point in points:
        name = point['key']
        if point['level'] not in LEVELS or not 1 <= len(point['title']) <= 200:
            raise ValueError(f'{name}: invalid level or title.')
        if not point['tags'] or len(', '.join(point['tags'])) > 250:
            raise ValueError(f'{name}: tags are required and must fit in 250 characters.')
        if not point['topic'] or len(point['rules']) > 20000 or len(point['mistakes']) > 3000:
            raise ValueError(f'{name}: topic, rules or mistakes out of range.')
        questions = point['questions']
        if not 1 <= len(questions) <= 30:
            raise ValueError(f'{name}: needs 1–30 questions.')
        for index, question in enumerate(questions, 1):
            where = f'{name} #{index}'
            kind = question['type']
            if kind not in TYPES or not question['prompt'] or len(question['prompt']) > 2000:
                raise ValueError(f'{where}: invalid type or prompt.')
            if kind == 'fill_blank':
                if '[blank]' not in question['prompt'] or not question.get('answer'):
                    raise ValueError(f'{where}: fill_blank needs [blank] and an answer.')
                if len(question.get('acceptedAnswers', [])) > 10:
                    raise ValueError(f'{where}: too many accepted answers.')
            else:
                options = question.get('options') or []
                if not 2 <= len(options) <= 4 or not 0 <= question.get('correctOptionIndex', -1) < len(options):
                    raise ValueError(f'{where}: needs 2–4 options and a valid correct option.')
                if len(set(options)) != len(options):
                    raise ValueError(f'{where}: duplicate options.')
                # LEWA's error_correction: options are parts of the sentence, the answer is the part with the mistake.
                if kind == 'error_correction' and (any(option not in question['prompt'] for option in options) or
                        not question.get('correction') or question['correction'] == options[question['correctOptionIndex']]):
                    raise ValueError(f'{where}: options must be parts of the sentence and correction must fix the wrong part.')


def lesson_request(point):
    tag = ', '.join(point['tags'])
    questions = []
    for question in point['questions']:
        item = dict(type=question['type'], prompt=question['prompt'], explanation=question.get('explanation'), tag=tag,
                    acceptedAnswers=question.get('acceptedAnswers', []), caseSensitive=False)
        if question['type'] == 'fill_blank':
            item['answer'] = question['answer']
        else:
            item['options'] = question['options']
            item['correctOptionIndex'] = question['correctOptionIndex']
            if question['type'] == 'error_correction':
                item['correction'] = question['correction']
        questions.append(item)
    return dict(title=point['title'], skillType='grammar', difficultyLevel=point['level'],
                estimatedMinutes=max(5, len(questions)), isActive=True,
                grammar=dict(topic=point['topic'], rules=point['rules'], commonMistakes=point['mistakes'], questions=questions))


def admin_api(base):
    project = ET.parse(REPO / 'backend/EnglishLearning.Api/EnglishLearning.Api.csproj')
    secrets_id = project.findtext('.//UserSecretsId')
    secrets = json.loads((Path(os.environ['APPDATA']) / 'Microsoft/UserSecrets' / secrets_id / 'secrets.json').read_text(encoding='utf-8-sig'))
    def secret(name):
        return secrets.get('BootstrapAdmin:' + name) or secrets.get('BootstrapAdmin', {}).get(name)
    if not secret('Email') or not secret('Password'):
        raise ValueError('Initialize the local admin before importing.')

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None
    opener = urllib.request.build_opener(NoRedirect())
    token = None
    def api(method, route, body=None, content_type='application/json'):
        headers = {'Accept': 'application/json'}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        data = None
        if body is not None:
            headers['Content-Type'] = content_type
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode('utf-8')
        req = urllib.request.Request(base + '/api/v1/' + route, data, headers, method=method)
        try:
            with opener.open(req, timeout=100) as response:
                text = response.read()
                return json.loads(text) if text else None
        except urllib.error.HTTPError as error:
            detail = error.read().decode('utf-8', errors='replace')
            raise RuntimeError(f'{method} {route}: HTTP {error.code}: {detail}') from None
    token = api('POST', 'auth/login', dict(email=secret('Email'), password=secret('Password')))['accessToken']
    return api


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, default=REPO / 'backend/course-data')
    parser.add_argument('--base-url', default='http://localhost:5000')
    parser.add_argument('--cover', type=Path, default=REPO / 'frontend/public/illustrations/speaking-reading-books.webp')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--update', action='store_true',
                        help='With --apply: overwrite the lessons of the published library with these files (same titles only).')
    args = parser.parse_args()
    base = args.base_url.rstrip('/')
    url = urllib.parse.urlsplit(base)
    if url.hostname not in ('localhost', '127.0.0.1', '::1') or url.scheme not in ('http', 'https') or url.username or url.password or url.path or url.query or url.fragment:
        raise ValueError('This importer only sends saved credentials to a local API origin.')

    points = load_points(args.data)
    validate(points)
    for level in LEVELS:
        count = sum(point['level'] == level for point in points)
        if count:
            print(f'{level}: {count} points, {sum(len(p["questions"]) for p in points if p["level"] == level)} questions')
    print(f'Validated {len(points)} grammar points.')
    if not args.apply:
        print('Dry run only. Add --apply to create and publish the course.')
        return

    api = admin_api(base)
    found = api('GET', 'admin/courses?' + urllib.parse.urlencode(dict(search=COURSE_TITLE, pageSize=24)))
    matches = [item for item in found['items'] if item['title'] == COURSE_TITLE]
    if len(matches) > 1:
        raise ValueError('More than one course has the library title; resolve it in the admin page first.')
    requests = [lesson_request(point) for point in points]
    titles = [request['title'] for request in requests]
    if matches:
        course = api('GET', f"admin/courses/{matches[0]['courseId']}")
        existing = [lesson['title'] for lesson in course['lessons']]
        if course['isPublished']:
            if existing == titles and args.update:
                for lesson, request in zip(course['lessons'], requests):
                    api('PUT', f"admin/courses/{course['courseId']}/lessons/{lesson['lessonId']}", request)
                print(f"Updated {len(requests)} lessons of published course {course['courseId']}.")
                return
            if existing == titles:
                print(f"Already imported and published: course {course['courseId']}. Use --update to push edited content.")
                return
            raise ValueError('The published library differs from these files; edit it in the admin page instead.')
        if existing != titles[:len(existing)]:
            raise ValueError('An unpublished course with the library title has other lessons; refusing to overwrite it.')
        print(f"Resuming course {course['courseId']} ({len(existing)} lessons already saved).")
    else:
        course = api('POST', 'admin/courses', dict(title=COURSE_TITLE, description=COURSE_DESCRIPTION,
            difficultyLevel='A1', estimatedMinutes=requests[0]['estimatedMinutes'], skills=['grammar']))
        placeholder = course['lessons'][0]['lessonId']
        course = api('PUT', f"admin/courses/{course['courseId']}/lessons/{placeholder}", requests[0])
        print(f"Created course {course['courseId']}.")
    course_id = course['courseId']
    for request in requests[len(course['lessons']):]:
        course = api('POST', f'admin/courses/{course_id}/lessons', request)
        print('Added: ' + request['title'], flush=True)
    if [lesson['title'] for lesson in course['lessons']] != titles:
        raise ValueError('Saved lessons differ from the files; the course was left unpublished.')
    if not course.get('coverImageUrl'):
        # Publishing requires an uploaded cover; the default is an illustration already in the frontend.
        boundary = 'grammar-library-' + uuid.uuid4().hex
        mime = mimetypes.guess_type(args.cover.name)[0] or 'application/octet-stream'
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="kind"\r\n\r\ncover\r\n'
                f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="cover{args.cover.suffix.lower()}"\r\n'
                f'Content-Type: {mime}\r\n\r\n').encode() + args.cover.read_bytes() + f'\r\n--{boundary}--\r\n'.encode()
        cover = api('POST', 'admin/uploads', body, 'multipart/form-data; boundary=' + boundary)['url']
        api('PUT', f'admin/courses/{course_id}', dict(title=COURSE_TITLE, description=COURSE_DESCRIPTION, coverImageUrl=cover))
        print('Uploaded cover: ' + args.cover.name)
    api('POST', f'admin/courses/{course_id}/publish')
    print(f'Published course {course_id} with {len(titles)} grammar lessons.')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    try:
        main()
    except (ValueError, OSError, RuntimeError, KeyError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
