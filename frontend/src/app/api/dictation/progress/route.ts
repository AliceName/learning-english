import { cookies } from "next/headers";
import { backendUrl, isSameOrigin, SESSION_COOKIE } from "@/lib/server-auth";
import { isDictationProgress } from "@/lib/dictation";

export async function GET(request: Request) {
  const headers = { "Cache-Control": "private, no-store" };
  if (!isSameOrigin(request)) return Response.json({ title: "Yêu cầu không hợp lệ." }, { status: 403, headers });
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!token) return Response.json({ title: "Vui lòng đăng nhập." }, { status: 401, headers });
  try {
    const response = await fetch(backendUrl("/api/v1/dictation/progress"), { cache: "no-store", headers: { Authorization: `Bearer ${token}` },
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(12_000)]) });
    if (response.status === 401) return Response.json({ title: "Vui lòng đăng nhập." }, { status: 401, headers });
    const value: unknown = await response.json();
    if (!response.ok || !isDictationProgress(value)) throw new Error("Unavailable");
    return Response.json(value, { headers });
  } catch { return Response.json({ title: "Chưa tải được tiến độ chép chính tả." }, { status: 503, headers }); }
}
