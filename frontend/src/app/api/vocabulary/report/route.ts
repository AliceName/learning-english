import { cookies } from "next/headers";
import { backendUrl, isSameOrigin, SESSION_COOKIE } from "@/lib/server-auth";

export async function POST(request: Request) {
  if (!isSameOrigin(request)) return new Response(null, { status: 403 });
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!token) return new Response(null, { status: 401 });
  if (Number(request.headers.get("content-length")) > 2048) return new Response(null, { status: 413 });
  const text = await request.text();
  if (Buffer.byteLength(text) > 2048) return new Response(null, { status: 413 });
  try {
    const response = await fetch(backendUrl("/api/v1/vocabulary/report"), {
      method: "POST", cache: "no-store", body: text,
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(5000)]),
    });
    return new Response(null, { status: response.status });
  } catch { return new Response(null, { status: 503 }); }
}
