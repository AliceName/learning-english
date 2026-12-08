import { cookies } from "next/headers";
import { backendUrl, isSameOrigin, SESSION_COOKIE } from "@/lib/server-auth";
import { DICTATION_LEVELS, isDictationSet } from "@/lib/dictation";

export async function GET(request: Request) {
  const headers = { "Cache-Control": "private, no-store" };
  if (!isSameOrigin(request)) return Response.json({ title: "Yêu cầu không hợp lệ." }, { status: 403, headers });
  const level = new URL(request.url).searchParams.get("level") ?? "A2";
  if (!(DICTATION_LEVELS as readonly string[]).includes(level))
    return Response.json({ title: "Cấp độ không hợp lệ." }, { status: 400, headers });
  // Signed-in learners get sentences they have not practised first.
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  try {
    const response = await fetch(backendUrl(`/api/v1/dictation/sentences?level=${level}&count=10`), { cache: "no-store",
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(12_000)]) });
    if (!response.ok) throw new Error("Unavailable");
    const value: unknown = await response.json();
    if (!isDictationSet(value)) throw new Error("Invalid set");
    return Response.json(value, { headers });
  } catch { return Response.json({ title: "Chưa tải được câu chép chính tả. Hãy thử lại." }, { status: 503, headers }); }
}
