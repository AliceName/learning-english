import { cookies } from "next/headers";
import { backendUrl, isSameOrigin, SESSION_COOKIE } from "@/lib/server-auth";
import { isDictationProgress, isDictationSentenceId } from "@/lib/dictation";

export async function POST(request: Request) {
  const headers = { "Cache-Control": "no-store" };
  if (!isSameOrigin(request)) return Response.json({ title: "Yêu cầu không hợp lệ." }, { status: 403, headers });
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!token) return Response.json({ title: "Vui lòng đăng nhập." }, { status: 401, headers });
  let body: { sentenceId?: unknown; correctWords?: unknown; totalWords?: unknown };
  try { body = await request.json(); } catch { return Response.json({ title: "Dữ liệu không hợp lệ." }, { status: 400, headers }); }
  const { sentenceId, correctWords, totalWords } = body ?? {};
  if (typeof sentenceId !== "string" || !isDictationSentenceId(sentenceId) || !Number.isInteger(correctWords) || !Number.isInteger(totalWords))
    return Response.json({ title: "Dữ liệu không hợp lệ." }, { status: 400, headers });
  try {
    const response = await fetch(backendUrl("/api/v1/dictation/attempts"), { method: "POST", cache: "no-store",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ sentenceId, correctWords, totalWords }),
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(12_000)]) });
    const value: unknown = await response.json().catch(() => null);
    if (response.ok && isDictationProgress(value)) return Response.json(value, { headers });
    if (response.status >= 400 && response.status < 500) return Response.json(value ?? { title: "Chưa lưu được kết quả." }, { status: response.status, headers });
    throw new Error("Unavailable");
  } catch { return Response.json({ title: "Chưa lưu được kết quả. Lượt này vẫn được chấm trên trang." }, { status: 503, headers }); }
}
