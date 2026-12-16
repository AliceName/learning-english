import { cookies } from "next/headers";
import { backendUrl, isSameOrigin, SESSION_COOKIE } from "@/lib/server-auth";
import { writingSubmissionId } from "@/lib/writing";

export async function POST(request: Request, context: { params: Promise<{ submissionId: string }> }) {
  const headers = { "Cache-Control": "no-store" };
  const reject = (status: number) => Response.json({ title: "Chưa thể lấy gợi ý tham khảo." }, { status, headers });
  if (!isSameOrigin(request)) return reject(403);
  const id = writingSubmissionId((await context.params).submissionId);
  if (id === null) return reject(400);
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!token) return reject(401);
  if (Number(request.headers.get("content-length")) > 1024) return reject(413);
  const body = await request.json().catch(() => null);
  if (body?.externalConsent !== true || Object.keys(body).length !== 1) return reject(400);
  try {
    const upstream = await fetch(backendUrl("/api/v1/writing/submissions/" + id + "/reference"), {
      method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
      body: JSON.stringify({ externalConsent: true }), cache: "no-store",
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(125_000)]),
    });
    if (!upstream.ok) return reject(upstream.status);
    const advice = await upstream.json();
    if (advice?.provider !== "gemini" || !Array.isArray(advice.upgrades) || advice.upgrades.length > 6) return reject(502);
    return Response.json({ provider: advice.provider, upgrades: advice.upgrades }, { headers });
  } catch { return reject(request.signal.aborted ? 499 : 503); }
}
