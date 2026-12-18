import type { Metadata } from "next";
import { ResetPassword } from "@/components/auth/password-recovery";

export const metadata: Metadata = {
  title: "Đặt lại mật khẩu | LEWA",
  referrer: "no-referrer",
  robots: { index: false, follow: false },
};

export default function ResetPasswordPage() {
  return <ResetPassword />;
}
