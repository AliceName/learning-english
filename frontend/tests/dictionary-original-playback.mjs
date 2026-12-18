import assert from "node:assert/strict";
import { readFile, writeFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import { pathToFileURL } from "node:url";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE_PATH ? pathToFileURL(process.env.PLAYWRIGHT_MODULE_PATH).href : "playwright");
const bytes = await readFile(new URL("../../backend/EnglishLearning.Api/Resources/Vocabulary/Recordings/En-us-match.ogg", import.meta.url));
const hash = createHash("sha256").update(bytes).digest("hex");
assert.equal(hash, "71bec08d01a0622ac95c4290aa256104cf11745f61b323f1e3e2f659a3bf5866");
const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage();
const report = { testedAt: new Date().toISOString(), browser: browser.version(), hash, bytes: bytes.length,
  source: "local original OGG, intercepted test responses, native playback and native browser speech", checks: [] };
try {
  await page.addInitScript(() => {
    window.events = [];
    const record = (kind, data = {}) => window.events.push({ kind, t: Math.round(performance.now()), ...data });
    document.addEventListener("click", event => {
      if (event.target.closest("#dictionary-panel [data-pronunciation] button")) record("click");
    }, true);
    for (const kind of ["playing", "ended", "error"]) document.addEventListener(kind, event => {
      if (event.target instanceof HTMLAudioElement) record(kind, { position: event.target.currentTime });
    }, true);
    if (window.speechSynthesis) {
      const speak = window.speechSynthesis.speak.bind(window.speechSynthesis);
      window.speechSynthesis.speak = utterance => {
        record("speak", { text: utterance.text, lang: utterance.lang });
        for (const name of ["start", "end", "error"]) utterance.addEventListener(name,
          event => record("tts-" + name, { error: event.error }));
        return speak(utterance);
      };
    }
  });
  let scenario = "original";
  await page.route("**/api/auth/me", route => route.fulfill({ json: { userId: 42 } }));
  await page.route("**/api/learning-activity**", route => route.fulfill({ status: 204 }));
  await page.route("**/api/vocabulary?*", route => route.fulfill({ json: {
    word: "match", language: "en", direction: "en-en", source: "mongodb", provider: "dictionaryApi", isPersisted: true,
    entries: [{ word: "match", phonetics: [{ text: "/mætʃ/", sourceUrl: "https://commons.wikimedia.org/w/index.php?curid=825478",
      audio: "https://api.dictionaryapi.dev/media/pronunciations/en/match-us.mp3" }], meanings: [], sourceUrls: [] }]
  }}));
  await page.route("**/api/vocabulary/audio/prepare", async route => {
    const mode = scenario;
    if (mode !== "original") await new Promise(resolve => setTimeout(resolve, mode === "slow" ? 4000 : 900));
    if (mode === "error") return route.fulfill({ status: 503, json: { code: "audio_unavailable", title: "Nguồn âm thanh tạm thời chưa sẵn sàng. Vui lòng thử lại." } });
    await route.fulfill({ json: { status: "ready", contentType: "audio/ogg", sizeBytes: bytes.length,
      playbackUrl: "/api/vocabulary/audio?word=match&entry=0&phonetic=1",
      attribution: { locale: "en-US", author: "Dvortygirl", licenseName: "CC BY-SA 3.0" } } });
  });
  await page.route("**/api/vocabulary/audio?*", route => route.fulfill({ body: bytes, contentType: "audio/ogg" }));
  await page.goto(process.env.VOCABULARY_TEST_BASE_URL ?? "http://127.0.0.1:3127", { timeout: 60000 });
  await page.getByRole("button", { name: "Mở từ điển", exact: true }).click();
  const input = page.getByLabel("Bạn muốn tra từ nào?");
  for (const mode of ["original", "error", "slow"]) {
    scenario = mode;
    await page.evaluate(() => { window.events = []; });
    await input.fill("match");
    await input.press("Enter");
    const button = page.getByRole("button", { name: mode === "original" ? "Nghe giọng Mỹ" : /Đang chuẩn bị/ }).first();
    await button.click({ timeout: 7500 });
    await page.waitForFunction(() => window.events.some(e => ["ended", "tts-end", "tts-error"].includes(e.kind)),
      null, { timeout: 7500 }).catch(() => {});
    if (mode === "slow") await page.waitForTimeout(1650);
    const state = await page.evaluate(() => ({
      events: window.events,
      voices: window.speechSynthesis?.getVoices().filter(v => v.lang.startsWith("en")).length,
      message: Array.from(document.querySelectorAll("#dictionary-panel [role=status]")).map(n => n.textContent).filter(Boolean),
    }));
    const events = state.events.map(e => e.kind);
    const delta = (kind) => state.events.find(e => e.kind === kind)?.t - state.events.find(e => e.kind === "click")?.t;
    const ok = mode === "original" ? events.includes("playing") && state.events.some(e => e.kind === "ended" && e.position > 0) && !events.includes("speak")
      : events.includes("tts-start") && events.includes("tts-end") && !events.includes("playing") &&
        (mode !== "slow" || delta("speak") >= 2900 && delta("speak") < 3700);
    report.checks.push({ mode, ok, delayMs: delta(mode === "original" ? "playing" : "speak"), ...state });
  }
  assert.ok(report.checks.every(c => c.ok), "Native playback or TTS did not complete. See the report.");
} finally {
  await browser.close();
  const text = JSON.stringify(report, null, 2);
  if (process.env.LEWA_PLAYBACK_REPORT) await writeFile(process.env.LEWA_PLAYBACK_REPORT, text);
  console.log(text);
}
