// Run: node --test frontend/tests/login-return.test.cjs
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const filename = path.join(__dirname, "..", "src", "lib", "login-return.ts");
const mod = { exports: {} };
vm.runInNewContext(ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText, { module: mod, exports: mod.exports }, { filename });
const { loginDestination } = mod.exports;

test("learner pages that send people to login are returned to after signing in", () => {
  for (const next of ["/dashboard", "/bookmarks", "/dictation", "/grammar", "/grammar?focus=sva", "/speaking/sounds",
    "/speaking/sounds/th-voiceless", "/courses/115", "/courses/115/lessons/105/grammar", "/courses/7/lessons/9/listening",
    "/courses/7/lessons/9/reading", "/flashcards", "/grammar/go-cau", "/grammar/go-cau/b1-present-perfect/for-since"])
    assert.equal(loginDestination(next, "learner"), next, next);
});

test("anything else falls back to the role's home page", () => {
  for (const next of ["", null, "https://evil.example/", "//evil.example", "/\\evil", "/grammar?focus=../x", "/grammar?focus=sva&x=1",
    "/courses/0", "/courses/99999999999", "/courses/1/lessons/2/unknown", "/speaking/sounds/A B", "/account/../admin", "/admin", "/grammar/go-cau/x", "/grammar/go-cau/A/B"])
    assert.equal(loginDestination(next, "learner"), "/account", String(next));
  assert.equal(loginDestination("/courses/2147483648", "learner"), "/account");
});

test("admins keep their admin return paths and may also open learner pages", () => {
  assert.equal(loginDestination("/admin/courses/new", "admin"), "/admin/courses/new");
  assert.equal(loginDestination("https://evil.example/", "admin"), "/admin");
  assert.equal(loginDestination("/grammar", "admin"), "/grammar");
});
