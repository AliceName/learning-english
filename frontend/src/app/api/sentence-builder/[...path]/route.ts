import { cookies } from "next/headers";
import { backendUrl, isSameOrigin, SESSION_COOKIE } from "@/lib/server-auth";
import { backendRequestSignal } from "@/lib/backend-request";
import { SB_DIFFICULTIES } from "@/lib/sentence-builder";

const key = /^[a-z0-9-]{1,40}$/u;

/** Only the sentence-builder routes the pages use are forwarded, with the session token. */
function target(method: string, path: string[], search: URLSearchParams): string | null {
  if (method === "GET" && path.length === 1 && path[0] === "points") return "points";
  if (method === "GET" && path.length === 4 && path[0] === "points" && key.test(path[1]) && path[2] === "lessons" && key.test(path[3])) {
    const difficulty = search.get("difficulty") ?? "basic";
    return (SB_DIFFICULTIES as readonly string[]).includes(difficulty) ? `points/${path[1]}/lessons/${path[3]}?difficulty=${difficulty}` : null;
  }
  if (method === "POST" && path.length === 1 && path[0] === "attempts") return "attempts";
  if (method === "POST" && path.length === 5 && path[0] === "points" && key.test(path[1]) && path[2] === "lessons" && key.test(path[3]) && path[4] === "complete")
    return `points/${path[1]}/lessons/${path[3]}/complete`;
  return null;
}

async function forward(request: Request, context: { params: Promise<{ path: string[] }> }) {
  const headers = { "Cache-Control": "private, no-store" };
  if (!isSameOrigin(request)) return Response.json({ title: "Yêu cầu không hợp lệ." }, { status: 403, headers });
  const route = target(request.method, (await context.params).path, new URL(request.url).searchParams);
  if (!route) return Response.json({ title: "Không tìm thấy." }, { status: 404, headers });
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!token) return Response.json({ title: "Vui lòng đăng nhập." }, { status: 401, headers });
  let body: string | undefined;
  if (request.method === "POST") {
    body = await request.text();
    if (body.length > 4096) return Response.json({ title: "Dữ liệu quá lớn." }, { status: 413, headers });
  }
  try {
    const response = await fetch(backendUrl(`/api/v1/sentence-builder/${route}`), { method: request.method, cache: "no-store", body,
      headers: { Authorization: `Bearer ${token}`, ...(body ? { "Content-Type": "application/json" } : {}) },
      signal: backendRequestSignal(request.signal) });
    const value: unknown = await response.json().catch(() => ({ title: "Chưa thể mở bài gõ câu." }));
    return Response.json(value, { status: response.status, headers });
  } catch { return Response.json({ title: "Chưa thể kết nối máy chủ. Vui lòng thử lại." }, { status: 503, headers }); }
}

export const GET = forward;
export const POST = forward;
