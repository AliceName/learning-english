import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";
import { fileURLToPath } from "node:url";
import { NextRequest, NextResponse } from "next/server.js";
import { cache } from "react";
import ts from "typescript";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const refresh = "a".repeat(32) + "." + "b".repeat(64);
const replacement = "c".repeat(32) + "." + "d".repeat(64);
const now = () => Math.floor(Date.now() / 1000);
const token = expiry => `header.${Buffer.from(JSON.stringify({ exp: expiry, session_exp: now() + 3600 })).toString("base64url")}.signature`;

function load(file, imports, fetch, env = {}) {
  const source = fs.readFileSync(path.join(root, file), "utf8");
  const compiled = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
  } }).outputText;
  const exports = {};
  vm.runInNewContext(compiled, { exports, require(name) {
    assert.ok(Object.hasOwn(imports, name), `Unexpected module: ${name}`);
    return imports[name];
  }, fetch, Request, Response, Headers, URL, Buffer, TextDecoder, AbortSignal, Date,
  process: { env: { NODE_ENV: "production", ...env } } }, { filename: file });
  return exports;
}

function setup(reply) {
  const calls = [];
  const fetch = async (url, init) => { calls.push({ url: String(url), init }); return reply(url, init); };
  const auth = load("src/lib/server-auth.ts", {
    "server-only": {}, "next/headers": {}, "next/server": {},
    "./backend-request": {}, react: { cache },
  }, fetch);
  const session = load("src/lib/server-session.ts", { "server-only": {}, "./server-auth": auth }, fetch);
  const { proxy, config } = load("src/proxy.ts", {
    "next/server": { NextResponse }, "@/lib/server-auth": auth, "@/lib/server-session": session,
  }, fetch);
  const request = (access = token(now() - 60), path = "/courses/23", init = {}) => {
    const headers = new Headers(init.headers);
    headers.set("cookie", `linguaai_session=${access}; linguaai_refresh=${refresh}`);
    return new NextRequest(`http://frontend.test${path}`, { ...init, headers });
  };
  return { calls, proxy, config, request, auth, session, fetch };
}

const issued = () => ({ accessToken: token(now() + 1800), refreshToken: replacement,
  expiresIn: 1800, expiresAt: new Date(Date.now() + 1800000).toISOString(), user: { userId: 42 } });

const googleOrigin = "https://lewa.test";
function googleRoutes(reply) {
  const { auth, session, calls, fetch } = setup(reply);
  const { googleRoute } = load("src/lib/google-auth-route.ts", {
    "server-only": {}, "next/server": { NextResponse },
    "./server-auth": auth, "./server-session": session,
    "./read-json-body": load("src/lib/read-json-body.ts", {}, fetch),
  }, fetch, { APP_ORIGIN: googleOrigin });
  function post(action, body, cookie = "", origin = googleOrigin, type = "application/json") {
    return googleRoute(action)(new NextRequest(googleOrigin + "/api/auth/google", {
      method: "POST", headers: { ...(origin ? { origin } : {}), "content-type": type, cookie },
      body: JSON.stringify(body),
    }));
  }
  return { post, calls };
}

test("Google endpoints require a trusted Origin, limited JSON and server cookies before forwarding", async () => {
  const { post, calls } = googleRoutes(() => Response.json({}));
  for (const origin of ["", "null", "https://lewa.test.example", "http://lewa.test"])
    assert.equal((await post("signInChallenge", {}, "", origin)).status, 403);
  assert.equal((await post("signInChallenge", {}, "", googleOrigin, "text/plain")).status, 415);
  assert.equal((await post("signIn", { credential: "x".repeat(17 * 1024) })).status, 413);
  assert.equal((await post("signIn", { credential: "sample", nonce: "a".repeat(43), binding: "x".repeat(43) })).status, 401);
  for (const action of ["status", "linkChallenge", "link", "unlink", "passwordChallenge", "setPassword"])
    assert.equal((await post(action, {})).status, 401);
  assert.equal(calls.length, 0);
});

test("Google sign-in keeps the binding and session secrets in separate HttpOnly cookies for each challenge", async () => {
  const nonce = "a".repeat(43), binding = "b".repeat(43);
  const challenge = { nonce, clientId: "web", expiresAt: new Date(Date.now() + 300000).toISOString() };
  const session = issued();
  let second = false;
  const { post, calls } = googleRoutes(url => String(url).endsWith("/challenge") ?
    Response.json({ ...challenge, nonce: second ? "c".repeat(43) : nonce, binding }) : Response.json(session));
  const start = await post("signInChallenge", {});
  assert.deepEqual(await start.json(), challenge);
  assert.equal(start.headers.get("cache-control"), "no-store");
  const cookie = start.cookies.getAll()[0];
  assert.ok(cookie.secure && cookie.httpOnly && cookie.sameSite === "lax");
  assert.equal(cookie.path, "/api/auth/google");
  assert.ok(cookie.maxAge > 0 && cookie.maxAge <= 300);
  second = true;
  assert.notEqual((await post("signInChallenge", {})).cookies.getAll()[0].name, cookie.name);
  const result = await post("signIn", { credential: "signed", nonce, binding: "fake", role: "admin" },
    cookie.name + "=" + binding + "; linguaai_refresh=" + refresh);
  assert.deepEqual(JSON.parse(calls.at(-1).init.body), { credential: "signed", nonce, binding, previousRefreshToken: refresh });
  assert.deepEqual(await result.json(), { user: session.user, expiresAt: session.expiresAt });
  assert.equal(result.cookies.get(cookie.name).maxAge, 0);
  assert.equal(result.cookies.get("linguaai_refresh").value, session.refreshToken);
  assert.equal(result.cookies.get("linguaai_session").value, session.accessToken);
});

