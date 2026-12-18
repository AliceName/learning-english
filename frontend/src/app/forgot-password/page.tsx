import type { Metadata } from "next";
import { ForgotPassword } from "@/components/auth/password-recovery";

export const metadata: Metadata = {
  title: "Quên mật khẩu | LEWA",
  referrer: "no-referrer",
  robots: { index: false, follow: false },
};

export default function ForgotPasswordPage() {
  return <ForgotPassword />;
}
