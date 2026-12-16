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

function load(file, imports, fetch) {
  const source = fs.readFileSync(path.join(root, file), "utf8");
  const compiled = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
  } }).outputText;
  const exports = {};
  vm.runInNewContext(compiled, { exports, require(name) {
    assert.ok(Object.hasOwn(imports, name), `Unexpected module: ${name}`);
    return imports[name];
  }, fetch, Request, Response, Headers, URL, Buffer, TextDecoder, AbortSignal, Date,
  process: { env: { NODE_ENV: "production" } } }, { filename: file });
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
