"""Pre-generate dictation audio with Kokoro-82M (offline) and link it to the sentences through the API.

  generate  Read every dictation sentence from the API (admin/dictation/sentences) and write one MP3 per sentence and
            voice to --out (default data/dictation-audio/<voice>/<id>.mp3, outside git). Existing files are kept,
            so a rerun resumes. Run this with the Python environment that has kokoro-onnx installed, e.g.
            %LOCALAPPDATA%\\lewa-tts\\venv\\Scripts\\python.exe. Needs ffmpeg on PATH.
  upload    Dry run by default: count the MP3 files whose sentence has no audio for that voice yet. With --apply,
            upload each one (POST admin/uploads, kind=audio; Cloudinary when enabled) and link it
            (PUT admin/dictation/audio/<id>/<voice>). Reruns skip sentences that already have audio.
  export    Write every stored sentence/voice -> media URL link to --links (default data/dictation-audio/links.json).
  link      Dry run by default: count the links in --links whose sentence has no audio for that voice yet in this
            environment. With --apply, link each one (PUT admin/dictation/audio/<id>/<voice>) without uploading.
            Only works when this environment reads the same media storage (same Cloudinary account and
            Cloudinary:EnvironmentPrefix) as the one the links were exported from; the API checks every file exists.

Each environment (local, deploy) has its own DictationAudio table. An environment with its own media storage needs
`upload` (the MP3 files can be reused; only `generate` needs Kokoro). A second local database on the same media
storage, for example a teammate's machine, only needs `export` here and `link --apply` there.

Credentials: for a local API origin the admin login comes from the API project's .NET User Secrets
(BootstrapAdmin:Email/Password). For any other origin the URL must be https and the login comes from the
LEWA_ADMIN_EMAIL and LEWA_ADMIN_PASSWORD environment variables.

Voices: us = af_heart (American English), gb = bf_emma (British English). Model: Kokoro-82M (Apache-2.0) via
kokoro-onnx (MIT); model files kokoro-v1.0.onnx and voices-v1.0.bin from
https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
import xml.etree.ElementTree as ET
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
VOICES = {'us': ('af_heart', 'en-us'), 'gb': ('bf_emma', 'en-gb')}
LOCAL_HOSTS = ('localhost', '127.0.0.1', '::1')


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


class Api:
    def __init__(self, base_url):
        self.base = base_url.rstrip('/')
        url = urllib.parse.urlsplit(self.base)
        if url.scheme not in ('http', 'https') or url.path or url.query or url.username:
            raise ValueError('--base-url must be an origin such as http://localhost:5000.')
        if url.hostname in LOCAL_HOSTS:
            settings = secrets()
            email, password = settings.get('BootstrapAdmin:Email'), settings.get('BootstrapAdmin:Password')
        elif url.scheme == 'https':
            email, password = os.environ.get('LEWA_ADMIN_EMAIL'), os.environ.get('LEWA_ADMIN_PASSWORD')
        else:
            raise ValueError('A non-local API must use https.')
        if not email or not password:
            raise ValueError('No admin login found (User Secrets for a local API, LEWA_ADMIN_EMAIL/LEWA_ADMIN_PASSWORD otherwise).')
        self.token = None
        self.login_body = json.dumps(dict(email=email, password=password)).encode('utf-8')
        self.login()

    def login(self):
        self.token = None
        self.token = self.call('POST', 'auth/login', self.login_body, 'application/json')['accessToken']

    def call(self, method, route, data=None, content_type=None):
        headers = {'Accept': 'application/json'}
        if self.token:
            headers['Authorization'] = 'Bearer ' + self.token
        if content_type:
            headers['Content-Type'] = content_type
        relogged = False
        for attempt in range(40):
            try:
                with urllib.request.urlopen(urllib.request.Request(self.base + '/api/v1/' + route, data, headers, method=method),
                                            timeout=120) as response:
                    text = response.read()
                    return json.loads(text) if text else None
            except urllib.error.HTTPError as error:
                body = error.read().decode('utf-8', 'replace')[:300]
                # The media store allows a limited number of calls per hour (Cloudinary): wait for the window to reset
                # instead of failing, so a long upload finishes on its own (up to about three hours of waiting).
                # Access tokens are short-lived; a long upload signs in again once and repeats the request.
                if error.code == 401 and self.token and route != 'auth/login' and not relogged:
                    relogged = True
                    self.login()
                    headers['Authorization'] = 'Bearer ' + self.token
                    continue
                limited = 'rate_limited' in body
                # 504: the media store timed out; that upload may still have landed, so a retry can leave one unused file.
                if error.code in (429, 503, 504) and attempt < (39 if limited else 3):
                    delay = max(int(error.headers.get('Retry-After') or 5), 300 if limited else 30 if error.code == 504 else 0)
                    if limited:
                        print(f'Media storage rate limit reached; waiting {delay // 60} min before retrying.', flush=True)
                    time.sleep(delay)
                    continue
                raise RuntimeError(f'{method} {route}: HTTP {error.code}: {body}') from None

    def upload_mp3(self, path):
        boundary = uuid.uuid4().hex
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="kind"\r\n\r\naudio\r\n'
                f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
                'Content-Type: audio/mpeg\r\n\r\n').encode('utf-8') + path.read_bytes() + f'\r\n--{boundary}--\r\n'.encode('utf-8')
        return self.call('POST', 'admin/uploads', body, 'multipart/form-data; boundary=' + boundary)['url']


def generate(args, sentences):
    from kokoro_onnx import Kokoro  # Only this command needs the Kokoro environment.
    import numpy as np
    models = Path(args.models)
    kokoro = Kokoro(str(models / 'kokoro-v1.0.onnx'), str(models / 'voices-v1.0.bin'))
    todo = [(item, voice) for voice in args.voices for item in sentences if not (args.out / voice / f"{item['id']}.mp3").exists()]
    print(f'{len(sentences)} sentences × {len(args.voices)} voices; {len(todo)} files to make.', flush=True)
    started = time.time()
    for done, (item, voice) in enumerate(todo, 1):
        name, lang = VOICES[voice]
        samples, rate = kokoro.create(item['text'], voice=name, speed=1.0, lang=lang)
        pcm = (np.clip(samples, -1, 1) * 32767).astype('<i2').tobytes()
        target = args.out / voice / f"{item['id']}.mp3"
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as folder:
            source, encoded = Path(folder) / 'audio.wav', Path(folder) / 'audio.mp3'
            with wave.open(str(source), 'wb') as file:
                file.setnchannels(1); file.setsampwidth(2); file.setframerate(rate); file.writeframes(pcm)
            subprocess.run(['ffmpeg', '-loglevel', 'error', '-y', '-i', str(source), '-ac', '1', '-codec:a', 'libmp3lame',
                            '-b:a', '48k', str(encoded)], check=True)
            encoded.replace(target)
        if done % 25 == 0 or done == len(todo):
            print(f'{done}/{len(todo)} ({time.time() - started:.0f}s)', flush=True)


def upload(args, api, sentences):
    todo = [(item, voice) for voice in args.voices for item in sentences
            if voice not in item['voices'] and (args.out / voice / f"{item['id']}.mp3").exists()]
    missing = sum(voice not in item['voices'] and not (args.out / voice / f"{item['id']}.mp3").exists()
                  for voice in args.voices for item in sentences)
    print(f'{len(todo)} files to upload and link; {missing} sentence/voice pairs still have no MP3 (run generate).', flush=True)
    if not args.apply:
        print('Dry run only. Add --apply to upload.')
        return
    for done, (item, voice) in enumerate(todo, 1):
        url = api.upload_mp3(args.out / voice / f"{item['id']}.mp3")
        api.call('PUT', f"admin/dictation/audio/{item['id']}/{voice}", json.dumps(dict(audioUrl=url)).encode('utf-8'),
                 'application/json')
        if done % 25 == 0 or done == len(todo):
            print(f'{done}/{len(todo)}', flush=True)


def export(args, sentences):
    links = [dict(id=item['id'], voice=voice, url=url) for item in sentences for voice, url in sorted(item['urls'].items())
             if voice in args.voices]
    args.links.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.links.with_suffix('.tmp')
    temporary.write_text(json.dumps(dict(version=1, links=links), indent=1) + '\n', encoding='utf-8')
    temporary.replace(args.links)
    print(f'{len(links)} links written to {args.links}.')


def link(args, api, sentences):
    links = json.loads(args.links.read_text(encoding='utf-8'))['links']
    byid = {item['id']: item for item in sentences}
    todo = [entry for entry in links if entry['voice'] in args.voices and entry['id'] in byid
            and entry['voice'] not in byid[entry['id']]['voices']]
    planned = {(entry['id'], entry['voice']) for entry in todo}
    unknown = sum(entry['id'] not in byid for entry in links)
    missing = sum(voice not in item['voices'] and (item['id'], voice) not in planned for voice in args.voices for item in sentences)
    print(f'{len(todo)} links to add; {unknown} links name text this environment does not have; '
          f'{missing} sentence/voice pairs would still have no audio.', flush=True)
    if not args.apply:
        print('Dry run only. Add --apply to link.')
        return
    for done, entry in enumerate(todo, 1):
        try:
            api.call('PUT', f"admin/dictation/audio/{entry['id']}/{entry['voice']}",
                     json.dumps(dict(audioUrl=entry['url'])).encode('utf-8'), 'application/json')
        except RuntimeError as error:
            if done == 1 and 'HTTP 400' in str(error):
                raise RuntimeError('The first file is not in this environment\'s media storage. Check that Cloudinary is enabled '
                                   'with the same account and EnvironmentPrefix as the exporting machine, or run upload instead. '
                                   f'({error})') from None
            raise
        if done % 25 == 0 or done == len(todo):
            print(f'{done}/{len(todo)}', flush=True)


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('generate', 'upload', 'export', 'link'))
    parser.add_argument('--base-url', default='http://localhost:5000')
    parser.add_argument('--out', type=Path, default=REPO / 'data/dictation-audio')
    parser.add_argument('--models', default=str(Path(os.environ.get('LOCALAPPDATA', '.')) / 'lewa-tts/models'))
    parser.add_argument('--voices', nargs='+', choices=tuple(VOICES), default=list(VOICES))
    parser.add_argument('--level', choices=('A1', 'A2', 'B1', 'B2', 'C1'), help='Only this level.')
    parser.add_argument('--limit', type=int, help='Only the first N sentences (for a trial run).')
    parser.add_argument('--links', type=Path, default=REPO / 'data/dictation-audio/links.json')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    api = Api(args.base_url)
    sentences = [item for item in api.call('GET', 'admin/dictation/sentences') if not args.level or item['level'] == args.level]
    sentences = sentences[:args.limit] if args.limit else sentences
    if args.command == 'generate':
        generate(args, sentences)
    elif args.command == 'export':
        export(args, sentences)
    elif args.command == 'link':
        link(args, api, sentences)
    else:
        upload(args, api, sentences)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as error:
        print(f'Error: {error}', file=sys.stderr)
        sys.exit(1)
