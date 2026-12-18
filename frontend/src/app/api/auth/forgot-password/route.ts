import { passwordRecovery } from "@/lib/password-recovery-api";

export function POST(request: Request) {
  return passwordRecovery(request, "forgot-password");
}