test("Google linking uses the signed-in account and expires credentials even on provider errors", async () => {
  const nonce = "d".repeat(43);
  const { post, calls } = googleRoutes(url => String(url).endsWith("/unlink") ?
    new Response(null, { status: 204 }) : Response.json({ code: "invalid", token: "private" }, { status: 401 }));
  const cookie = "linguaai_session=owner; lewa_google_" + nonce + "=" + "e".repeat(43);
  const failure = await post("link", { credential: "bad", nonce, password: "secret" }, cookie);
  assert.deepEqual(await failure.json(), { code: "invalid" });
  assert.equal(calls[0].init.headers.Authorization, "Bearer owner");
  assert.equal(failure.cookies.get("lewa_google_" + nonce).maxAge, 0);
  assert.equal(failure.cookies.get("linguaai_session"), undefined);
  const unlinked = await post("unlink", { password: "secret", userId: 99 }, cookie);
  assert.deepEqual(JSON.parse(calls[1].init.body), { password: "secret" });
  assert.equal(unlinked.cookies.get("linguaai_session").maxAge, 0);
  assert.equal(unlinked.cookies.get("linguaai_refresh").maxAge, 0);
});

test("Google registration sends consent and a name but never trusts identity or role from the browser", async () => {
  const nonce = "f".repeat(43);
  const { post, calls } = googleRoutes(() => Response.json(issued()));
  const cookie = "lewa_google_" + nonce + "=" + "g".repeat(43);
  const response = await post("signIn", { nonce, credential: "test", createIfMissing: true,
    fullName: "  Student  ", email: "fake@example.invalid", role: "admin", subject: "fake" }, cookie);
  assert.equal(response.status, 200);
  assert.deepEqual(JSON.parse(calls[0].init.body), {
    credential: "test", nonce, binding: "g".repeat(43), createIfMissing: true, fullName: "Student",
  });
});

test("first password needs matching values, a fresh bound challenge and the current session", async () => {
  const nonce = "p".repeat(43);
  const { post, calls } = googleRoutes(() => new Response(null, { status: 204 }));
  const cookie = "linguaai_session=owner; lewa_google_" + nonce + "=" + "h".repeat(43);
  const body = { credential: "test", nonce, password: "test-only", confirmPassword: "test-only" };
  assert.equal((await post("setPassword", { ...body, confirmPassword: "different" }, cookie)).status, 400);
  assert.equal((await post("setPassword", body, "linguaai_session=owner")).status, 401);
  const result = await post("setPassword", body, cookie);
  assert.equal(calls.length, 1);
  assert.ok(calls[0].url.endsWith("/api/v1/account/google/password"));
  assert.equal(calls[0].init.headers.Authorization, "Bearer owner");
  assert.equal(result.cookies.get("linguaai_session").maxAge, 0);
  assert.equal(result.cookies.get("lewa_google_" + nonce).maxAge, 0);
});

test("production login uses the browser's exact loopback origin when Next normalizes its URL", async () => {
  const { auth, session, fetch, calls } = setup(() => Response.json(issued()));
  const { POST } = load("src/app/api/auth/login/route.ts", {
    "next/server": { NextResponse }, "@/lib/server-auth": auth, "@/lib/server-session": session,
    "@/lib/backend-request": { backendRequestSignal: signal => signal, isBackendTimeout: () => false },
    "@/lib/read-json-body": load("src/lib/read-json-body.ts", {}, fetch),
  }, fetch);
  for (const [origin, host, status] of [
    ["http://127.0.0.1:3000", "127.0.0.1:3000", 200],
    ["http://localhost:3000", "localhost:3000", 200],
    ["http://localhost:3000", "127.0.0.1:3000", 403],
    ["http://127.0.0.1:3001", "127.0.0.1:3001", 403],
    ["https://unrelated.example", "localhost:3000", 403],
  ]) {
    const response = await POST(new NextRequest("http://localhost:3000/api/auth/login", {
      method: "POST", headers: { origin, host },
      body: JSON.stringify({ email: "user@example.test", password: "test-only-password" }),
    }));
    assert.equal(response.status, status, `${origin} -> ${host}`);
  }
  assert.equal(calls.length, 2);
});

