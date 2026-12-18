import "server-only";
import { backendRequestSignal, isBackendTimeout } from "@/lib/backend-request";
import { InvalidBody, readJsonBody } from "@/lib/read-json-body";
import { backendUrl, isSameOrigin } from "@/lib/server-auth";

const headers = { "Cache-Control": "no-store" };
type Action = "forgot-password" | "reset-password";

function failure(status: number, code: string) {
  return Response.json({ code }, { status, headers });
}

export async function passwordRecovery(request: Request, action: Action) {
  if (!isSameOrigin(request)) return failure(403, "invalid_origin");
  if (request.headers.get("content-type")?.split(";")[0].trim().toLowerCase() !== "application/json")
    return failure(415, "invalid_request");

  const forgot = action === "forgot-password";
  try {
    const body = await readJsonBody(request, forgot ? 4096 : 8192);
    const fields = forgot ? ["email"] : ["token", "newPassword", "confirmPassword"];
    if (fields.some(key => typeof body[key] !== "string")) return failure(400, "invalid_request");

    const response = await fetch(backendUrl(`/api/v1/auth/${action}`), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body, fields), cache: "no-store", signal: backendRequestSignal(request.signal),
    });
    if (response.status === (forgot ? 202 : 204)) return new Response(null, { status: response.status, headers });
    if (response.status === 429) return failure(429, "rate_limited");
    if (response.status === 413) return failure(413, "invalid_request");
    if (response.status === 400) {
      const result = await response.json().catch(() => null);
      if (result?.code === "same_password" || result?.code === "invalid_reset_link") return failure(400, result.code);
      return failure(400, "invalid_request");
    }
    if (forgot && response.status === 503) return failure(503, "email_unavailable");
    return failure(503, "unavailable");
  } catch (error) {
    if (error instanceof InvalidBody) return failure(error.status, "invalid_request");
    if (request.signal.aborted) return new Response(null, { status: 499, headers });
    return failure(isBackendTimeout(error) ? 504 : 503, "unavailable");
  }
}
