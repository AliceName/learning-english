import { cookies } from "next/headers";
import { backendUrl, isSameOrigin, SESSION_COOKIE } from "@/lib/server-auth";
import { isWritingSummary } from "@/lib/writing-capabilities";

export async function GET(request: Request) {
  const headers = { "Cache-Control": "no-store" };
  if (!isSameOrigin(request)) return Response.json({ title: "Yêu cầu không hợp lệ." }, { status: 403, headers });
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!token) return Response.json({ title: "Vui lòng đăng nhập." }, { status: 401, headers });
  if ([...new URL(request.url).searchParams.keys()].length) return Response.json({ title: "Tham số không hợp lệ." }, { status: 400, headers });
  try {
    const response = await fetch(backendUrl("/api/v1/writing/summary"), {
      headers: { Authorization: `Bearer ${token}` }, cache: "no-store", signal: AbortSignal.any([request.signal, AbortSignal.timeout(12_000)]) });
    if (!response.ok) return new Response(response.body, { status: response.status, headers: { ...headers, "Content-Type": "application/json" } });
    const value: unknown = await response.json(); if (!isWritingSummary(value)) throw new Error();
    return Response.json(value, { headers });
  } catch { return Response.json({ title: "Chưa tải được thống kê." }, { status: 503, headers }); }
}