test("login and registration reject oversized requests before contacting the API", async () => {
  let calls = 0;
  const fetch = async () => { calls++; return Response.json({ title: "Fixture" }, { status: 401 }); };
  const imports = {
    "next/server": { NextResponse },
    "@/lib/server-auth": { backendUrl: path => new URL(path, "http://backend.test"), isSameOrigin: () => true },
    "@/lib/server-session": { REFRESH_COOKIE: "refresh", isRefreshToken: () => false },
    "@/lib/backend-request": { backendRequestSignal: signal => signal },
    "@/lib/read-json-body": load("src/lib/read-json-body.ts", {}, fetch),
  };
  for (const route of ["login", "register"]) {
    const { POST } = load(`src/app/api/auth/${route}/route.ts`, imports, fetch);
    const response = await POST(new NextRequest(`http://frontend.test/api/auth/${route}`, {
      method: "POST", body: JSON.stringify({ email: "user@example.test", password: "x".repeat(16 * 1024) }),
    }));
    assert.equal(response.status, 413, route);
    assert.equal(response.headers.get("cache-control"), "no-store", route);
  }
  assert.equal(calls, 0);
});

test("Writing Studio and its API renew an expired access token", async () => {
  const session = issued();
  const routes = [
    ["/writing?submission=42", "/writing/:path*"],
    ["/api/writing/submissions/42/feedback", "/api/writing/:path*"],
  ];
  for (const [path, matcher] of routes) {
    const { calls, proxy, config, request } = setup(() => Response.json(session));
    assert.ok(config.matcher.includes(matcher));
    const response = await proxy(request(undefined, path));
    assert.equal(calls.length, 1);
    assert.equal(response.cookies.get("linguaai_session").value, session.accessToken);
  }
});

test("a valid access window does not contact the refresh endpoint", async () => {
  const state = setup(() => { throw new Error("Unexpected refresh"); });
  const response = await state.proxy(state.request(token(now() + 300)));
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("x-middleware-next"), "1");
  assert.equal(state.calls.length, 0);
});

test("renewal forwards the new credentials to the current request and HttpOnly browser cookies", async () => {
  const session = issued();
  const state = setup(() => Response.json(session));
  const response = await state.proxy(state.request());
  assert.equal(state.calls.length, 1);
  assert.ok(state.calls[0].url.endsWith("/api/v1/auth/refresh"));
  assert.deepEqual(JSON.parse(state.calls[0].init.body), { refreshToken: refresh });
  assert.equal(response.cookies.get("linguaai_session").value, session.accessToken);
  assert.equal(response.cookies.get("linguaai_refresh").value, replacement);
  assert.equal(response.cookies.get("linguaai_refresh").httpOnly, true);
  assert.equal(response.cookies.get("linguaai_refresh").secure, true);
  assert.equal(response.cookies.get("linguaai_refresh").sameSite, "lax");
  assert.ok(response.headers.get("x-middleware-request-cookie").includes(session.accessToken));
  assert.ok(response.headers.get("x-middleware-request-cookie").includes(replacement));
  assert.equal(response.headers.get("cache-control"), "private, no-store");
});

test("a temporary refresh outage preserves an access token that is still valid", async () => {
  const state = setup(() => { throw new TypeError("offline fixture"); });
  const response = await state.proxy(state.request(token(now() + 20)));
  assert.equal(state.calls.length, 1);
  assert.equal(response.headers.get("x-middleware-next"), "1");
  assert.equal(response.cookies.getAll().length, 0);
});

test("an expired access token and offline refresh produce a retryable API response", async () => {
  const state = setup(() => { throw new TypeError("offline fixture"); });
  const response = await state.proxy(state.request(undefined, "/api/learning/courses/1/lessons/2/listening"));
  assert.equal(response.status, 503);
  assert.equal(response.headers.get("retry-after"), "3");
  assert.equal(response.headers.get("cache-control"), "private, no-store");
  assert.match((await response.json()).title, /gia hạn phiên/);
  assert.equal(response.cookies.getAll().length, 0);
});

test("foreign-origin requests and OPTIONS do not trigger session rotation", async () => {
  const state = setup(() => { throw new Error("Unexpected refresh"); });
  await state.proxy(state.request(undefined, "/api/account/profile", { method: "POST", headers: { Origin: "https://foreign.test" } }));
  await state.proxy(state.request(undefined, "/courses", { method: "OPTIONS" }));
  assert.equal(state.calls.length, 0);
});

test("a malformed renewal response cannot replace browser credentials", async () => {
  const state = setup(() => Response.json({ ...issued(), refreshToken: "invalid" }));
  const response = await state.proxy(state.request());
  assert.equal(response.status, 503);
  assert.equal(response.cookies.getAll().length, 0);
});

test("a revoked session response is left for normal authorization handling", async () => {
  const state = setup(() => new Response(null, { status: 401 }));
  const response = await state.proxy(state.request());
  assert.equal(response.headers.get("x-middleware-next"), "1");
  assert.equal(response.cookies.getAll().length, 0);
});
