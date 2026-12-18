// Run only with a disposable SQL database and an empty local mail pickup folder on the QA API.
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE_PATH ? pathToFileURL(process.env.PLAYWRIGHT_MODULE_PATH).href : "playwright");

const base = "http://127.0.0.1:3115";
const mailbox = process.env.PASSWORD_RESET_TEST_MAIL;
assert.ok(mailbox && path.isAbsolute(mailbox) && process.env.AUTH_TEST_BASE_URL === base,
  "Set PASSWORD_RESET_TEST_MAIL and AUTH_TEST_BASE_URL for the isolated test site on port 3115.");
const report = path.resolve(import.meta.dirname, "../../reports/password-recovery");
await fs.mkdir(report, { recursive: true });
const filesBefore = new Set(await fs.readdir(mailbox));
const email = `reset-${randomUUID().slice(0, 8)}@example.invalid`;
const password = `Test-${randomUUID()}`;
const newPassword = `New-${randomUUID()}`;
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({ viewport: { width: 1366, height: 900 } });
const page = await context.newPage();
const errors = [];
let sentLinkOverHttp = false;
context.on("request", request => {
  if (/reset-password[?#].*token=/i.test(request.url())) sentLinkOverHttp = true;
});
context.on("page", tab => tab.on("pageerror", error => errors.push(error.name)));
page.on("pageerror", error => errors.push(error.name));
page.setDefaultTimeout(45000);

async function screenshot(name) {
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  await page.screenshot({ path: path.join(report, name + ".png"), fullPage: true });
}

async function readMail() {
  const deadline = Date.now() + 15000;
  while (Date.now() < deadline) {
    for (const file of await fs.readdir(mailbox)) {
      if (filesBefore.has(file) || !file.endsWith(".eml")) continue;
      const raw = await fs.readFile(path.join(mailbox, file), "utf8").catch(() => "");
      const [headers, body] = raw.split(/\r?\n\r?\n/, 2);
      if (!body || !headers.includes("To: " + email)) continue;
      const html = Buffer.from(body, "base64").toString("utf8");
      if (html.includes("</html>")) return html;
    }
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  throw new Error("Timed out waiting for the test mailbox");
}

const button = name => page.getByRole("button", { name, exact: true });
const field = name => page.getByLabel(name, { exact: true }).filter({ visible: true });
const post = (name, data, origin = base) => context.request.post(base + "/api/auth/" + name,
  { data, headers: { Origin: origin }, timeout: 45000 });

try {
  const registration = await post("register", { email, password, confirmPassword: password, fullName: "LEWA QA" });
  assert.equal(registration.status(), 201);
  assert.equal((await post("login", { email, password })).status(), 200);
  assert.equal((await post("forgot-password", { email }, "https://example.invalid")).status(), 403);
  assert.equal((await post("forgot-password", { email: "invalid" })).status(), 400);
  assert.equal((await post("reset-password", { token: "x".repeat(9000) })).status(), 413);
  console.log("PASS isolated registration and login, origin, invalid email and body limits");

  await page.goto(base + "/login");
  await page.getByRole("link", { name: "Quên mật khẩu?" }).click();
  await page.waitForURL(base + "/forgot-password");
  await screenshot("forgot-empty");
  await field("Địa chỉ email").fill("invalid");
  await button("Gửi liên kết").click();
  await page.getByText("Vui lòng nhập địa chỉ email hợp lệ.").waitFor();
  await field("Địa chỉ email").fill(email);
  await screenshot("forgot-desktop");
  await button("Gửi liên kết").click();
  await page.getByRole("heading", { name: "Kiểm tra hộp thư" }).waitFor();
  await page.setViewportSize({ width: 390, height: 850 });
  await screenshot("sent-mobile");
  const html = await readMail();
  const inbox = await context.newPage();
  await inbox.setContent(html);
  const action = inbox.getByRole("link", { name: "Đặt lại mật khẩu", exact: true });
  const link = new URL(await action.getAttribute("href"));
  assert.equal(link.origin + link.pathname, base + "/reset-password");
  assert.ok(!link.search && link.hash.startsWith("#token="));
  await action.click();
  await inbox.getByLabel("Mật khẩu mới", { exact: true }).waitFor();
  await inbox.screenshot({ path: path.join(report, "reset-desktop.png"), fullPage: true });
  console.log("PASS recovery navigation, local email delivery and clickable email button");

  const fillPasswords = async (tab, first, second) => {
    await tab.getByLabel("Mật khẩu mới", { exact: true }).fill(first);
    await tab.getByLabel("Xác nhận mật khẩu mới", { exact: true }).fill(second);
    await tab.getByRole("button", { name: "Đặt lại mật khẩu", exact: true }).click();
  };
  await fillPasswords(inbox, "short", "short");
  await inbox.getByText("Mật khẩu mới phải có từ 8 đến 128 ký tự.").waitFor();
  await fillPasswords(inbox, newPassword, "different");
  await inbox.getByText("Mật khẩu xác nhận không khớp.").waitFor();
  await fillPasswords(inbox, password, password);
  await inbox.getByText("Mật khẩu mới phải khác mật khẩu hiện tại.").waitFor();
  await page.goto(link.href);
  await field("Mật khẩu mới").waitFor();
  await page.setViewportSize({ width: 820, height: 1000 });
  await screenshot("reset-tablet");
  await page.setViewportSize({ width: 390, height: 850 });
  await screenshot("reset-mobile");
  await button("Hiện mật khẩu mới").click();
  assert.equal(await field("Mật khẩu mới").getAttribute("type"), "text");
  await button("Ẩn mật khẩu mới").click();
  await fillPasswords(inbox, newPassword, newPassword);
  await inbox.waitForURL(url => url.pathname === "/login");
  await inbox.getByText("Đã đặt lại mật khẩu. Hãy đăng nhập bằng mật khẩu mới.").waitFor();
  assert.equal((await context.request.get(base + "/api/auth/me")).status(), 401);
  console.log("PASS password validation, show/hide, reset, login redirect and previous session revocation");

  await fillPasswords(page, password, password);
  await page.getByRole("heading", { name: "Liên kết không còn hiệu lực" }).waitFor();
  await screenshot("used-mobile");
  assert.equal((await post("login", { email, password })).status(), 401);
  await inbox.getByLabel("Địa chỉ email", { exact: true }).fill(email);
  await inbox.getByLabel("Mật khẩu", { exact: true }).fill(newPassword);
  await inbox.getByRole("button", { name: "Đăng nhập vào không gian học" }).click();
  await inbox.waitForURL(url => url.pathname === "/account", { timeout: 60000 });
  assert.equal((await context.request.get(base + "/api/auth/me")).status(), 200);
  await page.goto(base + "/reset-password");
  await page.getByRole("link", { name: "Yêu cầu liên kết mới" }).click();
  await page.waitForURL(base + "/forgot-password");
  await screenshot("forgot-mobile");
  await page.setViewportSize({ width: 820, height: 1000 });
  await screenshot("forgot-tablet");
  assert.equal(sentLinkOverHttp, false);
  assert.deepEqual(errors, []);
  console.log("PASS link replay, missing link, old password rejected, new login, responsive UI and no token in request URLs");
} catch (error) {
  await page.screenshot({ path: path.join(report, "failure.png"), fullPage: true }).catch(() => {});
  throw new Error(String(error).replace(/#token=[^\s"']+/g, "#token=[hidden]"));
} finally {
  await browser.close();
}
