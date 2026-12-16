import { NextResponse, type NextRequest } from "next/server";
import { backendUrl, isSameOrigin } from "@/lib/server-auth";
import { isRefreshToken, readIssuedSession, REFRESH_COOKIE, setBrowserSession } from "@/lib/server-session";
import { backendRequestSignal, isBackendTimeout } from "@/lib/backend-request";
import { InvalidBody, readJsonBody } from "@/lib/read-json-body";

const headers = { "Cache-Control": "no-store" };

export async function POST(request: NextRequest) {
  if (!isSameOrigin(request)) return NextResponse.json({ title: "Yêu cầu không hợp lệ." }, { status: 403, headers });
  let body: { email: string; password: string };
  try {
    const { email, password } = await readJsonBody(request, 16 * 1024);
    if (typeof email !== "string" || typeof password !== "string") throw new InvalidBody(400);
    body = { email, password };
  } catch (error) {
    const tooLarge = error instanceof InvalidBody && error.status === 413;
    return NextResponse.json({ title: tooLarge ? "Dữ liệu đăng nhập quá lớn." : "Vui lòng nhập email và mật khẩu." },
      { status: tooLarge ? 413 : 400, headers });
  }

  try {
    const previousRefreshToken = request.cookies.get(REFRESH_COOKIE)?.value;
    const upstream = await fetch(backendUrl("/api/v1/auth/login"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: body.email, password: body.password, useRefreshSession: true,
        previousRefreshToken: isRefreshToken(previousRefreshToken) ? previousRefreshToken : undefined }),
      cache: "no-store",
      signal: backendRequestSignal(request.signal),
    });
    if (!upstream.ok) {
      const response = new NextResponse(upstream.body, {
        status: upstream.status,
        headers: { ...headers, "Content-Type": "application/json" },
      });
      const retryAfter = upstream.headers.get("Retry-After");
      if (retryAfter) response.headers.set("Retry-After", retryAfter);
      return response;
    }

    const result = await readIssuedSession(upstream);

    const response = NextResponse.json({ user: result.user, expiresAt: result.expiresAt }, { headers });
    setBrowserSession(response, result);
    return response;
  } catch (error) {
    if (request.signal.aborted) return new NextResponse(null, { status: 499, headers });
    if (isBackendTimeout(error)) {
      return NextResponse.json({ title: "Yêu cầu đăng nhập đã hết thời gian chờ.", detail: "Máy chủ phản hồi quá lâu. Vui lòng thử lại." }, {
        status: 504, headers,
      });
    }
    return NextResponse.json({ title: "Chưa thể đăng nhập.", detail: "Hệ thống đang bận. Vui lòng thử lại sau." }, {
      status: 503, headers,
    });
  }
}
