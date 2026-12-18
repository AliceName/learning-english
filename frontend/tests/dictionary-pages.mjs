import assert from "node:assert/strict";
import { createServer } from "node:http";
import { pathToFileURL } from "node:url";

// Use with a local Next dev server whose API_BASE_URL points to the local stub below.
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE_PATH ? pathToFileURL(process.env.PLAYWRIGHT_MODULE_PATH).href : "playwright");
const base = process.env.VOCABULARY_TEST_BASE_URL ?? "http://127.0.0.1:3127";
assert.equal(new URL(base).hostname, "127.0.0.1");
const stub = createServer((req, res) => {
  if (req.headers.authorization !== "Bearer dictionary-fixture") return res.writeHead(401).end();
  const path = new URL(req.url, "http://localhost").pathname;
  res.setHeader("Content-Type", "application/json");
  if (path === "/api/v1/auth/me") return res.end(JSON.stringify({ userId: 1, fullName: "Dictionary Test", role: "user",
    email: "fixture@example.com", targetLevel: "A2", createdAt: "2026-01-01T00:00:00Z" }));
  if (path === "/api/v1/vocabulary") return res.end(JSON.stringify({ word: "ice cream", language: "en", direction: "en-en",
    provider: "gemini", source: "mongodb", isPersisted: true, providerAttribution: { name: "Gemini AI", url: "https://gemini.google.com/" },
    entries: [{ word: "ice cream", phonetics: [], meanings: [{ partOfSpeech: "noun",
      definitions: [{ definition: "A frozen dessert.", synonyms: [], antonyms: [] }], synonyms: [], antonyms: [] }], sourceUrls: [] }] }));
  if (path === "/api/v1/vocabulary/report" && req.method === "POST") return res.writeHead(204).end();
  res.writeHead(503).end("{}");
});
await new Promise((resolve, reject) => stub.once("error", reject).listen(Number(process.env.DICTIONARY_STUB_PORT ?? 5000), "127.0.0.1", resolve));
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  const context = await browser.newContext();
  await context.addCookies([{ name: "linguaai_session", value: "dictionary-fixture", url: base }]);
  const page = await context.newPage();
  const routes = ["/dictation", "/speaking", "/speaking/sounds", "/translation-practice", "/writing", "/grammar",
    "/grammar/go-cau", "/flashcards", "/bookmarks", "/courses"];
  for (const [i, path] of routes.entries()) {
    await page.setViewportSize([{ width: 1366, height: 900 }, { width: 820, height: 1024 }, { width: 390, height: 844 }][i % 3]);
    await page.goto(base + path, { waitUntil: "domcontentloaded", timeout: 60000 });
    await page.getByRole("button", { name: "Mở từ điển", exact: true }).click({ timeout: 15000 });
    const input = page.getByLabel("Bạn muốn tra từ nào?");
    await input.fill("ice cream", { timeout: 8000 });
    await input.press("Enter");
    await page.getByText("A frozen dessert.", { exact: true }).waitFor({ timeout: 8000 });
    await page.getByRole("button", { name: "Báo nghĩa sai" }).click();
    await page.getByText("Đã nhận báo cáo").waitFor({ timeout: 8000 });
    assert.equal(new URL(page.url()).pathname, path);
    console.log("Passed", path);
  }
} finally { await browser.close(); stub.close(); }
