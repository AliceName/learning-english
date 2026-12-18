// Run with node scripts/test-dictionary-live.cjs. Uses configured Gemini quota
// and creates temporary Cloudinary smoke assets. No credentials in the summary.
const fs = require('node:fs');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const wikimediaOnly = process.argv[2] === '--wikimedia-only';
if (process.argv.length > (wikimediaOnly ? 3 : 2)) {
  console.error('node scripts/test-dictionary-live.cjs [--wikimedia-only]');
  process.exit(2);
}
const root = path.resolve(__dirname, '..');
const tests = 'backend/EnglishLearning.Api.Tests';
const dir = path.join(root, 'reports', 'dictionary-live-' + new Date().toISOString().replace(/[:.]/g, '-'));
fs.mkdirSync(dir, { recursive: true });
const file = name => path.join(dir, name);
const results = [];

function run(name, args, extra = {}) {
  console.log('Đang kiểm tra ' + name + ' ...');
  const log = fs.openSync(file(name + '.log'), 'w');
  try {
    const proc = spawnSync('dotnet', args, {
      cwd: root, stdio: ['ignore', log, log],
      env: { ...process.env, Logging__EventLog__LogLevel__Default: 'None',
        LEWA_LIVE_MEDIA_ONLY: '0', LEWA_LIVE_GEMINI_PROBE: '0', ...extra }
    });
    if (proc.error) console.error(proc.error.message);
    return proc.status === 0;
  } finally {
    fs.closeSync(log);
  }
}

function read(name) {
  return fs.existsSync(file(name)) ? fs.readFileSync(file(name), 'utf8').replace(/^\uFEFF/, '') : '';
}

function report(name, passed, reason = '') {
  const status = passed ? 'ĐẠT' : 'CHƯA ĐẠT';
  results.push({ name, passed, reason });
  console.log([name, status, reason].filter(Boolean).join(' | '));
  if (!passed) process.exitCode = 1;
  fs.writeFileSync(file('summary.json'), JSON.stringify(results, null, 2));
}

function check(name, suite, env) {
  const ok = run(name, ['test', tests, '--no-build', '--filter', 'FullyQualifiedName~' + suite,
    '--results-directory', dir, '--logger', 'trx;LogFileName=' + name + '.trx'], env);
  // The test runner also exits successfully for skipped or unmatched tests.
  const trx = read(name + '.trx');
  const passed = ok && /<UnitTestResult\b[^>]*\boutcome="Passed"/.test(trx);
  const reason = trx.match(/dictionary_network_blocked|dictionary_ai_limit|dictionary_unavailable|invalid_ai_response|10013|Máy chủ bị chặn kết nối đến nguồn âm thanh|MongoConnectionException|MongoServerSelectionException/i);
  const http = [...trx.matchAll(/GET https:\/\/([\w.-]+)\/\S+ -&gt; (\d{3})/g)]
    .filter(m => Number(m[2]) >= 400).map(m => m[1] + ' HTTP ' + m[2]);
  report(name, passed, passed ? '' : reason?.[0] || [...new Set(http)].join(', ') || 'Xem ' + name + '.log');
}

function wikimedia() {
  check('Wikimedia', 'LiveDictionaryAudioTests', {
    ENGLISHLEARNING_RUN_LIVE_AUDIO_TEST: '1', ENGLISHLEARNING_AUDIO_SMOKE_REPORT: file('wikimedia.json')
  });
}

console.log('Thư mục kết quả ' + dir);
if (!run('Build', ['build', tests, '--no-restore'])) {
  report('Build', false, 'Xem Build.log');
} else if (wikimediaOnly) {
  wikimedia();
} else {
  const api = { LEWA_RUN_LIVE_DICTIONARY: '1', LEWA_LIVE_REPORT: file('api.json') };
  check('Gemini', 'DictionaryAcceptanceLiveTests', { ...api, LEWA_LIVE_GEMINI_PROBE: '1' });
  wikimedia();
  const ok = run('Cloudinary', ['run', '--project', 'backend/EnglishLearning.Api', '--no-build', '--',
    '--cloudinary-dictionary-smoke=true', '--cloudinary-smoke-report=' + file('cloud.json')]);
  let cloud;
  try { cloud = JSON.parse(read('cloud.json')); } catch { /* No complete result. */ }
  const pending = cloud?.assetsNeedingCleanup?.length;
  const passed = ok && cloud?.status === 'passed' && pending === 0;
  report('Cloudinary', passed, pending ? 'Còn tài sản cần dọn, xem cloud.json' :
    passed ? '' : cloud?.errorCode || 'Xem Cloudinary.log');
  check('LEWA-API', 'DictionaryAcceptanceLiveTests', api);
}
console.log('Báo cáo ' + file('summary.json'));
