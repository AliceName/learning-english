"use client";

import { useRef, useState, type FormEvent } from "react";
import GoogleButton, { googleError, googlePost } from "@/components/auth/google-button";
import Icon from "@/components/auth-icon";
import type { AuthReaction } from "@/components/auth/auth-mascot";
import styles from "@/components/auth/auth-screen.module.css";
import { notifySessionChanged } from "@/lib/session-events";
import { adoptAnonymousWritingDraft, writingDraftStorage } from "@/lib/writing-draft";
import { safeWritingReturnTo, writingReturnSubmissionId, writingReturnTaskId } from "@/lib/writing-return";
import { loginDestination } from "@/lib/login-return";

export default function LoginForm({ returnTo = "/account", onReaction, onBusyChange }: { returnTo?: string; onReaction: (reaction: AuthReaction) => void; onBusyChange: (busy: boolean) => void }) {
  const writingDestination = safeWritingReturnTo(returnTo);
  const inFlight = useRef(false);
  const [submitting, setSubmitting] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [errors, setErrors] = useState<{ email?: string; password?: string }>({});
  const [notice, setNotice] = useState("");
  const [forgotPassword, setForgotPassword] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current) return;
    onReaction("heart");
    const form = event.currentTarget;
    const values = new FormData(form);
    const email = String(values.get("email") ?? "").trim();
    const password = String(values.get("password") ?? "");
    const invalid: typeof errors = {};
    if (!email || email.length > 255 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) invalid.email = "Vui lòng nhập địa chỉ email hợp lệ.";
    if (!password.trim() || password.length > 128) invalid.password = "Vui lòng nhập mật khẩu hợp lệ.";
    setErrors(invalid);
    setNotice("");
    if (Object.keys(invalid).length) {
      document.getElementById(Object.keys(invalid)[0])?.focus();
      return;
    }

    await signIn({ email, password });
  }

  async function signIn(body: { email: string; password: string } | { credential: string; nonce: string }) {
    if (inFlight.current) return;
    const google = "credential" in body;
    inFlight.current = true;
    setSubmitting(true);
    onBusyChange(true);
    setNotice("");
    try {
      const response = google ? await googlePost("/api/auth/google", body) : await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const result = await response.json();
      if (response.ok) {
        const next = new URLSearchParams(window.location.search).get("next") ?? "";
        const destination = writingDestination.startsWith("/writing") ? writingDestination : loginDestination(next, result.user?.role);
        if (writingDestination.startsWith("/writing") && Number.isInteger(result.user?.userId)) {
          adoptAnonymousWritingDraft(writingDraftStorage(), result.user.userId, writingReturnSubmissionId(writingDestination), Date.now(), writingReturnTaskId(writingDestination));
        }
        notifySessionChanged();
        // Load the protected page with the new cookie, bypassing any cached guest redirect.
        window.location.replace(destination);
        return;
      }
      if (google) throw new Error(googleError(result.code));
      setNotice(result.detail ?? result.title ?? "Chưa thể đăng nhập. Vui lòng thử lại.");
    } catch (error) {
      if (google) throw error instanceof Error && error.name === "Error" ? error : new Error(googleError());
      setNotice("Kết nối bị gián đoạn. Vui lòng thử lại sau ít phút.");
    } finally {
      inFlight.current = false;
      setSubmitting(false);
      onBusyChange(false);
    }
  }

  return (
    <>
      <div className={styles.formHeading}><h1>Chào mừng trở lại</h1><p>Tiếp tục hành trình học tiếng Anh cá nhân hóa cùng AI</p></div>
      <GoogleButton purpose="signIn" disabled={submitting} onCredential={signIn} />
      {notice && <div className={styles.notice} role="alert">{notice}</div>}
      {forgotPassword && <div id="password-help" className={styles.help} role="status">Bạn quên mật khẩu? Hãy liên hệ quản trị viên để được hỗ trợ khôi phục tài khoản. Tính năng đặt lại mật khẩu qua email chưa được hỗ trợ.</div>}
      <form onSubmit={handleSubmit} noValidate aria-busy={submitting}>
        <fieldset className={styles.fields} disabled={submitting}>
          <div>
            <label htmlFor="email">Địa chỉ email</label>
            <div className={styles.inputWrap}><input id="email" name="email" type="email" placeholder="name@example.com" autoComplete="username" maxLength={255} required aria-invalid={!!errors.email} aria-describedby={errors.email ? "email-error" : undefined} /></div>
            {errors.email && <p className={styles.fieldError} id="email-error">{errors.email}</p>}
          </div>
          <div>
            <div className={styles.labelRow}><label htmlFor="password">Mật khẩu</label><button type="button" className={styles.textButton} aria-expanded={forgotPassword} aria-controls="password-help" onClick={() => { setForgotPassword(true); onReaction("delighted"); }}>Quên mật khẩu?</button></div>
            <div className={styles.inputWrap}><input id="password" name="password" type={showPassword ? "text" : "password"} placeholder="Nhập mật khẩu của bạn" autoComplete="current-password" maxLength={128} required className={styles.passwordInput} aria-invalid={!!errors.password} aria-describedby={errors.password ? "password-error" : undefined} /><button type="button" className={styles.reveal} aria-label={showPassword ? "Ẩn mật khẩu" : "Hiện mật khẩu"} aria-pressed={showPassword} onClick={() => setShowPassword(!showPassword)}><Icon name={showPassword ? "hidden" : "eye"} /></button></div>
            {errors.password && <p className={styles.fieldError} id="password-error">{errors.password}</p>}
          </div>
          <button className={styles.submit} type="submit">{submitting ? "Đang đăng nhập…" : "Đăng nhập vào không gian học"}</button>
        </fieldset>
      </form>
      <p className={styles.privacy}><Icon name="lock" /> Thông tin đăng nhập của bạn được bảo vệ.</p>
    </>
  );
}
