import { cookies } from "next/headers";
import { backendUrl, SESSION_COOKIE } from "@/lib/server-auth";
import { backendRequestSignal } from "@/lib/backend-request";
import { DICTATION_VOICES, isDictationSentenceId } from "@/lib/dictation";

export async function GET(request: Request, context: { params: Promise<{ sentenceId: string }> }) {
  const headers = new Headers({ "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff" });
  const { sentenceId } = await context.params;
  const voice = new URL(request.url).searchParams.get("voice") ?? "";
  if (!isDictationSentenceId(sentenceId) || !(DICTATION_VOICES as readonly string[]).includes(voice)) return new Response(null, { status: 404, headers });
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!token) return new Response(null, { status: 401, headers });
  try {
    const range = request.headers.get("range");
    const response = await fetch(backendUrl(`/api/v1/dictation/audio/${sentenceId}?voice=${voice}`), { cache: "no-store",
      headers: { Authorization: `Bearer ${token}`, ...(range ? { Range: range } : {}) }, signal: backendRequestSignal(request.signal) });
    for (const key of ["cache-control", "content-type", "content-length", "accept-ranges", "content-range", "retry-after"]) {
      const value = response.headers.get(key); if (value) headers.set(key, value);
    }
    return new Response(response.ok || response.status === 206 ? response.body : null, { status: response.status, headers });
  } catch { return new Response(null, { status: request.signal.aborted ? 499 : 503, headers }); }
}
