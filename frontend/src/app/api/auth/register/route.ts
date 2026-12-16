import { backendRequestSignal, isBackendTimeout } from "@/lib/backend-request";
import { backendUrl, isSameOrigin } from "@/lib/server-auth";
import { InvalidBody, readJsonBody } from "@/lib/read-json-body";

const headers = { "Cache-Control": "no-store" };

export async function POST(request: Request) {
  if (!isSameOrigin(request)) return Response.json({ title: "Yêu cầu không hợp lệ." }, { status: 403, headers });
  let body: Record<string, unknown>;
  try {
    body = await readJsonBody(request, 16 * 1024);
  } catch (error) {
    const tooLarge = error instanceof InvalidBody && error.status === 413;
    return Response.json({ title: tooLarge ? "Dữ liệu đăng ký quá lớn." : "Dữ liệu đăng ký không hợp lệ." },
      { status: tooLarge ? 413 : 400, headers });
  }
  try {
    const response = await fetch(backendUrl("/api/v1/auth/register"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      cache: "no-store",
      signal: backendRequestSignal(request.signal),
    });
    return new Response(response.body, {
      status: response.status,
      headers: { ...headers, "Content-Type": response.headers.get("Content-Type") ?? "application/json" },
    });
  } catch (error) {
    if (request.signal.aborted) return new Response(null, { status: 499, headers });
    if (isBackendTimeout(error)) {
      return Response.json({ title: "Yêu cầu đăng ký đã hết thời gian chờ.", detail: "Máy chủ phản hồi quá lâu. Vui lòng thử lại." }, { status: 504, headers });
    }
    return Response.json({ title: "Chưa thể tạo tài khoản.", detail: "Hệ thống đang bận. Vui lòng thử lại sau." }, { status: 503, headers });
  }
}

