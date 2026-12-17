import "server-only";
import { NextResponse, type NextRequest } from "next/server";
import { backendUrl, SESSION_COOKIE, sessionCookieOptions } from "./server-auth";
import { isRefreshToken, readIssuedSession, REFRESH_COOKIE, setBrowserSession } from "./server-session";
import { InvalidBody, readJsonBody } from "./read-json-body";

const headers = { "Cache-Control": "no-store" };
const secret = /^[A-Za-z0-9_-]{43}$/;
const prefix = "lewa_google_";
const paths = {
  signInChallenge: "/auth/google/challenge",
  signIn: "/auth/google",
  status: "/account/google/status",
  linkChallenge: "/account/google/challenge",
  link: "/account/google/link",
  unlink: "/account/google/unlink",
  passwordChallenge: "/account/google/password/challenge",
  setPassword: "/account/google/password",
};

function error(status: number, code = "unavailable") {
  return NextResponse.json({ code }, { status, headers });
}

function trustedOrigin(request: Request) {
  const origin = process.env.APP_ORIGIN ?? (process.env.NODE_ENV === "development" ? "http://localhost:3000" : "");
  if (!origin || request.headers.get("origin") !== origin) return false;
  try {
    const url = new URL(origin);
    return url.origin === origin && (url.protocol === "https:" ||
      (process.env.NODE_ENV === "development" && url.protocol === "http:" && url.hostname === "localhost"));
  } catch { return false; }
}

export function googleRoute(action: keyof typeof paths) {
  return async function POST(request: NextRequest) {
    if (!process.env.APP_ORIGIN && process.env.NODE_ENV !== "development") return error(503, "disabled");
    if (!trustedOrigin(request)) return error(403, "origin");
    if (request.headers.get("content-type")?.split(";")[0].trim().toLowerCase() !== "application/json")
      return error(415, "invalid");
    const account = paths[action].startsWith("/account/");
    const token = account ? request.cookies.get(SESSION_COOKIE)?.value : undefined;
    if (account && !token) return error(401, "session");

    const challenge = action === "signInChallenge" || action === "linkChallenge" || action === "passwordChallenge";
    const cookieOptions = {
      ...sessionCookieOptions,
      path: account ? "/api/account/google" : "/api/auth/google",
      secure: request.headers.get("origin")!.startsWith("https:"),
    };
    let consumedCookie: string | undefined;
    const body: Record<string, string | boolean> = {};
    let response: NextResponse;
    try {
      const { credential, nonce, password, confirmPassword, createIfMissing, fullName } = await readJsonBody(request, 16 * 1024);
      if (challenge && request.cookies.getAll().filter(c => c.name.startsWith(prefix)).length >= 8)
        return error(429, "limited");
      if (action === "link" || action === "unlink") {
        if (typeof password !== "string" || !password || password.length > 128) return error(400, "password");
        body.password = password;
      }
      if (action === "setPassword") {
        if (typeof password !== "string" || password.length < 8 || password.length > 128 ||
            !password.trim() || confirmPassword !== password) return error(400, "new_password");
        Object.assign(body, { password, confirmPassword });
      }
      if (action === "signIn" || action === "link" || action === "setPassword") {
        if (typeof credential !== "string" || !credential || credential.length > 12288 ||
            typeof nonce !== "string" || !secret.test(nonce)) return error(400, "invalid");
        const binding = request.cookies.get(prefix + nonce)?.value;
        if (!binding || !secret.test(binding)) return error(401, "expired");
        consumedCookie = prefix + nonce;
        Object.assign(body, { credential, nonce, binding });
      }
      if (action === "signIn") {
        if (createIfMissing === true) {
          body.createIfMissing = true;
          if (typeof fullName === "string" && fullName.trim()) body.fullName = fullName.trim();
        }
        const old = request.cookies.get(REFRESH_COOKIE)?.value;
        if (isRefreshToken(old)) body.previousRefreshToken = old;
      }
      const upstream = await fetch(backendUrl("/api/v1" + paths[action]), {
        method: "POST", headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: "Bearer " + token } : {}),
        },
        body: JSON.stringify(body), cache: "no-store", redirect: "error",
        signal: AbortSignal.any([request.signal, AbortSignal.timeout(20_000)]),
      });
      if (!upstream.ok) {
        const data = await upstream.json().catch(() => null);
        const code = typeof data?.code === "string" && /^[a-z_]{1,32}$/.test(data.code) ? data.code :
          upstream.status === 429 ? "limited" : account && upstream.status === 401 ? "session" : "unavailable";
        response = error(upstream.status, code);
      } else if (challenge) {
        const { clientId, nonce, binding, expiresAt, canRegister } = await upstream.json();
        const ttl = Math.min(300, Math.ceil((Date.parse(expiresAt) - Date.now()) / 1000));
        if (typeof clientId !== "string" || !clientId || typeof binding !== "string" || !secret.test(binding) ||
            typeof nonce !== "string" || !secret.test(nonce) || !Number.isFinite(ttl) || ttl <= 0) return error(503);
        response = NextResponse.json({ clientId, nonce, expiresAt, ...(canRegister === true ? { canRegister } : {}) }, { headers });
        response.cookies.set(prefix + nonce, binding, { ...cookieOptions, maxAge: ttl });
      } else if (action === "status") {
        const { linked, canLink, hasPassword } = await upstream.json();
        response = NextResponse.json({ linked: linked === true, canLink: canLink === true, hasPassword: hasPassword !== false }, { headers });
      } else if (action === "signIn") {
        const issued = await readIssuedSession(upstream);
        if (!issued.refreshToken) throw new Error("Missing session");
        response = NextResponse.json({ user: issued.user, expiresAt: issued.expiresAt }, { headers });
        setBrowserSession(response, issued);
      } else {
        if (upstream.status !== 204) throw new Error("Unexpected response");
        response = new NextResponse(null, { status: 204, headers });
        for (const name of [SESSION_COOKIE, REFRESH_COOKIE])
          response.cookies.set(name, "", { ...sessionCookieOptions, maxAge: 0 });
      }
    } catch (cause) {
      response = cause instanceof InvalidBody ? error(cause.status, "invalid") : error(503);
    }
    if (consumedCookie) response.cookies.set(consumedCookie, "", { ...cookieOptions, maxAge: 0 });
    return response;
  };
}
