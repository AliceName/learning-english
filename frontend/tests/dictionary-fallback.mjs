import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE_PATH ? pathToFileURL(process.env.PLAYWRIGHT_MODULE_PATH).href : "playwright");
const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage({ viewport: { width: 820, height: 1024 } });
const errors = [];
const words = [];
let reports = 0;
page.on("pageerror", error => errors.push(error.message));
page.setDefaultTimeout(12000);
await page.addInitScript(() => {
  window.events = [];
  Object.defineProperty(window, "speechSynthesis", { configurable: true, value: {
    getVoices: () => [], speak: item => window.events.push("speak:" + item.text), cancel: () => window.events.push("cancel"),
  } });
  document.addEventListener("playing", () => window.events.push("recording"), true);
});
const wav = Buffer.alloc(8044);
wav.write("RIFF"); wav.writeUInt32LE(wav.length - 8, 4); wav.write("WAVEfmt ", 8); wav.writeUInt32LE(16, 16);
wav.writeUInt16LE(1, 20); wav.writeUInt16LE(1, 22); wav.writeUInt32LE(8000, 24); wav.writeUInt32LE(16000, 28);
wav.writeUInt16LE(2, 32); wav.writeUInt16LE(16, 34); wav.write("data", 36); wav.writeUInt32LE(wav.length - 44, 40);
await page.route("**/api/auth/me", route => route.fulfill({ json: { userId: 1 } }));
await page.route("**/api/learning-activity**", route => route.fulfill({ status: 204 }));
await page.route("**/api/vocabulary?*", route => {
  const word = new URL(route.request().url()).searchParams.get("word");
  words.push(word);
  const ai = word === "ice cream";
  return route.fulfill({ json: {
    word, direction: "en-en", language: "en", provider: ai ? "gemini" : "dictionaryApi", isPersisted: true,
    providerAttribution: ai ? { name: "Gemini AI", url: "https://gemini.google.com/" } : undefined,
    source: "mongodb", entries: [{ word, sourceUrls: [], phonetics: ai ? [] : [{ audio: "https://example.com/voice.wav" }],
      meanings: [{ partOfSpeech: "noun", definitions: [{ definition: "Test.", synonyms: [], antonyms: [] }], synonyms: [], antonyms: [] }] }],
  } });
});
await page.route("**/api/vocabulary/report", route => {
  assert.deepEqual(route.request().postDataJSON(), { word: "ice cream", direction: "en-en" });
  reports++; return route.fulfill({ status: 204 });
});
await page.route("**/api/vocabulary/audio/prepare", async route => {
  const word = route.request().postDataJSON().word;
  await new Promise(resolve => setTimeout(resolve, word === "slow" ? 4000 : 600));
  if (word === "broken") return route.fulfill({ status: 503, json: { title: "Không có audio." } });
  return route.fulfill({ json: { status: "ready", playbackUrl: "/api/vocabulary/audio?word=" + word, contentType: "audio/wav", sizeBytes: wav.length } });
});
await page.route("**/api/vocabulary/audio?*", route => route.fulfill({ contentType: "audio/wav", body: wav }));
try {
  await page.goto(process.env.VOCABULARY_TEST_BASE_URL ?? "http://localhost:3000");
  await page.getByRole("button", { name: "Mở từ điển" }).click();
  const input = page.getByLabel("Bạn muốn tra từ nào?");
  async function submit(word) { await input.fill(word); await input.press("Enter"); }
  for (const word of ["@#$%", "", "a".repeat(101)]) {
    await submit(word);
    await page.locator("#dictionary-panel [role=alert]").waitFor();
  }
  assert.equal(words.length, 0);
  await submit("  ice   cream ");
  await page.getByText("Nghĩa do AI cung cấp · Gemini").waitFor();
  await page.getByRole("button", { name: "Báo nghĩa sai" }).click();
  await page.getByText("Đã nhận báo cáo").waitFor();
  assert.equal(reports, 1);
  await submit("slow");
  const pending = page.getByRole("button", { name: /Đang chuẩn bị/ });
  await pending.click();
  await page.waitForFunction(() => window.events.includes("speak:slow"));
  await page.waitForFunction(() => document.querySelector("#dictionary-panel audio")?.readyState >= 3);
  assert.deepEqual(await page.evaluate(() => window.events), ["speak:slow"]);
  await submit("broken"); await pending.click();
  await page.waitForFunction(() => window.events.includes("speak:broken"));
  assert.deepEqual(await page.evaluate(() => window.events), ["speak:slow", "cancel", "speak:broken"]);
  await submit("fast"); await pending.click();
  await page.waitForFunction(() => window.events.includes("recording"));
  assert.deepEqual(await page.evaluate(() => window.events), ["speak:slow", "cancel", "speak:broken", "cancel", "recording"]);
  assert.deepEqual(words, ["ice cream", "slow", "broken", "fast"]);
  assert.deepEqual(errors, []);
  console.log("Passed: invalid input, phrase normalization, AI attribution/report, 3s TTS, late recording, cancellation, failed and fast recordings.");
} finally { await browser.close(); }
